import copy
import unittest

if __package__:
    from . import product
else:
    import product


class TestSupplyPilot(unittest.TestCase):
    def setUp(self):
        self.state = product.initial()

    def run_action(self, name, **data):
        product.act(self.state, name, data)

    def reject(self, name, **data):
        before = copy.deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.run_action(name, **data)
        self.assertEqual(self.state, before)

    def test_ranking_and_blocked_quote(self):
        report = product.report(self.state)
        self.assertEqual(report["recommended"], "peninsula")
        self.assertEqual([q["eligible"] for q in report["quotes"]], [True, True, False])
        self.reject("reserve", route="shared")
        self.reject("reserve", route="unknown")

    def test_stock_rechecked_and_escalated(self):
        self.reject("escalate")
        self.run_action("allocate")
        self.reject("reserve", route="peninsula")
        self.assertIsNone(product.report(self.state)["recommended"])
        self.run_action("escalate")
        self.reject("escalate")
        self.run_action("release")
        self.assertFalse(self.state["escalated"])
        self.assertEqual(self.state["free"], 2)
        self.reject("release")

    def test_no_duplicate_delivery_or_reservation(self):
        self.run_action("reserve", route="peninsula", cost=0)
        self.assertEqual(product.report(self.state)["freight"], 185)
        self.reject("reserve", route="east")
        self.reject("release")
        self.reject("deliver", stop="H11", transfer="SJ-247")
        self.reject("dispatch", transfer="other")
        self.run_action("dispatch", transfer="SJ-247")
        self.reject("dispatch", transfer="SJ-247")
        self.reject("deliver", stop="H11", transfer="other")
        self.reject("deliver", stop="H12", transfer="SJ-247")
        self.run_action("deliver", stop="H11", transfer="SJ-247")
        self.reject("deliver", stop="H11", transfer="SJ-247")
        self.run_action("deliver", stop="H12", transfer="SJ-247")
        self.reject("deliver", stop="H12", transfer="SJ-247")
        self.assertEqual(product.report(self.state)["in_transfer"], 0)
        self.assertEqual(self.state["stage"], "complete")

    def test_express_reverses_the_stops(self):
        self.run_action("reserve", route="east")
        view = product.report(self.state)
        self.assertEqual(view["next"], "H12")
        self.assertEqual(view["freight"], 275)
        self.assertEqual(view["covered"], 12)

    def test_dwell_breakpoints_and_approval_integrity(self):
        for dwell, expected in [(0, "peninsula"), (40, "peninsula"), (45, "east"),
                                (75, "east"), (80, None)]:
            with self.subTest(dwell=dwell):
                self.run_action("conditions", profile="supplier", dwell=dwell)
                view = product.report(self.state)
                self.assertEqual(view["recommended"], expected)
                preview = next(p for p in view["preview"] if p["minutes"] == dwell)
                self.assertEqual(preview["recommended"], expected)
        self.run_action("escalate")
        self.run_action("conditions", profile="closure", dwell=0)
        self.assertFalse(self.state["escalated"])
        self.assertEqual(product.report(self.state)["recommended"], "east")
        self.reject("reserve", route="east", approved=True)
        self.reject("authorize")
        self.run_action("review", route="east", cost=0)
        self.assertEqual(self.state["permit"]["cost"], 330)
        self.reject("reserve", route="east")
        self.run_action("authorize")
        self.run_action("conditions", profile="bridge", dwell=0)
        self.reject("reserve", route="east")
        self.run_action("review", route="east")
        self.run_action("authorize")
        self.run_action("reserve", route="east")
        self.assertEqual(product.report(self.state)["freight"], 310)
        self.reject("conditions", profile="supplier", dwell=0)
        self.run_action("cancel", transfer="SJ-247")
        self.assertEqual(self.state["free"], 2)
        self.reject("reserve", route="east")

    def test_validate_controls_and_revoke_authority_on_stock_change(self):
        for value in [False, 15.5, -5, 1, 95, "25", None, []]:
            self.reject("conditions", profile="supplier", dwell=value)
        self.reject("conditions", profile="unknown", dwell=0)
        self.reject("review", route="peninsula")
        self.run_action("conditions", profile="closure", dwell=0)
        self.run_action("review", route="east")
        self.run_action("authorize")
        self.run_action("allocate")
        self.run_action("release")
        self.reject("reserve", route="east")

    def test_delay_before_first_stop_and_diversion_after_it(self):
        ref = {"transfer": "SJ-247"}
        self.run_action("reserve", route="peninsula")
        self.reject("incident", **ref)
        self.run_action("dispatch", **ref)
        self.reject("incident", transfer="wrong")
        self.run_action("incident", **ref)
        self.reject("incident", **ref)
        self.reject("deliver", stop="H11", **ref)
        self.reject("resolve", mode="bogus", **ref)
        wait, bypass = product.report(self.state)["options"]
        self.assertEqual((wait["forecast"]["eta"], wait["forecast"]["penalty"]), ("12:50", 200))
        self.assertEqual((bypass["forecast"]["eta"], bypass["total"]), ("11:35", 255))
        self.run_action("resolve", mode="detour", **ref)
        self.reject("incident", **ref)
        self.run_action("deliver", stop="H11", **ref)
        first_stop = product.report(self.state)["active"]["stops"][0]
        self.run_action("incident", **ref)
        self.reject("resolve", mode="detour", **ref)
        self.run_action("review", **ref)
        self.run_action("authorize")
        self.run_action("resolve", mode="detour", **ref)
        self.reject("resolve", mode="detour", **ref)
        view = product.report(self.state)
        self.assertEqual(view["active"]["stops"][0], first_stop)
        self.assertEqual((view["freight"], view["active"]["eta"]), (380, "12:10"))
        self.assertEqual((view["accrued"], view["exposure"]), (0, 50))
        self.run_action("deliver", stop="H12", **ref)
        view = product.report(self.state)
        self.assertEqual((view["accrued"], view["exposure"], view["covered"]), (50, 0, 11))
        self.reject("incident", **ref)

    def test_waiting_preserves_freight_and_debits_each_late_site_once(self):
        ref = {"transfer": "SJ-247"}
        self.run_action("conditions", profile="supplier", dwell=40)
        self.run_action("reserve", route="peninsula")
        self.run_action("dispatch", **ref)
        self.run_action("incident", **ref)
        self.run_action("resolve", mode="wait", **ref)
        self.assertEqual(product.report(self.state)["freight"], 185)
        for stop in ["H11", "H12"]:
            self.run_action("deliver", stop=stop, **ref)
            self.reject("deliver", stop=stop, **ref)
        final = product.report(self.state)
        self.assertEqual((final["accrued"], final["exposure"]), (300, 0))

    def test_legacy_record_can_finish_without_a_migration(self):
        state = {"free": 0, "stage": "transit", "route": "east", "delivered": ["H12"], "escalated": False}
        self.assertEqual(product.report(state)["next"], "H11")
        product.act(state, "deliver", dict(stop="H11", transfer="SJ-247"))
        self.assertEqual(product.report(state)["freight"], 275)
        self.assertEqual(state["stage"], "complete")

    def test_chain_steps_are_pure_and_reflect_exceptions(self):
        def inspect():
            before = copy.deepcopy(self.state)
            steps = product.insight(self.state, product.report(self.state))
            self.assertEqual(self.state, before)
            self.assertTrue(3 <= len(steps) <= 6)
            for step in steps:
                self.assertEqual(set(step), {"name", "value", "detail", "level"})
                self.assertIn(step["level"], ("ok", "info", "warn"))
                self.assertTrue(all(isinstance(value, str) and value for value in step.values()))
            return steps

        self.assertIn("$185", [step["value"] for step in inspect()])
        self.run_action("allocate")
        self.assertIn("Booking paused", [step["value"] for step in inspect()])
        self.run_action("release")
        self.run_action("reserve", route="east")
        self.run_action("dispatch", transfer="SJ-247")
        self.run_action("incident", transfer="SJ-247")
        self.assertIn("I-880 obstruction", [step["value"] for step in inspect()])
