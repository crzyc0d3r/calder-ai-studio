"""Exercise actual SQLite files, with all inference stubbed or explicitly blocked."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from calder import library, operations, learning
from calder.lab import Workbench


QUESTION = "Atlas projectors Harbor Depot"


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.lab = Workbench(self.folder/"lab.db")
        self.owner = operations.Owner("test",self.lab.database)
        self.enterContext(patch.dict(os.environ,CALDER_EMBED_MODEL="test-local"))
        self.enterContext(patch("calder.neural._dispatch",side_effect=AssertionError("unexpected HTTP")))

    def call(self,action,owner=None,**body):
        return library.handle(self.lab,owner or self.owner,dict(action=action,project="atlas",**body))

    def test_incremental_immutable_revisions_and_vector_reuse(self):
        first = dict(id="Z",title="Packages",text="A shipment. "*180+"Warehouse Alpha")
        saved = self.call("upsert",docs=[first])
        self.assertGreater(saved["chunks"],1)
        self.assertEqual(self.call("upsert",docs=[first])["change"]["computed"],0)
        update = dict(first,base=1,text=first["text"].replace("Alpha","Beta"))
        changed = self.call("upsert",docs=[update])
        self.assertEqual(changed["change"]["computed"],1)
        self.assertGreater(changed["change"]["reused"],0)
        revs = self.call("history",id="Z")["history"]
        self.assertEqual([r["rev"] for r in revs],[2,1])
        self.assertEqual(self.call("read",id="Z",rev=1)["text"],first["text"])
        self.assertEqual(self.call("read",id="Z",rev=2)["text"],update["text"])
        with self.assertRaisesRegex(ValueError,"changed"):
            self.call("upsert",docs=[dict(first,id="NEW"),dict(first,base=1)])
        self.assertEqual(len(self.call("status")["docs"]),1)
        with patch("calder.library._vector",wraps=library._vector) as transform:
            hit, = self.call("search",question="Warehouse Beta")["hits"]
            self.assertIn("Beta",hit["text"])
            transform.assert_called_once_with("Warehouse Beta")

    def test_feedback_corrects_ranking_and_measures_before_training(self):
        self.call("seed")
        out = self.call("search",question=QUESTION)
        first,second = [h["id"] for h in out["hits"][:2]]
        feedback = dict(query=out["query"],id=first,rating=-1,correction=second,note="Stock counts")
        result = self.call("feedback",**feedback)
        self.assertEqual(result["recent"][0]["note"],"Stock counts")
        self.assertEqual(result["training"]["prior_loss"],result["training"]["loss"])
        with self.assertRaisesRegex(ValueError,"again"):
            self.call("feedback",**feedback)
        # Reopen via another Workbench instance. No process state carries the training.
        self.lab = Workbench(self.lab.database)
        case = library.snapshot(self.lab,self.owner,"atlas",QUESTION)
        self.assertEqual(set(case),{"docs","facts","version","checks"})
        self.assertEqual(case["docs"][0]["id"],second)
        out = self.call("search",question=QUESTION)
        measured = self.call("feedback",id=second,query=out["query"],rating=1)["training"]
        self.assertEqual(measured["reviews"],2)
        self.assertEqual(measured["mrr"],.75)
        self.assertEqual(measured["prior_mrr"],.5)
        self.assertLess(measured["loss"],measured["prior_loss"])
        self.assertEqual(self.call("search",question="When does WO-90000 ship?")["hits"],[])
        self.assertEqual(self.call("search",question="When does SO-318 ship?")["hits"][0]["id"],"SO-318")

    def test_feedback_requires_real_current_search_and_visible_sources(self):
        self.call("seed")
        r = self.call("search",question=QUESTION)
        c = dict(query=r["query"],id=r["hits"][0]["id"],rating=-1)
        for change in (dict(id="missing"),dict(correction=c["id"]),dict(correction="missing"),
                       dict(rating=True),dict(rating=0),dict(query="0"*24),dict(note="x"*501)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("feedback",**(c|change))
        self.call("upsert",docs=[dict(id="NEW",title="Extra",text="New record")])
        with self.assertRaisesRegex(ValueError,"again"):
            self.call("feedback",**c)
        self.assertEqual(self.call("status")["training"]["reviews"],0)

    def test_acl_and_capabilities_apply_to_all_library_paths(self):
        self.call("seed")
        only = operations.Owner("test",self.lab.database,docs={"atlas":["DEPOT"]})
        self.assertEqual([d["id"] for d in self.call("status",owner=only)["docs"]],["DEPOT"])
        self.assertEqual([h["id"] for h in self.call("search",owner=only,question=QUESTION)["hits"]],["DEPOT"])
        self.assertEqual([h["id"] for h in library.snapshot(self.lab,only,"atlas",QUESTION)["docs"]],["DEPOT"])
        for action,options in (("history",dict(id="CHECK")),("read",dict(id="CHECK",rev=1)),
                               ("upsert",dict(docs=[dict(id="Q",title="bad",text="bad")]))):
            with self.assertRaises(ValueError):
                self.call(action,only,**options)
        self.assertEqual(self.call("status",owner="another")["docs"],[])
        for role,denied,action in (("viewer",[],"status"),("reviewer",[],"seed"),
                                   ("operator",["memory"],"search"),("operator",["model"],"seed")):
            account = operations.Owner("test",self.lab.database,role=role,denied=denied)
            with self.assertRaisesRegex(ValueError,"permission"):
                self.call(action,account,question=QUESTION,neural=action=="seed")

    def test_actual_run_and_model_quota(self):
        accounts = self.folder/"accounts.db"
        with closing(sqlite3.connect(accounts)) as db, db:
            operations._accounts(db)
        user = operations.Owner("metered",self.lab.database,accounts=accounts,daily=1,calls=0)
        with self.assertRaisesRegex(ValueError,"limit reached for calls"):
            self.call("seed",user,neural=True)
        self.assertEqual(self.call("status",user)["docs"],[])
        with self.assertRaisesRegex(ValueError,"limit reached for runs"):
            self.call("seed",user)

    def test_neural_dispatch_only_when_requested(self):
        with patch("calder.evidence.embed",side_effect=lambda texts:[[1.,0.] for _ in texts]) as embed:
            self.call("seed")
            self.call("search",question=QUESTION)
            library.snapshot(self.lab,self.owner,"atlas",QUESTION)
            embed.assert_not_called()
            with self.assertRaisesRegex(ValueError,"Index all"):
                self.call("search",question=QUESTION,neural=True)
            self.call("seed",neural=True)
            self.call("seed",neural=True)
            self.assertEqual(embed.call_count,1)
            self.assertTrue(embed.call_args.args[0][0].startswith("search_document: "))
            self.call("search",question=QUESTION,neural=True)
            self.assertEqual(embed.call_args.args[0],["search_query: "+QUESTION])
            with patch.dict(os.environ,CALDER_EMBED_MODEL="changed"):
                with self.assertRaisesRegex(ValueError,"Index all"):
                    self.call("search",question=QUESTION,neural=True)

    def test_online_route_learns_from_accepted_and_rejected_runs(self):
        training = [(QUESTION,"dense",-1),(QUESTION,"graph",1)]*6
        method,stats = learning.route(QUESTION,training)
        self.assertEqual(method,"graph")
        self.assertLess(stats["scores"]["dense"],.25)
        self.assertGreater(stats["scores"]["graph"],.75)
        self.assertLess(stats["online_loss"],stats["prior_loss"])
        self.assertEqual(learning.route(QUESTION,[(QUESTION,"graph",-1)])[0],"")

    def test_persistent_lsh_shortlist_rescores_only_current_permitted_passages(self):
        docs = [dict(id=f"REC-{i}",title=f"Depot {i}",
                     text=f"Inventory for part XY{i} in zone A{i} due at shipping depot weekdays.")
                for i in range(128)]
        docs[73] = dict(id="REC-73",title="Polar bears",text="Polar bears use white fur to hide in the arctic snow.")
        phrase = "Polar bears white fur arctic snow"
        self.call("upsert",docs=docs)
        self.lab = Workbench(self.lab.database)
        exact = self.call("search",question=phrase)
        optimized = self.call("search",question=phrase,mode="lsh")
        self.assertEqual((exact["mode"],exact["scanned"]),("exact",128))
        self.assertEqual((optimized["mode"],optimized["passages"]),("lsh",128))
        self.assertLessEqual(optimized["scanned"],64)
        self.assertEqual(optimized["hits"][0]["id"],"REC-73")
        self.assertEqual(optimized["hits"][0],exact["hits"][0])
        pinned = self.call("search",question="When is REC-98 due?",mode="lsh")
        self.assertEqual([h["id"] for h in pinned["hits"]],["REC-98"])
        only = operations.Owner("test",self.lab.database,docs={"atlas":[d["id"] for d in docs if d!=docs[73]]})
        for q in (phrase,"When is REC-73 due?"):
            hidden = self.call("search",only,question=q,mode="lsh")
            self.assertEqual(hidden["passages"],127)
            self.assertEqual(hidden["hits"],[])
        with self.assertRaisesRegex(ValueError,"Select exact"):
            self.call("search",question=phrase,mode="unknown")
        with patch("calder.library._buckets",wraps=library._buckets) as project:
            changed = self.call("upsert",docs=[dict(docs[73],base=1,title="New",
                                text="Inventory for the newly opened shipping yard.")])
            self.assertEqual(changed["change"]["computed"],1)
            self.assertEqual(project.call_count,1)
            stale = self.call("search",question=phrase,mode="lsh")
            self.assertEqual(stale["hits"],[])
            self.assertEqual(project.call_count,2)
        with closing(sqlite3.connect(self.lab.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM library_lsh").fetchone()[0],129*8)

    def test_lsh_backfills_preexisting_vectors_once_without_reembedding(self):
        import struct
        with closing(sqlite3.connect(self.lab.database)) as db,db:
            library.Index(db,self.owner,"atlas")
            title,text = "Arctic","Polar bears"
            code = library._hash(title+"\n"+text)
            vector = library._vector(title+"\n"+text)
            db.execute("INSERT INTO library_docs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (self.owner,"atlas","A",1,1,"old",title,text,"",1,library._now()))
            db.execute("INSERT INTO library_vectors VALUES(?,?,?,?,?)",
                       (self.owner,"atlas",library.OFFLINE,code,struct.pack("<384f",*vector)))
            db.execute("INSERT INTO library_chunks VALUES(?,?,?,?,?,?,?)",
                       (self.owner,"atlas","A",1,0,len(text),code))
        with patch("calder.library._buckets",wraps=library._buckets) as project:
            for _ in range(2):
                result = self.call("search",question="Arctic Polar bears",mode="lsh")
                self.assertEqual(result["hits"][0]["text"],text)
            self.assertEqual(project.call_count,3)

    def test_neural_and_offline_buckets_keep_separate_model_spaces(self):
        with patch("calder.evidence.embed",side_effect=lambda texts:[[1.,0.,0.] for _ in texts]):
            self.call("seed",neural=True)
            result = self.call("search",question=QUESTION,mode="lsh",neural=True)
            self.assertEqual(result["engine"],"test-local")
            self.assertEqual(result["scanned"],6)
            self.assertEqual(result["hits"][0]["cosine"],1)
        with closing(sqlite3.connect(self.lab.database)) as db:
            counts = dict(db.execute("SELECT model,COUNT(*) FROM library_lsh GROUP BY model"))
            self.assertEqual(counts,{library.OFFLINE:48,"test-local":48})


if __name__ == "__main__":
    unittest.main()
