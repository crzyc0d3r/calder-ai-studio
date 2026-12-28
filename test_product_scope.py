"""Operational evidence for the shared chain and agent readers."""
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from research import investigate, scope


class ProductScopeTests(unittest.TestCase):
    def start(self, slug):
        if not (Path(__file__).parent / slug / "product.py").is_file():
            self.skipTest(f"{slug} is not installed")
        self.slug = slug
        self.product = import_module(f"{slug}.product")
        self.state = self.product.initial()

    def act(self, action, **data):
        self.product.act(self.state, action, data)

    def case(self):
        return dict(state=self.state, report=self.product.report(self.state),
                    docs=self.product.DOCS, version=1, checks=[])

    def records(self):
        docs = scope(dict(slug=self.slug, case=self.case(), question="", full=True))
        records = {doc["id"]: doc["text"] for doc in docs}
        self.assertEqual(len(records), len(docs))
        return records

    def check_hits(self, question, record_id):
        from lab_bridge import build

        case = self.case()
        chain = investigate(self.slug, question, case)
        self.assertIn(record_id, [doc["id"] for doc in chain["sources"]])
        with TemporaryDirectory() as temp:
            lab = build(Path(temp) / "lab.db", {self.slug: self.product}, lambda *_: case)
            agent = lab.open("tester", self.slug, dict(action="preview", question=question,
                                                      config=dict(model="offline")))
            self.assertIn(record_id, [doc["id"] for doc in agent["result"]["hits"]])

    def test_deadline_retrieves_active_quote_without_naming_a_carrier(self):
        self.start("supplypilot")
        question = "Which route meets the delivery deadline?"
        self.check_hits(question, "peninsula")
        self.act("conditions", profile="closure", dwell=0)
        self.check_hits(question, "east")
        records = self.records()
        self.assertIn("12:35", records["peninsula"])
        self.assertIn("$330", records["east"])
        self.assertIn("requires supervisor approval", records["east"])
        self.assertNotIn("$275", records["RATE-7"])
        self.act("review", route="east")
        self.act("authorize")
        self.assertIn("supervisor approved", self.records()["east"])
        self.act("allocate")
        self.assertIn("unavailable", self.records()["east"])

    def test_in_transit_only_the_booked_route_and_incident_options_apply(self):
        self.start("supplypilot")
        self.act("reserve", route="peninsula")
        self.act("dispatch", transfer="SJ-247")
        self.act("incident", transfer="SJ-247")
        records = self.records()
        self.assertNotIn("east", records)
        self.assertNotIn("shared", records)
        self.assertIn("12:50", records["peninsula"])
        self.assertIn("I-280", records["INC"])

    def test_invoice_receipts_hold_and_posting_follow_the_active_order(self):
        self.start("invoiceiq")
        self.assertIn("$7,000.00 on hold", self.records()["INV-884"])
        self.assertNotIn("GR-202", self.records())
        self.act("receipt")
        self.check_hits("Which receipts released invoice 884?", "INV-884")
        self.check_hits("Was GR-202 received?", "GR-202")
        self.assertIn("GR-201, GR-202", self.records()["INV-884"])
        self.assertIn("ready for accounts payable approval", self.records()["INV-884"])
        self.act("post")
        self.assertIn("JE-507", self.records()["INV-884"])
        self.act("select", po="508")
        self.assertFalse({"GR-201", "GR-202", "INV-884", "PO"} & self.records().keys())
        self.act("credit", ref="907", amount=30000)
        self.assertIn("CM-907 offsets $300.00", self.records()["INV-907"])
        self.assertIn("Controller clearance required", self.records()["INV-907"])
        self.act("clear")
        self.assertIn("Controller clearance was granted", self.records()["INV-907"])

    def test_zero_hold_quantity_mismatch_is_distinct_from_price_mismatch(self):
        self.start("invoiceiq")
        for ref, units, price, mismatch in [("888", 9, 3500, True), ("889", 12, 3400, False)]:
            if not mismatch:
                self.act("receipt")
            self.act("import", text=f"Vendor: Bella Macchine\nPO: 507\nInvoice: {ref}\n"
                                    f"Quantity: {units}\nUnit price: {price}")
            order = self.case()["report"]["queue"][0]
            self.assertFalse(order["ready"])
            self.assertEqual(order["held"], 0)
            self.assertEqual(order["quantity_mismatch"], mismatch)

    def test_only_current_serial_and_booking_are_exposed_by_the_work_order(self):
        self.start("fieldsense")
        self.act("scan", serial="CC-07-2271")
        self.assertNotIn("SB-41A", self.records())
        self.assertIn("VP-18", self.records()["FS-0704"])
        self.act("request")
        self.act("receive", sku="VP-18")
        slot = self.case()["report"]["slots"][0]
        self.act("dispatch", slot=slot["id"], serial="CC-07-2271", sku="VP-18")
        self.assertIn(slot["name"], self.records()["FS-0704"])

    def test_remaining_balance_after_partial_settlement(self):
        self.start("revenueguard")
        self.assertNotIn("COR-901", self.records())
        self.act("draft")
        self.act("approve")
        self.act("settle", batch="COR-901", reference="TEST-777", amount="100.00")
        self.assertIn("$9,500.00 still open", self.records()["COR-901"])

    def test_bid_review_tracks_the_current_strategy(self):
        self.start("bidforge")
        before = self.records()["BID"]
        self.assertNotIn("PARTNER", self.records())
        self.act("partner", id="4.2", signed=True)
        self.assertIn("PARTNER", self.records())
        self.assertNotEqual(before, self.records()["BID"])
        self.assertIn(self.case()["report"]["strategy"]["due"], self.records()["BID"])
