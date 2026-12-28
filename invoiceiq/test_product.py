"""Exercise the vendor invoice boundary with exact cent amounts."""

import unittest
from copy import deepcopy

if __package__:
    from . import product
else:
    import product


def invoice(ref="885", price="$3,500.00", units="12", vendor="Bella Macchine", po="507"):
    return f"Vendor: {vendor}\nPO: {po}\nInvoice: {ref}\nQuantity: {units}\nUnit price: {price}"


class InvoiceTests(unittest.TestCase):
    def setUp(self):
        self.state = product.initial()

    def do(self, action, **data):
        return product.act(self.state, action, data)

    def blocked(self, action, **data):
        before = deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.do(action, **data)
        self.assertEqual(self.state, before, "Rejected changes must leave the invoice intact")

    def test_supplier_receipt_releases_only_the_quantity_hold(self):
        review = product.report(self.state)
        self.assertEqual(review["total"], 4_200_000)
        self.assertEqual(review["held"], 700_000)
        self.assertFalse(review["ready"])
        self.blocked("post")
        self.do("receipt")
        review = product.report(self.state)
        self.assertEqual(review["held"], 0)
        self.assertTrue(review["ready"])
        self.assertFalse(review["posted"])
        self.assertEqual(self.state["ledger"], [])
        self.blocked("receipt")

    def test_duplicate_reference_cannot_replace_the_working_copy(self):
        self.blocked("import", text=invoice(ref="884", price="3511"))
        self.do("import", text=invoice())
        self.blocked("import", text=invoice())
        self.assertEqual(self.state["ref"], "885")

    def test_prior_revisions_and_zero_padded_aliases_cannot_reappear(self):
        self.blocked("import", text=invoice(ref="00884"))
        self.do("import", text=invoice(ref="885"))
        self.do("import", text=invoice(ref="886"))
        for ref in ("884", "885", "0884", "000885", "0886"):
            with self.subTest(ref=ref):
                self.blocked("import", text=invoice(ref=ref))

    def test_journal_balances_and_post_cannot_be_replayed(self):
        self.do("receipt")
        self.do("post")
        self.assertEqual(self.state["ledger"], [
            {"account": "Equipment", "debit": 4_200_000, "credit": 0},
            {"account": "Accounts payable", "debit": 0, "credit": 4_200_000},
        ])
        self.assertTrue(product.report(self.state)["posted"])
        self.assertFalse(product.report(self.state)["ready"])
        for action in ("post", "flag", "receipt", "import"):
            with self.subTest(action=action):
                self.blocked(action, text=invoice())

    def test_one_cent_overcharge_does_not_double_count_missing_units(self):
        self.do("import", text=invoice(price="3500.01"))
        self.assertEqual(product.report(self.state)["held"], 700_012)
        self.do("receipt")
        self.assertEqual(product.report(self.state)["held"], 12)
        self.blocked("post")
        self.do("import", text=invoice(ref="886", price="3499.99"))
        self.blocked("post")
        self.do("import", text=invoice(ref="887"))
        self.assertTrue(product.report(self.state)["ready"])

    def test_order_quantity_mismatch_blocks_even_with_sufficient_receipts(self):
        self.do("receipt")
        self.do("import", text=invoice(units="11"))
        self.assertFalse(product.report(self.state)["ready"])
        self.blocked("post")
        self.do("import", text=invoice(ref="886", units="13"))
        self.assertEqual(product.report(self.state)["held"], 350_000)
        self.blocked("post")

    def test_an_investigation_survives_new_receipts_and_revisions(self):
        self.do("flag")
        self.do("receipt")
        self.do("import", text=invoice())
        self.assertEqual(product.report(self.state)["held"], 4_200_000)
        self.blocked("post")
        self.do("flag")
        self.assertTrue(product.report(self.state)["ready"])

    def test_partial_receipts_reconcile_individually(self):
        for value in (0, -1, 3, 1.5, True, None):
            self.blocked("receipt", qty=value)
        self.do("receipt", qty=1)
        self.assertEqual(product.report(self.state)["held"], 350_000)
        self.blocked("receipt", qty=2)
        self.blocked("post")
        self.do("receipt", qty=1)
        review = product.report(self.state)
        self.assertEqual([item["qty"] for item in review["receipts"]], [10, 1, 1])
        self.assertEqual([item["id"] for item in review["receipts"]], ["GR-201","GR-202","GR-203"])
        self.assertTrue(review["ready"])

    def test_credit_memo_exact_amount_and_review(self):
        self.do("select", po="508")
        self.assertEqual(product.report(self.state)["held"],30_000)
        self.blocked("clear")
        self.blocked("credit", ref="884", amount=30_000)
        for amount in (0, 300, 30_001, 30_000.0):
            self.blocked("credit", ref="907", amount=amount)
        self.do("credit", ref="907", amount=30_000)
        review = product.report(self.state)
        self.assertEqual((review["held"], review["total"], review["gross"]),(0,540_000,570_000))
        self.assertTrue(review["pending"])
        self.blocked("credit", ref="907", amount=30_000)
        self.blocked("post")
        self.do("clear")
        self.do("flag")
        self.do("flag")
        self.blocked("post")
        self.do("clear")
        self.do("post")
        self.assertEqual(product.report(self.state)["posted_all"],540_000)

    def test_revision_archives_credit_and_voids_clearance(self):
        self.do("select", po="508")
        self.do("credit", ref="907", amount=30_000)
        self.do("clear")
        self.do("import", text=invoice(ref="909", po="508", units="6", price="950"))
        self.assertFalse(self.state["clearance"])
        self.assertIsNone(self.state["credit"])
        self.assertEqual(self.state["revisions"][0]["credit"]["id"], "CM-907")
        self.blocked("post")
        self.do("select", po="507")
        self.blocked("import", text=invoice(ref="00909"))
        self.blocked("import", text=invoice(ref="907"))

    def test_price_and_missing_receipt_holds_are_disjoint(self):
        self.do("import", text=invoice(price="3550"))
        r=product.report(self.state)
        self.assertEqual((r["quantity_hold"],r["price_hold"],r["held"]),(710_000,50_000,760_000))
        self.do("credit",ref="885",amount=60_000)
        self.assertEqual(product.report(self.state)["held"],700_000)
        self.blocked("clear")
        self.do("receipt")
        self.blocked("post")
        self.do("clear")
        self.do("post")

    def test_multi_order_ledger_and_legacy_record(self):
        self.state = dict(ref="884",seen=["884"],units=12,price=350000,received=12,ledger=[],flag=False)
        self.assertEqual(product.report(self.state)["receipts"][1]["qty"],2)
        self.do("post")
        self.do("select", po="509")
        self.do("receipt",qty=3)
        self.assertEqual(product.report(self.state)["held"],400_000)
        self.blocked("clear")
        self.do("receipt",qty=1)
        self.blocked("post")
        self.do("clear")
        self.do("post")
        self.do("select",po="507")
        self.blocked("post")
        self.blocked("select",po="507")
        self.blocked("select",po="510")
        review=product.report(self.state)
        self.assertEqual(review["posted_all"],10_600_000)
        self.assertEqual(review["held_all"],30_000)
        self.assertEqual(sum(entry["credit"] for entry in review["journals"]),review["posted_all"])
        self.assertEqual(product.insight(self.state,review)[-1]["level"],"ok")

    def test_reject_unrelated_or_malformed_records(self):
        rejected = [
            invoice(po="508"), invoice(vendor="Different supplier"), invoice(ref="A884"),
            invoice(price="0"), invoice(price="-10"), invoice(price="3,50.00"),
            invoice(price="3500.009"), invoice(price="1e4"), invoice(units="0"),
            invoice(units="12.1"), invoice() + "\nQUANTITY: 12", None, "", "a" * 30001,
        ]
        for index, text in enumerate(rejected):
            with self.subTest(case=index):
                self.blocked("import", text=text)


if __name__ == "__main__":
    unittest.main()
