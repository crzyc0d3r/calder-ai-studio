"""Tests for the approval boundary and evidence invalidation."""
import csv
import io
import unittest
from copy import deepcopy
import json

if __package__:
    from . import product
else:
    import product


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.bid = product.initial()

    def do(self, action, key="4.2", **params):
        return product.act(self.bid, action, {"id": key, **params})

    def approve_bid(self):
        self.do("partner", signed=True)
        self.do("approve")

    def test_scope(self):
        view = product.report(self.bid)
        self.assertEqual(view["reviewed"], 4)
        self.assertEqual(view["sites"], ["MAP"] * 10 + [None, None])
        self.assertNotIn("PARTNER", view["options"])

    def test_claim_cannot_override_missing_agreement(self):
        self.do("save", answer="All sites covered.", owner="Maya Chen")
        for action in ("approve", "export"):
            with self.assertRaises(ValueError):
                self.do(action, kind="csv")
        self.assertIsNone(self.bid["export"])

    def test_approval_and_exports(self):
        self.do("partner", signed=True)
        self.assertIn("PARTNER", product.report(self.bid)["options"])
        with self.assertRaises(ValueError):
            self.do("export", kind="txt")
        self.do("approve")
        self.do("export", kind="txt")
        self.assertIn("Partner agreement, p. 2", self.bid["export"]["content"])
        self.do("export", kind="csv")
        matrix = list(csv.DictReader(io.StringIO(self.bid["export"]["content"])))
        self.assertEqual(len(matrix), 5)
        self.assertEqual(matrix[2]["Evidence"], "Service map, p. 3 | Partner agreement, p. 2")
        with self.assertRaises(ValueError):
            self.do("export", kind="zip")

    def test_assignment_or_edit_revokes_export(self):
        self.approve_bid()
        self.do("export", kind="txt")
        self.do("assign", "3.1", owner="Sam Rivera")
        self.assertIsNone(self.bid["export"])
        self.assertFalse(product.report(self.bid)["ready"])
        self.do("approve", "3.1")
        self.do("save", "3.1", owner="Maya Chen", answer="The fee is $1,200.")
        with self.assertRaises(ValueError):
            self.do("export", kind="csv")

    def test_addendum_needs_active_evidence(self):
        self.do("import", text="Background\nAll field crews must meet the SLA.\nAll field crews must meet the SLA.")
        self.assertEqual(len(self.bid["rows"]), 6)
        params = dict(owner="Leo Parker", answer="Northline will cover 11 and 12.", ref="PARTNER")
        with self.assertRaises(ValueError):
            self.do("save", "A1", **params)
        self.approve_bid()
        self.do("save", "A1", **params)
        self.do("approve", "A1")
        self.assertTrue(product.report(self.bid)["ready"])
        self.do("partner", signed=False)
        self.assertEqual(product.report(self.bid)["reviewed"], 4)
        self.assertEqual(self.bid["rows"][-1]["refs"], [])
        self.do("partner", signed=True)
        with self.assertRaises(ValueError):
            self.do("approve", "A1")

    def test_invalid_data(self):
        for text in ("", "No obligations.", "must " + "x"*900,
                     "\n".join(f"shall {n}" for n in range(13))):
            with self.assertRaises(ValueError):
                self.do("import", text=text)
        for action, data in [("assign", {"owner": "Unknown"}), ("partner", {"signed": "yes"}),
                             ("approve", {"key":"9.9"}), ("unknown", {})]:
            with self.assertRaises(ValueError):
                self.do(action, **data)
        self.assertEqual(self.bid, product.initial())

    def test_csv_formula_guard(self):
        self.approve_bid()
        self.do("save", owner="Leo Parker", answer="\t=SUM(A1:A4)")
        self.do("approve")
        self.do("export", kind="csv")
        self.assertIn("'=SUM(A1:A4)", self.bid["export"]["content"])

    def evaluate(self):
        return product.report(self.bid)["strategy"]

    def decide(self, decision="bid"):
        self.do("ruling", decision=decision, lead="Avery Ross", note="Reviewed coverage and costs.")

    def test_old_snapshots_and_chain_insight(self):
        # Previous releases persist only partner, rows and export.
        self.assertNotIn("plan", self.bid)
        before = deepcopy(self.bid)
        view = product.report(self.bid)
        sequence = product.insight(self.bid, view)
        self.assertEqual(self.bid, before)
        self.assertEqual(view["strategy"]["score"], 89)
        self.assertEqual(sequence[1]["level"], "warn")
        self.assertEqual(sequence[-1]["value"], "Hold · 89/100")
        self.approve_bid()
        self.assertEqual(product.insight(self.bid, product.report(self.bid))[-1]["level"], "ok")
        self.assertEqual(self.evaluate()["score"], 100)

    def test_adopting_conflict_retires_obsolete_sources_and_requires_owner_review(self):
        self.approve_bid()
        self.do("export", kind="txt")
        self.do("bulletin")
        self.assertIsNone(self.bid["export"])
        self.assertEqual(self.evaluate()["remaining"], 56)
        with self.assertRaises(ValueError):
            self.do("approve", "4.3")
        self.do("resolve", choice="adopted")
        self.assertNotIn("TRAIN", product.report(self.bid)["options"])
        self.assertIn("90 minutes", self.bid["rows"][3]["clause"])
        self.assertEqual(self.evaluate()["hours"], 102)
        self.assertEqual(self.evaluate()["profit"], 3_204)
        with self.assertRaises(ValueError):
            self.decide()
        self.do("workshop")
        self.do("approve", "4.3")
        self.assertEqual(self.evaluate()["recommendation"], "Bid")
        self.assertFalse(product.report(self.bid)["ready"])
        self.decide()
        self.bid = json.loads(json.dumps(self.bid))
        self.do("export", kind="txt")
        self.assertIn("Extended workshop order", self.bid["export"]["content"])
        self.assertNotIn("60-minute", self.bid["export"]["content"])

    def test_clarification_retains_original_plan_with_fresh_signoff(self):
        self.approve_bid()
        self.do("bulletin")
        self.do("resolve", choice="clarified")
        self.assertEqual(self.evaluate()["remaining"], 104)
        self.assertEqual(self.evaluate()["hours"], 96)
        self.assertFalse(product.report(self.bid)["rows"][3]["reviewed"])
        self.do("approve", "4.3")
        self.decide()
        self.assertTrue(product.report(self.bid)["ready"])
        self.do("assign", "4.3", owner="Nora Ellis")
        self.assertIsNone(self.evaluate()["ruling"])
        self.assertFalse(product.report(self.bid)["ready"])

    def test_deadline_extension_once_only_and_recompute_time_budget(self):
        self.approve_bid()
        self.do("bulletin")
        self.do("resolve", choice="adopted")
        self.do("workshop")
        self.do("approve", "4.3")
        self.do("advance", hours=48)
        self.do("advance", hours=12)
        self.assertEqual(self.evaluate()["remaining"], -4)
        self.assertEqual(self.evaluate()["recommendation"], "No bid")
        with self.assertRaises(ValueError):
            self.decide()
        self.do("extension")
        self.assertEqual(self.evaluate()["remaining"], 44)
        self.decide()
        self.assertTrue(product.report(self.bid)["ready"])
        with self.assertRaises(ValueError):
            self.do("extension")
        self.do("advance", hours=4)
        self.assertFalse(product.report(self.bid)["ready"])

    def test_owner_queue_runs_in_parallel(self):
        self.approve_bid()
        self.assertEqual(self.evaluate()["runway"], 4)
        self.do("reopen", "4.2")
        self.do("reopen", "5.1")
        self.assertEqual(self.evaluate()["runway"], 8)
        self.do("assign", "5.1", owner="Maya Chen")
        self.assertEqual(self.evaluate()["runway"], 6)

    def test_margin_floor_and_decline_override(self):
        self.approve_bid()
        self.do("budget", labor=78, freight=150, reserve=2945)
        self.assertEqual(self.evaluate()["profit"], 1727)
        self.assertEqual(self.evaluate()["recommendation"], "No bid")
        with self.assertRaises(ValueError):
            self.decide()
        self.do("budget", labor=78, freight=150, reserve=2944)
        self.assertEqual(self.evaluate()["recommendation"], "Bid")
        self.decide("decline")
        with self.assertRaises(ValueError):
            self.do("export", kind="csv")
        self.decide()
        self.do("export", kind="csv")
        self.do("budget", labor=100, freight=200, reserve=2000)
        self.assertIsNone(self.bid["export"])
        self.assertIsNone(self.evaluate()["ruling"])

    def test_bad_strategy_input_leaves_previous_review_intact(self):
        self.approve_bid()
        self.decide()
        before = deepcopy(self.bid)
        for action, params in [
            ("budget", dict(labor=78, freight=50, reserve=True)),
            ("budget", dict(labor=100.1, freight=50, reserve=0)),
            ("advance", dict(hours=-24)),
            ("workshop", {}), ("resolve", dict(choice="adopted")), ("extension", {}),
            ("ruling", dict(lead="Avery Ross", decision="bid", note="x")),
        ]:
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.do(action, **params)
            self.assertEqual(self.bid, before)


if __name__ == "__main__":
    unittest.main()
