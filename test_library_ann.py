"""Exercise the actual library query, including authorization before the cutoff."""
import json
import os
import unittest
from unittest.mock import patch

from psycopg import sql

from calder import benchmark_vectors, library, operations, storage
from calder.lab import Workbench
from calder.testing import workspace


class IndexedSearchTests(unittest.TestCase):
    def setUp(self):
        self.schema = self.enterContext(workspace())
        self.owner = operations.Owner("alice", self.schema)
        self.lab = Workbench(self.schema)
        self.enterContext(patch.dict(os.environ, CALDER_LIBRARY_SEARCH="exact"))

    def test_shortlist_only_contains_allowed_live_versions_and_pins_ids(self):
        docs = [dict(id=f"REC-{i}", title=f"Depot {i}", text=f"Part {i} is due at the shipping depot.")
                for i in range(110)]
        docs[73] = dict(id="REC-73", title="Snow", text="Polar bears have white fur.")
        question = "Polar bears white fur"
        with storage.connect(self.schema, owner=self.owner) as db:
            index = library.Index(db, self.owner, "atlas")
            index.upsert(docs, False)
            exact = index.search(question)["hits"][0]
            self.assertEqual(exact["id"], "REC-73")
            for mode in ("hnsw", "diskann"):
                result = index.search(question, mode=mode)
                self.assertEqual(result["hits"][0], exact)
                self.assertEqual(result["mode"], mode)
                self.assertLessEqual(result["scanned"], 64)
                pinned = index.search("When is REC-98 due?", mode=mode)
                self.assertEqual([h["id"] for h in pinned["hits"]], ["REC-98"])
            index.upsert([dict(id="REC-73", base=1, title="Supplies", text="Paper towels.")], False)
            for mode in ("hnsw", "diskann"):
                self.assertEqual(index.search(question, mode=mode)["hits"], [])
            self.assertEqual(db.execute("SHOW enable_sort").fetchone()[0], "on")
        restricted = operations.Owner("alice", self.schema, docs={"atlas": ["REC-1"]})
        for mode in ("hnsw", "diskann"):
            for query in ("When is REC-98 due?", "shipping depot"):
                result = library.handle(self.lab, restricted, dict(project="atlas", action="search",
                                        question=query, mode=mode))
                self.assertEqual(result["passages"], 1)
                self.assertEqual([h["id"] for h in result["hits"]], [] if "98" in query else ["REC-1"])
        with storage.connect(self.schema, owner="bob") as db:
            self.assertFalse(db.execute("SELECT 1 FROM library_vectors").fetchone())

    def test_mixed_dimensions_use_the_requested_physical_index(self):
        with storage.connect(self.schema, owner=self.owner) as db, \
                patch.dict(os.environ, CALDER_EMBED_MODEL="fixture"), \
                patch("calder.evidence.embed", side_effect=lambda texts: [
                    library._vector(t)*2 for t in texts]):
            index = library.Index(db, self.owner, "atlas")
            docs = [dict(id=f"D{i}", title=f"Freight {i}", text=f"Truck {i} crosses the bridge.")
                    for i in range(80)]
            index.upsert(docs, True)
            db.execute("ANALYZE library_vectors")
            db.execute("ANALYZE library_chunks")
            for mode in ("hnsw", "diskann"):
                for dim, model in ((384, library.OFFLINE), (768, "fixture")):
                    params = (*index.scope, model, [d["id"] for d in docs], [1]*len(docs), *index.scope,
                              json.dumps(library._vector("freight")*(dim//384)), 64)
                    with db.transaction(force_rollback=True):
                        db.execute("SET LOCAL enable_sort=off")
                        statement = sql.SQL("EXPLAIN (ANALYZE, FORMAT JSON) ") + library._ann_query(mode, dim)
                        plan = db.execute(statement, params).fetchone()[0][0]["Plan"]
                        self.assertIn(f"library_{mode}_{dim}", json.dumps(plan))
                    hit = index.search("Truck crosses the bridge", neural=dim==768, mode=mode)
                    self.assertTrue(hit["hits"])
                    self.assertEqual(hit["engine"], model)

    def test_default_applies_to_workflow_and_library_but_explicit_exact_wins(self):
        with patch.dict(os.environ, CALDER_LIBRARY_SEARCH="diskann"):
            library.handle(self.lab, self.owner, dict(project="atlas", action="seed"))
            status = library.handle(self.lab, self.owner, dict(project="atlas", action="status"))
            self.assertEqual(status["default_mode"], "diskann")
            with patch.object(library.Index, "_nearest", autospec=True, return_value={}) as lookup:
                with self.assertRaisesRegex(ValueError, "No indexed passages"):
                    library.snapshot(self.lab, self.owner, "atlas", "When is delivery due?")
                self.assertEqual(lookup.call_args.args[-1], "diskann")
                result = library.handle(self.lab, self.owner, dict(project="atlas", action="search",
                                        question="Harbor Depot", mode="exact"))
                self.assertEqual(result["mode"], "exact")
                self.assertEqual(lookup.call_count, 1)
        with self.assertRaisesRegex(ValueError, "384 or 768"):
            library._ann_query("diskann", 1024)
        with patch.dict(os.environ, CALDER_LIBRARY_SEARCH="unknown"), self.assertRaises(ValueError):
            library.default_mode()

    def test_benchmark_reports_verified_plans_and_memory(self):
        result = benchmark_vectors.run(rows=128, dimensions=64, queries=5, warmup=1, repeats=1,
                                       ef_search=100, diskann_search=250, diskann_rescore=250)
        self.assertEqual(result["results"]["exact"]["recall_at_k"], 1)
        for name in ("diskann", "hnsw"):
            report = result["results"][name]
            self.assertIn("bench_" + name, report["plan"])
            self.assertGreater(report["cached_index_bytes"], 0)
            self.assertGreater(report["queries_per_second"], 0)
            self.assertLessEqual(report["p50_ms"], report["p95_ms"])
