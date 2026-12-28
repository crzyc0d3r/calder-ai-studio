"""Regression cases for FieldSense, runnable with Python's standard test runner."""

import unittest
from copy import deepcopy

if __package__:
    from . import product
else:
    import product


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.case = product.initial()

    def step(self, action, **values):
        summary = product.act(self.case, action, values)
        self.assertTrue(summary)
        return product.report(self.case)

    def reject(self, action, **values):
        original = deepcopy(self.case)
        with self.assertRaises(ValueError):
            product.act(self.case, action, values)
        self.assertEqual(self.case, original)

    def schedule(self):
        report = product.report(self.case)
        return self.step("dispatch", slot=report["slots"][0]["id"],
                         serial=self.case["serial"], sku=report["sku"])

    def test_register_and_bulletins(self):
        for serial in product.ASSETS:
            report = self.step("scan", serial=serial)
            source = next(d for d in product.DOCS if d["id"] == report["bulletin"])
            self.assertIn(report["sku"], source["text"])
            self.assertIn(report["fit"], source["text"])
            self.assertIn(f"Kit {report['kit']}", source["text"])

    def test_unknown_serial_and_unknown_action_preserve_state(self):
        for invalid in ["", "CC-07-0000", ["CC-07-1842"], None]:
            self.reject("scan", serial=invalid)
        self.reject("override", role="admin")

    def test_only_the_right_technician_and_kit_can_travel(self):
        self.reject("dispatch", slot="t3", serial="CC-07-1842", sku="VP-14")
        self.reject("dispatch", slot="t1", serial="CC-07-1842", sku="VP-18")
        self.reject("dispatch", slot="t1", serial="CC-07-2271", sku="VP-14")
        self.reject("request")
        self.assertEqual(self.schedule()["available"], 3)
        self.reject("dispatch", slot="t1", serial="CC-07-1842", sku="VP-14")
        self.reject("scan", serial="CC-07-2271")
        self.assertEqual(self.step("cancel")["available"], 4)
        self.reject("cancel")

    def test_replacement_requires_a_matching_transfer(self):
        report = self.step("scan", serial="CC-07-2271")
        self.assertEqual((report["phase"], report["kit"]), ("short", "B"))
        self.reject("dispatch", slot="t2", serial="CC-07-2271", sku="VP-18")
        self.reject("receive", sku="VP-18")
        self.assertEqual(self.step("request")["phase"], "ordered")
        self.reject("request")
        self.reject("scan", serial="CC-07-1842")
        self.reject("receive", sku="VP-14")
        self.assertEqual(self.step("receive", sku="VP-18")["available"], 1)
        self.reject("receive", sku="VP-18")
        self.reject("dispatch", slot="t1", serial="CC-07-2271", sku="VP-18")
        self.assertEqual(self.schedule()["phase"], "booked")
        self.assertEqual(self.case["stock"], {"A": 4, "B": 0})
        self.assertEqual(self.step("cancel")["available"], 1)

    def test_signoff_requires_result_and_service_note(self):
        self.reject("sign", passed=True, note="Normal")
        self.schedule()
        for invalid in ["", "   ", "xx", "x"*301, None, 77]:
            self.reject("sign", passed=True, note=invalid)
        for invalid in ["yes", 1, None]:
            self.reject("sign", passed=invalid, note="Normal")
        report = self.step("sign", passed=True, note="  Flow restored.  ")
        self.assertEqual(report["phase"], "closed")
        self.assertEqual(self.case["outcome"]["note"], "Flow restored.")
        self.reject("cancel")
        self.reject("sign", passed=True, note="Normal")

    def test_failed_result_escalates(self):
        self.schedule()
        self.assertEqual(self.step("sign", passed=False, note="Repeat fault")["phase"], "escalated")
        self.reject("sign", passed=True, note="Cleared")

    def test_isolation(self):
        self.schedule()
        self.assertEqual(product.initial()["stock"], {"A": 4, "B": 0})

    def test_shared_queue_and_legacy_case(self):
        self.case.pop("others")
        self.case.pop("visits")
        self.case.pop("readings")
        self.schedule()
        next_site = self.step("select", site="11")
        self.assertEqual(next_site["available"], 3)
        self.assertEqual([slot["id"] for slot in next_site["slots"]], ["t2"])
        self.reject("scan", serial="CC-07-1842")
        self.reject("dispatch", slot="t1", serial="CC-11-4715", sku="VP-14")
        self.schedule()
        self.assertEqual(self.step("select", site="07")["phase"], "booked")
        self.assertEqual(self.step("cancel")["available"], 3)
        other = self.step("select", site="11")
        self.assertEqual(other["phase"], "booked")
        self.assertEqual(self.case["booking"]["id"], "t2")

    def test_evidence_blocks_unsupported_pass_and_locks_the_visit(self):
        self.step("select", site="11")
        self.schedule()
        self.reject("sign", passed=True, note="No measurements")
        for fail in (-1, 151, 4.9, True, None):
            self.reject("measure", left=fail, right=44)
        self.assertFalse(self.step("measure", left=41, right=50)["latest"]["passed"])
        self.reject("sign", passed=True, note="Unbalanced")
        self.reject("cancel")
        self.assertTrue(self.step("measure", left=41, right=49)["latest"]["passed"])
        self.reject("sign", passed=False, note="Invalid")
        self.assertEqual(self.step("sign", passed=True, note="Passed repeat test")["phase"], "closed")
        self.reject("followup")

    def test_senior_followup_preserves_signed_visit_and_uses_fresh_reservation(self):
        self.schedule()
        self.step("measure", left=20, right=21)
        self.step("sign", passed=False, note="Under target")
        follow = self.step("followup")
        self.assertEqual(self.case["visits"][0]["outcome"]["note"], "Under target")
        self.assertIsNone(follow["latest"])
        self.assertEqual([s["id"] for s in follow["slots"]], ["t2-1"])
        self.assertEqual(self.schedule()["available"], 2)
        self.reject("sign", passed=True, note="No evidence")
        self.step("measure", left=58, right=53)
        closed = self.step("sign", passed=True, note="Verified on site")
        self.assertEqual(product.insight(self.case, closed)[-1]["level"], "ok")

    def test_transfers_are_linked_to_the_requester(self):
        self.step("scan", serial="CC-07-2271")
        self.step("request")
        self.step("select", site="03")
        self.reject("receive", sku="VP-18")
        self.step("request")
        self.step("receive", sku="VP-18")
        self.assertEqual(self.step("select", site="07")["phase"], "ordered")
        self.assertEqual(self.step("receive", sku="VP-18")["available"], 2)


if __name__ == "__main__":
    unittest.main()
