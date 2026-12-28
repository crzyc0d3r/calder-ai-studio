"""Offline retrieval quality, graph mechanics and snapshot integrity."""
from concurrent.futures import ThreadPoolExecutor
import json
from math import hypot
from random import Random
import unittest
from unittest.mock import patch
from zlib import crc32

from calder.retrieval import HNSW, HybridIndex


def corpus():
    return [
        dict(id="A", title="Valve repair", text="Pump valve spare inlet seal."),
        dict(id="B", title="Valve repair", text="Seal silicon inlet valve gasket."),
        dict(id="C", title="Notes", text="Leak damaged pump machine."),
        dict(id="D", title="Payables", text="Vendor purchase order due limited expense."),
        dict(id="E", title="Accounts payable", text="Supplier invoice expense ledger due."),
        dict(id="F", title="Customer service", text="Script consultation representative."),
    ]


class VectorTests(unittest.TestCase):
    def test_cosine_scale_invariance_and_ties(self):
        db = HNSW(2)
        self.assertEqual(db.search([1, 0]), [])
        points = [[2, 0], [0, 1], [-4, 0], [3, 0]]
        for row, point in enumerate(points):
            self.assertEqual(db.add(point), row)
        self.assertEqual(db.search([7, 0]), [(0, 1), (3, 1), (1, 0), (2, -1)])
        self.assertEqual(db.search([0, -1], limit=1), [(0, 0)])

    def test_recall_at_five_against_exhaustive_cosine(self):
        rng = Random(492)
        db = HNSW(24)
        points = []
        for _ in range(300):
            vector = [rng.gauss(0, 1) for _ in range(24)]
            db.add(vector)
            length = hypot(*vector)
            points.append([x / length for x in vector])
        self.assertGreaterEqual(db.layers, 2)
        correct = 0
        with patch.object(db, "_layer", wraps=db._layer) as visit:
            for _ in range(80):
                q = [rng.gauss(0, 1) for _ in range(24)]
                exact = sorted(range(len(db)), reverse=True,
                               key=lambda row: sum(x*y for x, y in zip(points[row], q)))[:5]
                hits = db.search(q, limit=5)
                correct += len(set(exact).intersection(i for i, _ in hits))
            self.assertEqual([call.args[2] for call in visit.call_args_list[:db.layers]],
                             list(reversed(range(db.layers))))
        self.assertGreaterEqual(correct / 400, 0.95)

    def test_duplicate_embeddings_keep_the_base_navigable(self):
        db = HNSW(3)
        for _ in range(60):
            db.add([1, 2, 3])
        self.assertEqual([row for row, _ in db.search([1, 2, 3], limit=60)], list(range(60)))
        for row, levels in enumerate(db._links):
            for layer, neighbors in enumerate(levels):
                self.assertLessEqual(len(neighbors), db._M if layer else 2*db._M)
                self.assertNotIn(row, neighbors)
                self.assertEqual(len(neighbors), len(set(neighbors)))
                self.assertTrue(all(len(db._links[i]) > layer for i in neighbors))

    def test_rejects_malformed_coordinates_without_insertion(self):
        for size in (False, 0, -1, 2.5):
            with self.assertRaises(ValueError):
                HNSW(size)
        db = HNSW(2)
        for vector in ([True, 0], [0, 0], [1], [0, 1, 2], ["1", 2], [0, float("nan")], [float("inf"), 0]):
            with self.subTest(vector=vector):
                with self.assertRaises(ValueError):
                    db.add(vector)
                with self.assertRaises(ValueError):
                    db.search(vector)
        self.assertEqual(len(db), 0)
        with self.assertRaises(ValueError):
            db.search([1, 1], ef=0)


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.index = HybridIndex(corpus())

    def test_expected_answers_and_bounded_evidence_fields(self):
        for question, target in (("pump spare", "A"), ("gasket", "B"), ("damaged machine", "C"),
                                 ("vendor purchase order", "D"), ("invoice ledger", "E"),
                                 ("service representative", "F")):
            with self.subTest(question=question):
                hits = self.index.search(question, limit=3)
                self.assertEqual(hits[0]["id"], target)
                self.assertLessEqual(len(hits), 3)
                self.assertEqual([h["score"] for h in hits], sorted((h["score"] for h in hits), reverse=True))
                for hit in hits:
                    json.dumps(hit, allow_nan=False)
                    self.assertTrue(0 <= hit["score"] <= 100)
                    self.assertTrue(-1 <= hit["dense"] <= 1)
                    self.assertTrue(0 <= hit["fusion"] <= 1)
                    self.assertGreaterEqual(hit["lexical"], 0)

    def test_dense_mode_finds_a_related_document_without_the_query_word(self):
        self.assertEqual([h["id"] for h in self.index.search("gasket", "lexical")], ["B"])
        hits = self.index.search("gasket", "dense")
        self.assertIn("A", [h["id"] for h in hits])
        related = next(h for h in hits if h["id"] == "A")
        self.assertGreater(related["dense"], 0.5)
        self.assertEqual(related["lexical"], 0)
        self.assertIsNone(related["lexical_rank"])
        hybrid = self.index.search("gasket")
        self.assertEqual(hybrid[0]["id"], "B")
        self.assertGreater(hybrid[0]["fusion"], hybrid[1]["fusion"])

    def test_bm25_length_normalization_and_phrase_reranking(self):
        docs = [
            dict(id="other", title="Maintenance", text="Valve repair pump"),
            dict(id="exact", title="Maintenance", text="Pump valve repair"),
            dict(id="long", title="Maintenance", text="Pump " + "ordinary " * 60),
        ]
        index = HybridIndex(docs)
        scores = {h["id"]: h["lexical"] for h in index.search("pump", "lexical")}
        self.assertGreater(scores["exact"], scores["long"])
        self.assertEqual(index.search("pump valve", "lexical")[0]["id"], "other")
        first = index.search("pump valve")[0]
        self.assertTrue(first["phrase"])
        self.assertEqual(first["id"], "exact")

    def test_semantic_retrieval_with_no_word_overlap_across_subjects(self):
        docs = [
            dict(id="trail", title="Cycle facility", text="A bicycle reservation requires staff approval."),
            dict(id="courier", title="Outbound", text="Express freight leaves the warehouse every week."),
            dict(
                id="power", title="Facilities", text="Turn off electricity before you repair the equipment."
            ),
            dict(id="desks", title="Reception", text="Activate the laptop at the front desk."),
        ]
        cases = (
            ("bike booking", "trail", {"bike": "bicycle", "booking": "reservation"}),
            ("weekly cargo", "courier", {"weekly": "every week", "cargo": "freight"}),
            (
                "disable electrical power",
                "power",
                {"disable": "turn off", "electrical power": "electricity"},
            ),
            ("enable notebook computer", "desks", {"enable": "activate", "notebook computer": "laptop"}),
        )
        for docs_in_order in (docs, docs[::-1]):
            index = HybridIndex(docs_in_order)
            for q, key, mapping in cases:
                self.assertEqual(index.search(q, "lexical"), [])
                for mode in ("dense", "hybrid"):
                    with self.subTest(q=q, mode=mode):
                        top = index.search(q, mode, limit=1)[0]
                        self.assertEqual(top["id"], key)
                        self.assertEqual(top["semantic_terms"], mapping)
                        self.assertEqual(top["terms"], [])
                        self.assertEqual(top["coverage"], 1)
                        self.assertEqual(top["query_coverage"], 1)

    def test_collection_abbreviations_are_local_and_unambiguous(self):
        sources = [
            dict(
                id="glossary", title="Glossary", text="Small Craft Permit (SCP) for recreational vessels."
            ),
            dict(id="warning", title="Penalty", text="Small Craft Permit renewal incurs a penalty."),
            dict(id="noise", title="Kayaking", text="An old skiff was towed to the pier."),
        ]
        index = HybridIndex(sources)
        self.assertEqual(index.stats()["abbreviations"], 1)
        self.assertEqual(index.search("SCP", "lexical")[0]["id"], "glossary")
        hit = index.search("SCP renewal penalty", mode="dense")[0]
        self.assertEqual(hit["id"], "warning")
        self.assertEqual(hit["semantic_terms"]["scp"], "small craft permit")
        self.assertIn(index.search("craft", mode="hybrid", limit=2)[0]["id"], ("warning", "glossary"))
        unrelated = HybridIndex(sources[1:])
        self.assertEqual(unrelated.search("SCP"), [])
        conflict = dict(id="conflict", title="Competition", text="Seasonal Canoe Prize (SCP) finalists.")
        self.assertEqual(HybridIndex(sources + [conflict]).stats()["abbreviations"], 0)

    def test_user_aliases_transfer_to_snapshots_without_mutating_other_indexes(self):
        docs = [
            dict(id="weather", title="Weather", text="Service the manifold before a cold snap."),
            dict(id="review", title="Notebook", text="Record the freeze date for the archives."),
        ]
        aliases = {"manifold": ["junction valve", "distributor"]}
        index = HybridIndex(docs, aliases=aliases)
        aliases["manifold"].clear()
        self.assertEqual(HybridIndex(docs).search("junction valve"), [])
        self.assertEqual(index.search("junction valve", mode="lexical"), [])
        self.assertEqual(
            index.search("junction valve")[0]["semantic_terms"], {"junction valve": "manifold"}
        )
        self.assertEqual(index.stats()["alias_groups"], 1)
        loaded = HybridIndex.loads(index.dumps())
        self.assertEqual(loaded.search("distributor"), index.search("distributor"))
        self.assertEqual(loaded.dumps(), index.dumps())
        for bad in (
            42,
            {"manifest": []},
            {"manifest": "ledger"},
            {"manifest": [1]},
            {"manifest": [""]},
            {"red": ["color"], "green": ["color"]},
        ):
            with self.subTest(aliases=bad), self.assertRaises(ValueError):
                HybridIndex(docs, aliases=bad)

    def test_corroboration_for_unknown_topics_and_literal_ranking_isolation(self):
        docs = [
            dict(id="harbor", title="Harbor", text="A permit is required for the pier."),
            dict(id="fest", title="Festival", text="Seasonal festival registration."),
        ]
        baseline = HybridIndex(docs)
        adjusted = HybridIndex(docs, aliases={"permit": ["festival"]})

        def raw(db):
            return [(h["id"], h["score"]) for h in db.search("festival permit", mode="lexical")]

        self.assertEqual(raw(baseline), raw(adjusted))
        question = "What acoustic damping material lines the pier?"
        self.assertEqual(baseline.search(question, mode="lexical")[0]["id"], "harbor")
        for mode in ("dense", "hybrid"):
            self.assertEqual(baseline.search(question, mode=mode), [])
        hit = baseline.search("seasonal festival price", mode="hybrid")[0]
        self.assertEqual(hit["id"], "fest")
        self.assertAlmostEqual(hit["coverage"], 2 / 3, places=5)

    def test_unicode_and_abstention(self):
        index = HybridIndex([dict(id="α", title="CAFÉ", text="Crème brûlée")])
        self.assertEqual(index.search("cafe\u0301")[0]["id"], "α")
        for mode in ("lexical", "dense", "hybrid"):
            for unknown in ("What is the wallpaper?", "???", "the", "手順"):
                self.assertEqual(self.index.search(unknown, mode), [])
        self.assertEqual(index.search("café", minimum=100), [])

    def test_caller_mutations_do_not_change_the_index(self):
        docs = corpus()
        idx = HybridIndex(docs)
        docs[1]["text"] = "overwritten"
        hit = idx.search("gasket")[0]
        hit["text"] = "modified"
        hit["terms"].clear()
        self.assertEqual(idx.search("gasket"), self.index.search("gasket"))

    def test_concurrent_reads_are_deterministic(self):
        queries = ["valve", "payment", "pump spare", "vendor"]*10
        with ThreadPoolExecutor(max_workers=4) as pool:
            actual = list(pool.map(self.index.search, queries))
        self.assertEqual(actual, [self.index.search(q) for q in queries])

    def test_roundtrip_retains_embeddings_and_graph_without_refitting(self):
        docs = [dict(id=str(i), title=f"Site {i}", text=f"Unit {i} under policy {i%7}") for i in range(100)]
        index = HybridIndex(docs)
        stats = index.stats()
        self.assertEqual(stats["documents"], len(docs))
        self.assertGreater(stats["layers"], 1)
        self.assertTrue(1 < stats["dimensions"] < len(docs))
        self.assertEqual(json.loads(json.dumps(stats)), stats)
        blob = index.dumps()
        with patch("calder.retrieval._fit", side_effect=AssertionError("Refit on load")), \
             patch.object(HNSW, "add", side_effect=AssertionError("Reinsert on load")):
            restored = HybridIndex.loads(blob)
        self.assertEqual(restored.dumps(), blob)
        self.assertEqual(restored.stats(), stats)
        for mode in ("hybrid", "dense", "lexical"):
            self.assertEqual(restored.search("site 47", mode), index.search("site 47", mode))
        self.assertEqual(restored.search("site 47")[0]["id"], "47")

    def test_invalid_queries_and_documents(self):
        sample = corpus()[0]
        for docs in (None, [], [None], [sample, sample], [dict(sample, id=" ")],
                     [dict(sample, text=12)], [dict(sample, title="", text="the")]):
            with self.assertRaises(ValueError):
                HybridIndex(docs)
        for options in (dict(mode="other"), dict(limit=0), dict(limit=True), dict(minimum=-1),
                        dict(minimum=float("nan")), dict(minimum=101)):
            with self.assertRaises(ValueError):
                self.index.search("inventory", **options)
        for q in (" ", None, ["valve"]):
            with self.assertRaises(ValueError):
                self.index.search(q)

    def test_corruption_and_invalid_snapshot_structures_are_rejected(self):
        blob = self.index.dumps()
        for damaged in (None, "text", b"", blob[:-1], blob[:18] + b"?", b"OTHER" + blob):
            with self.assertRaises(ValueError):
                HybridIndex.loads(damaged)
        header, _, content = blob.partition(b"\n")
        for case in ("shape", "nonfinite", "levels", "missing", "edge", "vocabulary"):
            data = json.loads(content[4:])
            first = next(iter(data["basis"]))
            if case == "shape":
                data["basis"][first] = []
            elif case == "nonfinite":
                data["basis"][first][0] = float("nan")
            elif case == "levels":
                data["links"][0] = []
            elif case == "missing":
                data["links"][0][0] = []
            elif case == "edge":
                data["links"][0][0] = [999]
            else:
                del data["basis"][first]
            payload = json.dumps(data).encode()
            invalid = header + b"\n" + crc32(payload).to_bytes(4, "big") + payload
            with self.subTest(case=case), self.assertRaises(ValueError):
                HybridIndex.loads(invalid)


if __name__ == "__main__":
    unittest.main()
