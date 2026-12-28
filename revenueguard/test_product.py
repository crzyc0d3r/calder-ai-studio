"""Reconcile site-level charges and enforce the billing approval boundary."""

import unittest
from copy import deepcopy

if __package__:
    from . import product
else:
    import product


class RevenueTests(unittest.TestCase):
    def setUp(self):
        self.state = product.initial()

    def do(self, action, **data):
        return product.act(self.state, action, data)

    def blocked(self, action, **data):
        before = deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.do(action, **data)
        self.assertEqual(self.state, before, "Rejected actions must leave the ledger intact")

    def test_only_unbilled_signed_installations_enter_the_draft(self):
        report = product.report(self.state)
        self.assertEqual((report["count"], report["total"]), (8, 960_000))
        self.assertEqual(report["issued"], 480_000)
        self.assertEqual(report["posted"], 0)
        self.blocked("approve")
        self.do("draft")
        self.assertEqual([line["site"] for line in self.state["draft"]], [2, 4, 6, 7, 9, 10, 11, 12])
        self.assertEqual(self.state["postings"], [])

    def test_waiver_invalidates_the_draft_and_changes_only_hotel_twelve(self):
        before = product.report(self.state)
        self.do("draft")
        self.do("waiver")
        self.assertIsNone(self.state["draft"])
        self.blocked("approve")
        after = product.report(self.state)
        self.assertEqual((after["count"], after["total"]), (7, 840_000))
        self.assertEqual(after["rows"][:-1], before["rows"][:-1])
        self.assertEqual(after["rows"][-1]["status"], "Waived")
        self.do("draft")
        self.do("waiver")
        self.assertEqual(product.report(self.state), before)
        self.blocked("approve")

    def test_dismissal_restore_and_invalid_site_changes(self):
        for site in (True, 0, 13, 1, 3, "2", None):
            with self.subTest(site=site):
                self.blocked("dismiss", site=site)
        self.do("draft")
        self.do("dismiss", site=2)
        self.blocked("dismiss", site=2)
        self.blocked("approve")
        self.assertEqual(product.report(self.state)["total"], 840_000)
        self.do("draft")
        self.do("restore", site=2)
        self.blocked("approve")
        self.assertEqual(product.report(self.state)["total"], 960_000)

    def test_stale_price_credit_invoice_or_signature_rejects_approval(self):
        for change in ("price", "credit", "invoice", "signature"):
            with self.subTest(change=change):
                self.state = product.initial()
                self.do("draft")
                if change == "price":
                    self.state["orders"][1]["rate"] += 1
                elif change == "credit":
                    self.state["credits"]["2"] = 1
                elif change == "invoice":
                    self.state["invoices"].append({"site": 2, "ref": "INV-900", "cents": 1})
                else:
                    self.state["orders"][1]["accepted"] = False
                self.blocked("approve")
                self.assertEqual(self.state["postings"], [])

    def test_partial_invoices_and_credits_reduce_the_same_line(self):
        self.state["invoices"].extend([
            {"site": 2, "cents": 5_001, "ref": "INV-701"},
            {"site": 2, "cents": 4_999, "ref": "INV-702"},
        ])
        self.state["credits"]["2"] = 7_505
        self.state["credits"]["4"] = 130_000
        self.state["orders"][5]["accepted"] = False
        rows = product.report(self.state)["rows"]
        self.assertEqual(rows[1]["due"], 102_495)
        self.assertEqual(rows[3]["due"], 0)
        self.assertEqual((rows[5]["status"], rows[5]["due"]), ("Unsigned", 0))
        self.do("draft")
        self.do("approve")
        self.assertEqual(product.report(self.state)["total"], 0)

    def test_one_approval_posts_one_batch_and_cannot_be_replayed(self):
        self.do("draft")
        self.do("approve")
        report = product.report(self.state)
        self.assertEqual((report["posted"], report["issued"]), (960_000, 1_440_000))
        self.assertEqual(report["total"], 0)
        self.assertIsNone(self.state["draft"])
        self.assertEqual(len({p["ref"] for p in self.state["postings"]}), 1)
        for action in ("draft", "approve", "waiver"):
            self.blocked(action)

    def test_later_reinstatement_does_not_repeat_prior_corrections(self):
        self.do("dismiss", site=2)
        self.do("draft")
        self.do("approve")
        first_ref = self.state["postings"][0]["ref"]
        self.do("restore", site=2)
        self.do("draft")
        self.assertEqual(len(self.state["draft"]), 1)
        self.assertEqual(self.state["draft"][0]["site"], 2)
        self.assertNotEqual(first_ref, self.state["draft"][0]["ref"])
        self.do("approve")
        self.assertEqual(product.report(self.state)["posted"], 960_000)

    @staticmethod
    def csv(*lines):
        return "work_order,accepted,credit_usd,reference\r\n" + "\r\n".join(lines)

    def test_adjustment_sample_requires_controller_verification(self):
        self.do("draft")
        self.do("adjust", text=self.csv("WO-802,yes,250.25,ADJ-1001", "WO-804,no,0,ADJ-1002"))
        self.assertIsNone(self.state["draft"])
        view = product.report(self.state)
        self.assertEqual((view["total"], view["count"]), (814_975, 7))
        self.assertEqual((view["credit"], view["signed"]), (25_025, 11))
        self.assertTrue(view["requires_review"])
        self.assertEqual(view["rows"][3]["status"], "Unsigned")
        self.do("draft")
        self.blocked("approve")
        for note in ("", "   short   ", "a" * 201, None):
            self.blocked("verify", note=note)
        self.do("verify", note="  Matched the signed credit memo.  ")
        self.assertEqual(self.state["reviews"], [{"note": "Matched the signed credit memo.", "through": 2}])
        self.blocked("verify", note="Repeated review request.")
        self.do("approve")
        result = product.report(self.state)
        self.assertEqual(result["posted"], 814_975)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["paid"], 0)

    def test_amended_credit_replaces_previous_value_and_revokes_review(self):
        self.do("adjust", text=self.csv("WO-802,yes,100.12,ADJ-1"))
        self.do("verify", note="Reviewed adjustment ADJ-1.")
        self.do("draft")
        self.blocked("adjust", text=self.csv("WO-802,yes,200.01,ADJ-1"))
        self.do("adjust", text=self.csv("WO-802,yes,200.01,ADJ-2"))
        result = product.report(self.state)
        self.assertEqual((result["credit"], result["total"]), (20_001, 939_999))
        self.assertTrue(result["requires_review"])
        self.assertIsNone(self.state["draft"])
        self.assertEqual(self.state["reviews"][0]["through"], 1)
        self.assertEqual(len(self.state["imports"]), 2)

    def test_full_credit_removes_charge_without_creating_invoice(self):
        self.do("adjust", text=self.csv("WO-802,yes,1200.00,FULL-1"))
        result = product.report(self.state)
        row = result["rows"][1]
        self.assertEqual((row["status"], row["invoiced"], row["due"]), ("Credited", 0, 0))
        self.assertEqual(result["total"], 840_000)
        self.assertIn(row, result["exceptions"])

    def test_invalid_import_rejects_entire_file(self):
        first = "WO-802,yes,100.00,ADJ-1"
        for bad in ["WO-801,yes,100.00,ADJ-2", "WO-800,yes,100.00,ADJ-2",
                    "WO-802,yes,0,ADJ-2", "WO-804,yes,0,ADJ-1", "WO-804,yes,0,lowercase",
                    "WO-804,yes,1200.01,ADJ-2", "WO-804,no,1.234,ADJ-2", "WO-804,yes,-1,ADJ-2",
                    "WO-804,true,0,ADJ-2", "WO-804,yes,0,ADJ-2,extra", "WO-804,no,0"]:
            with self.subTest(line=bad):
                self.blocked("adjust", text=self.csv(first, bad))
        for text in ("", self.csv(), first, "x" * 12001, None):
            self.blocked("adjust", text=text)

    def test_partial_receipts_and_overpayment_guard(self):
        self.do("draft")
        self.do("approve")
        batch = self.state["postings"][0]["ref"]
        self.do("settle", batch=batch, reference="RC-1", amount="123.45")
        result = product.report(self.state)
        self.assertEqual(result["batches"][batch]["paid"], 12_345)
        self.assertEqual(result["posted"] - result["paid"], 947_655)
        self.blocked("settle", batch=batch, reference="RC-1", amount="123.45")
        for amount in ("0", "0.001", 30, "-1", "9476.56"):
            self.blocked("settle", batch=batch, reference="RC-2", amount=amount)
        self.blocked("settle", batch="COR-000", reference="RC-3", amount="5")
        self.blocked("settle", batch=batch, reference="lowercase", amount="5")
        self.do("settle", batch=batch, reference="RC-2", amount="9476.55")
        self.blocked("settle", batch=batch, reference="RC-3", amount="0.01")
        self.blocked("adjust", text=self.csv("WO-802,yes,50,CREDIT-3"))
        self.assertEqual(product.report(self.state)["paid"], 960_000)

    def test_batch_balances_stay_separate_and_receipt_references_are_unique(self):
        self.do("dismiss", site=2)
        self.do("draft")
        self.do("approve")
        first = self.state["postings"][0]["ref"]
        self.do("restore", site=2)
        self.do("draft")
        self.do("approve")
        second = self.state["postings"][-1]["ref"]
        self.do("settle", batch=first, reference="RC-1", amount="100")
        self.blocked("settle", batch=second, reference="RC-1", amount="100")
        self.do("settle", batch=second, reference="RC-2", amount="1200")
        view = product.report(self.state)
        self.assertEqual(view["batches"][first]["paid"], 10_000)
        self.assertEqual(view["batches"][second]["paid"], 120_000)
        self.assertEqual(view["paid"], 130_000)
        self.assertEqual(view["posted"], 960_000)
        self.assertEqual(view["total"], 0)


if __name__ == "__main__":
    unittest.main()
