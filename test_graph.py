"""Native graph, product routing and evidence tests. No web server required."""
import json
import unittest
from copy import deepcopy
from importlib import import_module
from pathlib import Path

from flow import Graph
from research import investigate, rank
from workflows import CLOSED, EVIDENCE, EXECUTE, REVIEW, workflow


def wire(value):
    return json.loads(json.dumps(value, allow_nan=False))


def noop(state, event):
    return {}


class GraphTests(unittest.TestCase):
    def test_graph_introspection_and_malformed_inputs(self):
        graph = Graph("depot","Reserve").node("Reserve",noop,"Confirm").node("Confirm",noop,wait=True)
        self.assertEqual(graph.describe(),[
            dict(name="Reserve", exits=["Confirm"], wait=False),
            dict(name="Confirm", exits=[], wait=True)])
        for invalid in [None, {}, {"state":{}, "cursor":[]}, {"state":0}]:
            with self.assertRaises(ValueError):
                graph.resume(invalid,{})
        with self.assertRaises(ValueError):
            graph.node("Bad",noop,"x","y",choose=False)
        for budget in (None,False,-1,2.5):
            with self.assertRaises(ValueError):
                graph.start({},limit=budget)

    def test_routing_sees_updated_state_and_only_runs_one_branch(self):
        graph = Graph("credit/1", "Check")
        graph.node("Check", lambda s, _: {"covered": s["limit"] >= s["amount"]},
                   "Pass", "Hold", choose=lambda s: "Pass" if s["covered"] else "Hold")
        graph.node("Pass", lambda s, _: {"ok": True})
        graph.node("Hold", lambda s, _: {"ok": False})
        for amount, expected, destination in [(9, True, "Pass"), (10, True, "Pass"), (11, False, "Hold")]:
            with self.subTest(amount=amount):
                run = graph.start({"amount": amount, "limit": 10})
                self.assertIsNone(run["cursor"])
                self.assertIs(run["state"]["ok"], expected)
                self.assertEqual(run["trace"], [
                    {"node": "Check", "next": destination},
                    {"node": destination, "next": None},
                ])

    def test_graph_definition_and_invalid_routes(self):
        graph = Graph("routes", "Start")
        with self.assertRaises(ValueError):
            graph.node("", noop)
        with self.assertRaises(ValueError):
            graph.node("A", noop, "B", "C")
        with self.assertRaises(ValueError):
            graph.node("A", noop, "B", choose=lambda s: "B")
        graph.node("Start", noop, "A", "B", choose=lambda s: "Other")
        graph.node("Other", noop)
        with self.assertRaises(ValueError):
            graph.node("Start", noop)
        with self.assertRaisesRegex(ValueError, "Invalid route"):
            graph.start({})
        with self.assertRaisesRegex(ValueError, "Unknown destination"):
            Graph("broken", "A").node("A", noop, "Undefined").start({})

    def test_each_resume_consumes_one_event_and_can_cross_json_boundaries(self):
        graph = Graph("two-signatures/1", "First")
        graph.node("First", lambda s, e: {"author": e["name"]}, "Prepare", wait=True)
        graph.node("Prepare", lambda s, e: {"event_cleared": e is None}, "Second")
        graph.node("Second", lambda s, e: {"reviewer": e["name"]}, wait=True)
        start = graph.start({})
        self.assertEqual(start["cursor"], "First")
        self.assertEqual(start["trace"], [])
        pending = graph.resume(wire(start), {"name": "Ava"})
        self.assertEqual(pending["cursor"], "Second")
        self.assertEqual(pending["state"], {"author": "Ava", "event_cleared": True})
        done = graph.resume(wire(pending), {"name": "Bo"})
        self.assertIsNone(done["cursor"])
        self.assertEqual(done["state"]["reviewer"], "Bo")
        self.assertEqual(done["trace"], [{"node": "Second", "next": None}])
        with self.assertRaises(ValueError):
            graph.resume(wire(done), {})

    def test_resume_rejects_wrong_graph_non_wait_nodes_and_non_object_events(self):
        graph = Graph("review/3", "Read").node("Read", noop, "Review").node("Review", noop, wait=True)
        checkpoint = graph.start({})
        for patch in ({"graph": "review/2"}, {"cursor": "Read"}, {"cursor": "Missing"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                graph.resume({**checkpoint, **patch}, {})
        with self.assertRaises(ValueError):
            graph.resume(checkpoint, "yes")

    def test_cycles_stop_at_the_budget_before_running_an_extra_node(self):
        calls = []

        def count(state, _):
            calls.append(state["count"])
            return {"count": state["count"] + 1}

        cycle = Graph("cycle", "Again").node("Again", count, "Again")
        with self.assertRaisesRegex(ValueError, "budget"):
            cycle.start({"count": 0}, limit=3)
        self.assertEqual(calls, [0, 1, 2])
        edge = Graph("edge", "Start").node("Start", noop, "Pause").node("Pause", noop, wait=True)
        waiting = edge.start({}, limit=1)
        self.assertEqual(waiting["cursor"], "Pause")
        with self.assertRaisesRegex(ValueError, "budget"):
            edge.resume(waiting, {}, limit=0)
        self.assertIsNone(edge.resume(waiting, {}, limit=1)["cursor"])

    def test_nested_mutation_requires_an_explicit_returned_patch(self):
        def change(state, event):
            state["draft"]["tags"].append("unreturned")
            event["tags"].append("local")
            return {"approved": event["tags"]}

        def route(state):
            state["approved"].clear()
            return "Done"

        graph = Graph("immutable", "Review")
        graph.node("Review", change, "Done", "Stop", choose=route, wait=True)
        graph.node("Done", noop).node("Stop", noop)
        original = {"draft": {"tags": ["source"]}}
        checkpoint = graph.start(original)
        before = deepcopy(checkpoint)
        event = {"tags": ["input"]}
        result = graph.resume(checkpoint, event)
        self.assertEqual(original, {"draft": {"tags": ["source"]}})
        self.assertEqual(checkpoint, before)
        self.assertEqual(event, {"tags": ["input"]})
        self.assertEqual(result["state"]["draft"], original["draft"])
        self.assertEqual(result["state"]["approved"], ["input", "local"])

    def test_non_patch_and_non_json_results_fail(self):
        for patch, error in [(None, TypeError), ({"bad": {1}}, TypeError), ({"bad": float("nan")}, ValueError)]:
            with self.subTest(patch=patch), self.assertRaises(error):
                Graph("broken", "A").node("A", lambda s, e: patch).start({})


# Each release can include just one of the workspaces. Import only products on disk.
CASES = {
    "bidforge": ("signed Northline agreement", "4.2", "still need", EVIDENCE,
                 "partner", {"id": "4.2", "signed": True}, "PARTNER", "documented coverage", REVIEW),
    "fieldsense": ("valve inlet service bulletin", "SB-41A", "VP-14", REVIEW,
                   "scan", {"serial": "CC-07-2271"}, "SB-41B", "VP-18", EVIDENCE),
    "invoiceiq": ("supplier receipts", "REC", "$7,000.00", EVIDENCE,
                  "receipt", {}, "REC", "Ready for review", REVIEW),
    "revenueguard": ("signed waiver W12", "W12", "$9,600.00", REVIEW,
                     "waiver", {}, "W12", "$8,400.00", REVIEW),
    "supplypilot": ("cheapest freight route by noon", "RATE-7", "$185", REVIEW,
                    "allocate", {}, "RATE-7", "buyer decision", EVIDENCE),
}
PRODUCTS = {slug: import_module(f"{slug}.product") for slug in CASES
            if (Path(__file__).parent / slug / "product.py").is_file()}


def ask(slug, checkpoint, question, version):
    state = checkpoint["state"]["case"]
    product = PRODUCTS[slug]
    snapshot = {"state": state, "report": product.report(state), "docs": product.DOCS, "version": version}
    before = deepcopy(snapshot)
    reply = investigate(slug, question, snapshot)
    if snapshot != before:
        raise AssertionError("Evidence retrieval mutated its input")
    return reply


@unittest.skipUnless(PRODUCTS, "No product modules installed")
class ProductGraphTests(unittest.TestCase):
    def test_named_records_are_individually_retrievable(self):
        if "supplypilot" in PRODUCTS:
            flow=workflow("supplypilot",PRODUCTS["supplypilot"])
            reply=ask("supplypilot",flow.start({}),"Why is the consolidated run ineligible?",0)
            self.assertIn("13:05",reply["answer"])
        if "revenueguard" in PRODUCTS:
            flow=workflow("revenueguard",PRODUCTS["revenueguard"])
            before=flow.start({})
            after=flow.resume(before,{"action":"waiver","data":{}})
            self.assertIn("Oakland is unbilled",ask("revenueguard",before,"Oakland",0)["answer"])
            self.assertIn("Oakland is waived",ask("revenueguard",after,"Oakland",1)["answer"])

    def test_route_and_retrieve_again_after_each_live_record_change(self):
        for slug, product in PRODUCTS.items():
            with self.subTest(product=slug):
                question, src, fact, gate, action, data, new_src, new_fact, new_gate = CASES[slug]
                graph = workflow(slug, product)
                first = graph.start({})
                self.assertEqual(first["cursor"], gate)
                changed = graph.resume(wire(first), {"action": action, "data": data})
                self.assertEqual(changed["cursor"], new_gate)
                self.assertEqual(first["state"]["case"], product.initial())
                for version, state, expected_id, expected_fact in (
                        (1, first, src, fact), (2, changed, new_src, new_fact)):
                    reply = ask(slug, state, question, version)
                    self.assertEqual(reply["version"], version)
                    self.assertIn(expected_id, [d["id"] for d in reply["sources"]])
                    self.assertLessEqual(len(reply["sources"]), 3)
                    self.assertIn(expected_fact, reply["answer"])
                    self.assertIn("[1]", reply["answer"])
                    passages = reply["answer"].split("\n\n")[-1].splitlines()
                    self.assertEqual(reply["citations"], list(range(1, len(passages)+1)))
                    for n, passage in enumerate(passages, 1):
                        self.assertTrue(passage.endswith(f" [{n}]"))
                        self.assertIn(passage.removesuffix(f" [{n}]"), reply["sources"][n-1]["text"])
                    self.assertEqual([t["node"] for t in reply["trace"]],
                                     ["Read question", "Search sources", "Rerank passages", "Read live record",
                                      "Evaluate checks", "Evidence gate", "Select excerpts", "Render prompt", "Check citations"])
                reset = graph.resume(wire(changed), {"action": "__reset__", "data": {}})
                self.assertEqual(reset["cursor"], gate)
                self.assertEqual(reset["state"]["case"], product.initial())

    def test_no_match_abstains_before_building_an_answer(self):
        for slug, product in PRODUCTS.items():
            for query in ("quasar luminosity", "the and of"):
                with self.subTest(product=slug, query=query):
                    reply = ask(slug, workflow(slug, product).start({}), query, 7)
                    self.assertEqual(reply["sources"], [])
                    self.assertEqual(reply["version"], 7)
                    self.assertIn("No matching passage", reply["answer"])
                    self.assertNotIn("[1]", reply["answer"])
                    self.assertEqual([t["node"] for t in reply["trace"]], ["Read question","Search sources",
                                     "Rerank passages","Read live record","Evaluate checks","Evidence gate","Withhold answer"])

    def test_source_scope_before_ranking(self):
        for slug in ("fieldsense", "bidforge"):
            if slug not in PRODUCTS:
                continue
            with self.subTest(product=slug):
                graph = workflow(slug, PRODUCTS[slug])
                first = graph.start({})
                action, data = CASES[slug][4:6]
                changed = graph.resume(first, {"action": action, "data": data})
                if slug == "bidforge":
                    self.assertFalse(ask(slug, first, "Northline", 0)["sources"])
                    self.assertEqual(ask(slug, changed, "Northline", 1)["sources"][0]["id"], "PARTNER")
                else:
                    for checkpoint, forbidden in [(first, "SB-41B"), (changed, "SB-41A")]:
                        hits = ask(slug, checkpoint, "service bulletin valve revision", 1)["sources"]
                        self.assertNotIn(forbidden, [doc["id"] for doc in hits])

    def test_changed_business_constraints_reopen_or_clear_checks(self):
        paths = {
            "supplypilot": [
                ("reserve", {"route": "peninsula"}, EXECUTE),
                ("dispatch", {"transfer": "SJ-247"}, EXECUTE),
                ("incident", {"transfer": "SJ-247"}, EVIDENCE),
                ("resolve", {"transfer": "SJ-247", "mode": "wait"}, EXECUTE),
            ],
            "fieldsense": [
                ("select", {"site": "11"}, REVIEW),
                ("dispatch", {"slot": "t1", "serial": "CC-11-4715", "sku": "VP-14"}, EVIDENCE),
                ("measure", {"left": 48, "right": 49}, EXECUTE),
                ("sign", {"passed": True, "note": "Confirmed measured flow."}, CLOSED),
            ],
            "bidforge": [
                ("partner", {"id": "4.2", "signed": True}, REVIEW),
                ("approve", {"id": "4.2"}, EXECUTE),
                ("budget", {"labor": 120, "freight": 200, "reserve": 1000}, EVIDENCE),
                ("ruling", {"lead": "Avery Ross", "decision": "decline", "note": "Below the margin floor."}, CLOSED),
                ("budget", {"labor": 78, "freight": 150, "reserve": 1000}, REVIEW),
                ("ruling", {"lead": "Avery Ross", "decision": "bid", "note": "Budget restored."}, EXECUTE),
                ("bulletin", {}, EVIDENCE),
                ("resolve", {"choice": "clarified"}, REVIEW),
                ("approve", {"id": "4.3"}, REVIEW),
                ("budget", {"labor": 78, "freight": 150, "reserve": 2944}, REVIEW),
                ("advance", {"hours": 48}, REVIEW),
                ("advance", {"hours": 48}, EVIDENCE),
            ],
            "revenueguard": [
                ("adjust", {"text": "work_order,accepted,credit_usd,reference\nWO-802,yes,125.00,ADJ-01"}, EVIDENCE),
                ("verify", {"note": "Credit memo checked."}, REVIEW),
                ("draft", {}, EXECUTE),
                ("approve", {}, CLOSED),
                ("settle", {"batch": "COR-901", "reference": "RC-01", "amount": "100.25"}, CLOSED),
            ],
            "invoiceiq": [
                ("select", {"po": "509"}, EVIDENCE),
                ("receipt", {}, EVIDENCE),
                ("clear", {}, REVIEW),
                ("post", {}, CLOSED),
            ],
        }
        for slug, product in PRODUCTS.items():
            with self.subTest(product=slug):
                graph = workflow(slug, product)
                check = graph.start({})
                for action, data, target in paths[slug]:
                    check = graph.resume(wire(check), {"action": action, "data": data})
                    self.assertEqual(check["cursor"], target, action)

    def test_end_to_end_checkpoints_and_reset(self):
        paths = {
            "revenueguard": [("draft", {}, EXECUTE), ("approve", {}, CLOSED)],
            "invoiceiq": [("receipt", {}, REVIEW), ("post", {}, CLOSED)],
            "bidforge": [("partner", {"id": "4.2", "signed": True}, REVIEW),
                         ("approve", {"id": "4.2"}, EXECUTE), ("export", {"kind": "csv"}, CLOSED)],
            "fieldsense": [("dispatch", {"slot": "t1", "serial": "CC-07-1842", "sku": "VP-14"}, EXECUTE),
                           ("sign", {"passed": True, "note": "Flow test passed"}, CLOSED)],
            "supplypilot": [("reserve", {"route": "peninsula"}, EXECUTE),
                            ("dispatch", {"transfer": "SJ-247"}, EXECUTE),
                            ("deliver", {"transfer": "SJ-247", "stop": "H11"}, EXECUTE),
                            ("deliver", {"transfer": "SJ-247", "stop": "H12"}, CLOSED)],
        }
        for slug, product in PRODUCTS.items():
            with self.subTest(product=slug):
                graph = workflow(slug, product)
                check = graph.start({})
                for action, data, target in paths[slug]:
                    previous = check["cursor"]
                    check = graph.resume(wire(check), {"action": action, "data": data})
                    self.assertEqual(check["cursor"], target)
                    self.assertEqual([t["node"] for t in check["trace"]], [previous, "Check rules"])
                reset = graph.resume(wire(check), {"action": "__reset__", "data": {}})
                self.assertEqual(reset["state"]["case"], product.initial())


class RankTests(unittest.TestCase):
    def test_local_synonym_is_weaker_than_exact_match_and_ties_are_stable(self):
        docs = [{"id": str(i), "title": "", "text": term}
                for i, term in enumerate(["waiver", "waived", "waive", "w12", "amendment"])]
        self.assertEqual([doc["id"] for doc in rank("amendment", docs)], ["4", "0", "1"])
        self.assertEqual(rank("amendment", []), [])


if __name__ == "__main__":
    unittest.main()
