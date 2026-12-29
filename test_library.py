"""Exercise PostgreSQL and pgvector, with all inference stubbed or explicitly blocked."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier
import unittest
from unittest.mock import patch

from calder import storage
from calder.testing import workspace
from calder import library, operations, learning
from calder.lab import Workbench


QUESTION = "Atlas projectors Harbor Depot"


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.lab = Workbench(self.enterContext(workspace()))
        self.owner = operations.Owner("test",self.lab.database)
        self.enterContext(patch.dict(os.environ,CALDER_EMBED_MODEL="test-local"))
        self.enterContext(patch("calder.neural._dispatch",side_effect=AssertionError("unexpected HTTP")))

    def call(self,action,owner=None,**body):
        return library.handle(self.lab,owner or self.owner,dict(action=action,project="atlas",**body))

    def use_project(self, *docs):
        case = dict(version=1, docs=list(docs), facts="", checks=[])
        self.lab = Workbench(self.lab.database, capture=lambda owner, project, question: case)
        return case

    def test_status_refreshes_project_records_without_overwriting_manual_edits(self):
        price = dict(id="PRICE", title="Quote", text="Freight costs $150.")
        note = dict(id="NOTE", title="Dispatch", text="Default instructions.")
        expired = dict(id="OLD", title="Expired", text="Amethyst delivery.")
        case = self.use_project(price, note, expired)
        first = self.call("status")
        self.assertEqual({d["id"]: d["rev"] for d in first["docs"]}, {"PRICE": 1, "NOTE": 1, "OLD": 1})
        with patch("calder.library._vector", wraps=library._vector) as vector:
            self.assertEqual(self.call("status")["docs"], first["docs"])
            vector.assert_not_called()

        self.call("upsert", docs=[dict(note, base=1, text="My delivery instructions."),
                                  dict(id="LOCAL", title="Private memo", text="Keep in the office.")])
        case.update(version=2, docs=[dict(price, text="Freight costs $170."),
                                     dict(note, text="Revised project instructions."),
                                     dict(id="NEW", title="Carrier", text="Peninsula.")])
        status = self.call("status")
        self.assertEqual({d["id"]: d["rev"] for d in status["docs"]},
                         {"PRICE": 2, "NOTE": 2, "LOCAL": 1, "NEW": 1})
        self.assertEqual({d["id"] for d in status["docs"] if d["managed"]}, {"PRICE", "NEW"})
        self.assertEqual(self.call("read", id="PRICE", rev=1)["text"], price["text"])
        self.assertEqual(self.call("read", id="PRICE", rev=2)["text"], "Freight costs $170.")
        self.assertEqual(self.call("read", id="NOTE", rev=2)["text"], "My delivery instructions.")
        self.assertEqual(self.call("search", question="Amethyst")["hits"], [])
        case.update(version=3, docs=[])
        self.assertEqual({d["id"] for d in self.call("status")["docs"]}, {"NOTE", "LOCAL"})

    def test_snapshot_and_search_refresh_without_opening_the_library(self):
        record = dict(id="DEPOT", title="Harbor Depot", text="Quartz in stock.")
        case = self.use_project(record)
        frozen = library.snapshot(self.lab, self.owner, "atlas", "Quartz")
        self.assertEqual(frozen["docs"], [record])
        case.update(version=2, docs=[dict(record, text="Jasper in stock.")])
        result = self.call("search", question="Jasper")
        self.assertEqual([(h["id"], h["rev"]) for h in result["hits"]], [("DEPOT", 2)])
        self.assertEqual(self.call("search", question="Quartz")["hits"], [])
        case.update(version=3, docs=[dict(record, text="Granite in stock.")])
        latest = library.snapshot(self.lab, self.owner, "atlas", "Granite")
        self.assertEqual(latest["docs"][0]["text"], "Granite in stock.")
        self.assertEqual(frozen["docs"][0]["text"], "Quartz in stock.")

    def test_concurrent_first_searches_and_status_index_each_passage_once(self):
        gate = Barrier(3, timeout=10)

        def open_library(action):
            gate.wait()
            if action == "status":
                return self.call("status")
            result = self.call("search", question=QUESTION, neural=True)
            self.assertTrue(result["hits"])
            self.assertEqual({d["model"] for d in result["library"]["docs"]}, {"test-local"})
            return result["library"]

        with patch("calder.evidence.embed", side_effect=lambda texts: [[1., 0.] for _ in texts]) as embed, \
                patch("calder.library._vector", wraps=library._vector) as vector, \
                ThreadPoolExecutor(max_workers=3) as pool:
            for status in pool.map(open_library, ["status", "search", "search"]):
                self.assertEqual(len(status["docs"]), 6)
                self.assertEqual({d["rev"] for d in status["docs"]}, {1})
        self.assertEqual(vector.call_count, 6)
        texts = [s for call in embed.call_args_list for s in call.args[0]]
        self.assertEqual(texts.count("search_query: " + QUESTION), 2)
        documents = [s for s in texts if s.startswith("search_document: ")]
        self.assertEqual((len(documents), len(set(documents))), (6, 6))

    def test_incremental_immutable_revisions_and_vector_reuse(self):
        self.use_project()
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
        out = self.call("search",question=QUESTION)
        self.assertEqual(out["passages"], 6)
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
        self.call("upsert", docs=[dict(id="PRIVATE", title="Memo", text="My notes.")])
        self.call("status")
        only = operations.Owner("test",self.lab.database,docs={"atlas":["DEPOT"]})
        self.assertEqual([d["id"] for d in self.call("status",owner=only)["docs"]],["DEPOT"])
        self.assertEqual([h["id"] for h in self.call("search",owner=only,question=QUESTION)["hits"]],["DEPOT"])
        self.assertEqual([h["id"] for h in library.snapshot(self.lab,only,"atlas",QUESTION)["docs"]],["DEPOT"])
        self.assertEqual(len(self.call("status")["docs"]), 7)
        for action,options in (("history",dict(id="CHECK")),("read",dict(id="CHECK",rev=1)),
                               ("upsert",dict(docs=[dict(id="Q",title="bad",text="bad")]))):
            with self.assertRaises(ValueError):
                self.call(action,only,**options)
        other = self.call("status", owner="another")
        self.assertEqual(len(other["docs"]), 6)
        self.assertNotIn("PRIVATE", {d["id"] for d in other["docs"]})
        reviewer = operations.Owner("read-only", self.lab.database, role="reviewer")
        self.assertEqual(self.call("status", reviewer)["docs"], [])
        for role,denied,action in (("viewer",[],"status"),("reviewer",[],"seed"),
                                   ("operator",["memory"],"search"),("operator",["model"],"seed")):
            account = operations.Owner("test",self.lab.database,role=role,denied=denied)
            with self.assertRaisesRegex(ValueError,"permission"):
                self.call(action,account,question=QUESTION,neural=action=="seed")

    def test_restricted_first_search_embeds_only_allowed_sources(self):
        only = operations.Owner("limited", self.lab.database, docs={"atlas": ["DEPOT"]})
        with patch("calder.evidence.embed", side_effect=lambda texts: [[1., 0.] for _ in texts]) as embed:
            result = self.call("search", only, question=QUESTION, neural=True)
        self.assertEqual([h["id"] for h in result["hits"]], ["DEPOT"])
        passages = [s for call in embed.call_args_list for s in call.args[0] if s.startswith("search_document: ")]
        self.assertEqual(len(passages), 1)
        self.assertIn("Harbor Depot stock ledger", passages[0])
        with storage.connect(self.lab.database, owner=only) as db:
            self.assertEqual(db.execute("SELECT id FROM library_docs").fetchall(), [("DEPOT",)])

    def test_actual_run_and_model_quota(self):
        accounts = self.enterContext(workspace())
        user = operations.Owner("metered",self.lab.database,accounts=accounts,daily=1,calls=0)
        initial = self.call("status", user)["docs"]
        self.assertEqual(len(initial), 6)
        with self.assertRaisesRegex(ValueError,"limit reached for calls"):
            self.call("search", user, question=QUESTION, neural=True)
        self.assertEqual(self.call("status", user)["docs"], initial)
        with self.assertRaisesRegex(ValueError,"limit reached for runs"):
            self.call("search", user, question=QUESTION)

    def test_neural_dispatch_only_when_requested(self):
        with patch("calder.evidence.embed",side_effect=lambda texts:[[1.,0.] for _ in texts]) as embed:
            self.call("status")
            self.call("search",question=QUESTION)
            library.snapshot(self.lab,self.owner,"atlas",QUESTION)
            embed.assert_not_called()
            result = self.call("search", question=QUESTION, neural=True)
            self.assertEqual(result["engine"], "test-local")
            self.assertEqual(embed.call_count, 2)
            passages = embed.call_args_list[0].args[0]
            self.assertEqual(len(passages), 6)
            self.assertTrue(all(s.startswith("search_document: ") for s in passages))
            self.assertEqual(embed.call_args.args[0],["search_query: "+QUESTION])
            embed.reset_mock()
            self.call("seed", neural=True)
            self.call("search", question=QUESTION, neural=True)
            embed.assert_called_once_with(["search_query: " + QUESTION])
            with patch.dict(os.environ, CALDER_EMBED_MODEL="changed"):
                embed.reset_mock()
                self.call("status")
                embed.assert_not_called()
                updated = self.call("search", question=QUESTION, neural=True)
                self.assertEqual(updated["engine"], "changed")
                self.assertEqual(embed.call_count, 2)
                self.assertCountEqual(embed.call_args_list[0].args[0], passages)
                self.assertEqual({d["rev"] for d in self.call("status")["docs"]}, {1})

    def test_upgrade_only_adopts_matching_project_text_and_preserves_user_changes(self):
        shared = dict(id="QUOTE", title="Offer", text="Current quote")
        case = self.use_project(shared, dict(id="NOTE", title="Default", text="Project copy"))
        with storage.connect(self.lab.database, owner=self.owner) as db:
            for doc in [shared, dict(id="NOTE", title="Custom", text="Saved by me")]:
                title, text = doc["title"], doc["text"]
                db.execute("""INSERT INTO library_docs
                    VALUES (%s,'atlas',%s,1,1,%s,%s,%s,'',1,%s)""",
                    (self.owner,doc["id"],library._hash(title,text),title,text,library._now()))
        first = self.call("status")
        self.assertEqual({d["id"]: d["managed"] for d in first["docs"]}, {"QUOTE": True, "NOTE": False})
        self.assertEqual({d["epoch"] for d in first["docs"]}, {1})
        case["docs"] = [dict(shared, text="New quote"), dict(id="NOTE",title="Default",text="New copy")]
        self.assertEqual({d["id"]: d["rev"] for d in self.call("status")["docs"]}, {"QUOTE": 2, "NOTE": 1})
        self.assertEqual(self.call("read",id="NOTE",rev=1)["text"],"Saved by me")
        with storage.connect(self.lab.database, owner="another") as db:
            self.assertIsNone(db.execute("SELECT id FROM library_sources").fetchone())

    def test_withdrawal_invalidates_feedback_and_reactivation_reuses_saved_passages(self):
        doc = dict(id="DEPOT",title="Harbor",text="Harbor Depot shipment")
        case = self.use_project(doc,dict(id="EXTRA",title="Gallery",text="Projectors"))
        prior = self.call("search",question="Harbor")
        case["docs"] = case["docs"][1:]
        self.assertFalse(self.call("search",question="Harbor")["hits"])
        with self.assertRaisesRegex(ValueError,"again"):
            self.call("feedback",query=prior["query"],id="DEPOT",rating=1)
        case["docs"].append(doc)
        with patch("calder.library._vector",side_effect=AssertionError("Redundant embedding")):
            ready = self.call("status")
        self.assertEqual({h["id"]:h["rev"] for h in ready["docs"]},{"DEPOT":1,"EXTRA":1})
        self.assertEqual(self.call("search",question="Harbor")["hits"][0]["id"],"DEPOT")

    def test_neural_search_reuses_unmodified_text_and_includes_manual_documents(self):
        source = dict(id="DEPOT", title="Stock", text="Shipment expected")
        case = self.use_project(source)
        self.call("upsert",docs=[dict(id="NOTE",title="Warehouse",text="Manual note")])
        def embed(texts):
            return [[1., 0.] for _ in texts]
        with patch("calder.evidence.embed",side_effect=embed) as calls:
            self.call("search",question=QUESTION,neural=True)
            self.assertEqual(len(calls.call_args_list[0].args[0]),2)
            case["docs"]=[dict(source,text="Shipment available")]
            calls.reset_mock()
            self.call("status")
            calls.assert_not_called()
            self.call("search",question=QUESTION,neural=True)
            self.assertEqual(calls.call_args_list[0].args[0],["search_document: Stock\nShipment available"])
            case["docs"]=[source]
            calls.reset_mock()
            self.call("search",question=QUESTION,neural=True)
            calls.assert_called_once_with(["search_query: "+QUESTION])

    def test_online_route_learns_from_accepted_and_rejected_runs(self):
        training = [(QUESTION,"dense",-1),(QUESTION,"graph",1)]*6
        method,stats = learning.route(QUESTION,training)
        self.assertEqual(method,"graph")
        self.assertLess(stats["scores"]["dense"],.25)
        self.assertGreater(stats["scores"]["graph"],.75)
        self.assertLess(stats["online_loss"],stats["prior_loss"])
        self.assertEqual(learning.route(QUESTION,[(QUESTION,"graph",-1)])[0],"")

    def test_persistent_lsh_shortlist_rescores_only_current_permitted_passages(self):
        self.use_project()
        docs = [dict(id=f"REC-{i}",title=f"Depot {i}",
                     text=f"Inventory for part XY{i} in zone A{i} due at shipping depot weekdays.")
                for i in range(128)]
        docs[73] = dict(id="REC-73",title="Polar bears",text="Polar bears use white fur to hide in the arctic snow.")
        phrase = "Polar bears white fur arctic snow"
        self.call("upsert",docs=docs)
        self.use_project()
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
        with storage.connect(self.lab.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM library_lsh").fetchone()[0],129*8)

    def test_lsh_backfills_preexisting_vectors_once_without_reembedding(self):
        self.use_project()
        with storage.connect(self.lab.database) as db:
            library.Index(db,self.owner,"atlas")
            title,text = "Arctic","Polar bears"
            code = library._hash(title+"\n"+text)
            vector = library._vector(title+"\n"+text)
            db.execute("""INSERT INTO library_docs(owner,project,id,rev,epoch,digest,title,body,model,chunks,created)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (self.owner,"atlas","A",1,1,"old",title,text,"",1,library._now()))
            db.execute("INSERT INTO library_vectors VALUES(%s,%s,%s,%s,%s)",
                       (self.owner,"atlas",library.OFFLINE,code,json.dumps(vector)))
            db.execute("INSERT INTO library_chunks VALUES(%s,%s,%s,%s,%s,%s,%s)",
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
        with storage.connect(self.lab.database) as db:
            counts = dict(db.execute("SELECT model,COUNT(*) FROM library_lsh GROUP BY model"))
            self.assertEqual(counts,{library.OFFLINE:48,"test-local":48})


if __name__ == "__main__":
    unittest.main()
