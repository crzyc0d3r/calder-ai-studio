"""Integration checks against isolated PostgreSQL schemas with pgvector enabled."""
from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
import unittest
from unittest.mock import patch

from calder import library, operations, recall, storage
from calder.knowledge import KnowledgeGraph
from calder.memory import Memory
from calder.testing import workspace


class VectorIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.schema = self.enterContext(workspace())
        self.owner = operations.Owner("alice", self.schema)
        with storage.connect(self.schema, owner=self.owner) as db:
            self.assertEqual(db.execute("SELECT current_schema()").fetchone()[0], self.schema)

    def test_library_stores_native_vectors_and_scopes_their_visibility(self):
        with storage.connect(self.schema, owner=self.owner) as db:
            index = library.Index(db, self.owner, "atlas")
            index.upsert([dict(id="A", title="Freight", text="Oakland express delivery.")], False)
            data = db.execute("""SELECT pg_typeof(vector)::text, vector_dims(vector),
                                 -(vector <#> vector) FROM library_vectors""").fetchone()
            self.assertEqual(data[:2], ("vector", 384))
            self.assertAlmostEqual(data[-1], 1.0, places=5)
            self.assertEqual(index.search("Oakland")["hits"][0]["id"], "A")
        with storage.connect(self.schema, owner="bob") as db:
            for table in ("library_docs", "library_vectors", "library_chunks", "library_lsh"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_learning_visibility_follows_the_bound_owner_project_and_document_policy(self):
        tables = ("library_queries", "library_reviews", "library_model", "library_lsh_ready")

        def counts(db):
            return [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables]

        with storage.connect(self.schema, owner=self.owner) as db:
            index = library.Index(db, self.owner, "atlas")
            index.upsert([dict(id="A", title="Freight", text="Oakland express delivery.")], False)
            result = index.search("Oakland express delivery", mode="lsh")
            index.feedback(dict(id="A", query=result["query"], rating=1))
            self.assertEqual(counts(db), [1]*4)
        with storage.connect(self.schema, owner="bob") as db:
            library.Index(db, self.owner, "atlas")
            self.assertEqual(counts(db), [0]*4)
        restricted = operations.Owner("alice", self.schema, docs={"atlas": ["B"]})
        with storage.connect(self.schema, owner=self.owner) as db:
            self.assertEqual(counts(db), [0]*4)
            library.Index(db, restricted, "atlas")
            self.assertEqual(counts(db), [0]*4)
            library.Index(db, self.owner, "other")
            self.assertEqual(counts(db), [0]*4)
            library.Index(db, self.owner, "atlas")
            self.assertEqual(counts(db), [1]*4)

    def test_memory_uses_native_vectors_for_the_requested_revision(self):
        with storage.connect(self.schema, owner=self.owner) as db, \
                patch.dict(os.environ, CALDER_EMBED_MODEL="test-embedding"):
            journal = Memory(db, self.owner, "atlas")
            old = journal.remember("semantic", "Oakland express.", key="route")
            checkpoint = recall.inspect(db, self.owner, "atlas")["history"][0]["seq"]
            new = journal.remember("semantic", "Harbor pickup.", key="route")
            with patch("calder.evidence.embed", side_effect=[
                [[1., 0.], [0., 1.]], [[1., 0.], [1., 0.]], [[1., 0.]]
            ]) as infer:
                def search(at=None):
                    return recall.inspect(db, self.owner, "atlas", "Oakland",
                                          semantic=True, as_of=at)["active"][0]

                current, past = search(), search(checkpoint)
                self.assertEqual((current["id"], current["similarity"]), (new["id"], 0))
                self.assertEqual((past["id"], past["similarity"]), (old["id"], 1))
                self.assertEqual(search()["similarity"], 0)
                self.assertEqual(len(infer.call_args.args[0]), 1)
            rows = db.execute("SELECT pg_typeof(vector)::text, vector_dims(vector) FROM designer_vectors")
            self.assertEqual(rows.fetchall(), [("vector", 2), ("vector", 2)])

    def test_changed_provider_dimension_returns_a_useful_error(self):
        with storage.connect(self.schema, owner=self.owner) as db, \
                patch.dict(os.environ, CALDER_EMBED_MODEL="test-embedding"), \
                patch("calder.evidence.embed", side_effect=[[[1.,0.]], [[0.,1.,0.]]]):
            index = library.Index(db, self.owner, "atlas")
            index.upsert([dict(id="A", title="Freight", text="Oakland express delivery.")], True)
            with self.assertRaisesRegex(ValueError, "dimension changed"):
                index.search("Oakland", neural=True)
            self.assertEqual(index.search("Oakland")["hits"][0]["id"], "A")

    def test_concurrent_edits_keep_one_ordered_version_chain(self):
        gate = Barrier(4, timeout=10)

        def write(i):
            gate.wait()
            with storage.connect(self.schema, owner=self.owner) as db:
                return Memory(db, self.owner, "atlas").remember("semantic", f"Edit {i}", key="route")

        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = sorted(pool.map(write, range(4)), key=lambda row: row["version"])
        self.assertEqual([e["version"] for e in entries], [1, 2, 3, 4])
        self.assertEqual([e["previous_id"] for e in entries], [None] + [e["id"] for e in entries[:-1]])

    def test_competing_source_edits_cannot_overwrite_a_revision(self):
        with storage.connect(self.schema, owner=self.owner) as db:
            library.Index(db, self.owner, "atlas").upsert([
                dict(id="A", title="Freight", text="First revision")], False)
        gate = Barrier(2, timeout=10)

        def write(i):
            gate.wait()
            try:
                with storage.connect(self.schema, owner=self.owner) as db:
                    index = library.Index(db, self.owner, "atlas")
                    index.upsert([dict(id="A", title="Freight", text=f"Proposal {i}", base=1)], False)
            except ValueError as exc:
                self.assertRegex(str(exc), "changed|another edit|Another edit")
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, [1, 2]), [True, False])
        with storage.connect(self.schema, owner=self.owner) as db:
            self.assertEqual(db.execute("SELECT rev FROM library_docs ORDER BY rev").fetchall(),
                             [(1,), (2,)])

    def test_recursive_graph_walk_keeps_evidence_and_respects_the_snapshot(self):
        docs = [dict(id="A", title="Contract", text="Lark Systems owns Blue Cedar."),
                dict(id="B", title="Production", text="Blue Cedar operates Grey Harbor."),
                dict(id="C", title="Telemetry", text="Grey Harbor uses HZ-430."),
                dict(id="D", title="Forecast", text="Cobalt Ridge reports clear weather.")]
        graph = KnowledgeGraph(docs)
        expected = graph.search("Lark Systems", seeds=["A"], hops=2)
        self.assertEqual(expected[-1]["path"], ["A", "B", "C"])
        with patch.object(graph, "_walk_sql", wraps=graph._walk_sql) as traversal:
            with storage.connect(self.schema, owner=self.owner):
                for hops in (1, 2, 6):
                    rows = graph.search("Lark Systems", seeds=["A"], hops=hops)
                    self.assertEqual(rows, expected[:hops+1])
            with operations.bind(self.owner):
                self.assertEqual(graph.search("Lark Systems", seeds=["A"]), expected)
            self.assertEqual(traversal.call_count, 4)
        restricted = KnowledgeGraph([docs[0], docs[2]])
        with storage.connect(self.schema, owner="bob"):
            hits = restricted.search("Lark Systems", seeds=["A"], hops=6)
            self.assertEqual([h["id"] for h in hits], ["A"])

    def test_equal_graph_scores_keep_discovery_order_when_a_better_path_arrives(self):
        # D is first reached via B, then improved via C. Preserve that earlier
        # discovery when its final weight ties E at the retrieval cutoff.
        texts = dict(A="AB-101 AB-102 AC-103", B="AB-101 AB-102 shared",
                     C="AC-103 CA-101 CA-102 CD-105 CD-106", D="CD-105 CD-106 shared",
                     E="CA-101 CA-102")
        graph = KnowledgeGraph([dict(id=k, title=k, text=text) for k, text in texts.items()])
        expected = graph.search("", seeds=["A"])
        self.assertEqual([row["id"] for row in expected[-2:]], ["D", "E"])
        self.assertEqual(expected[-2]["path"], ["A", "C", "D"])
        self.assertEqual(expected[-2]["score"], expected[-1]["score"])
        with storage.connect(self.schema, owner=self.owner):
            self.assertEqual(graph.search("", seeds=["A"], limit=4), expected[:4])
