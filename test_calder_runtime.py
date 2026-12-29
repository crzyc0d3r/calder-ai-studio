"""Offline runtime and evaluation tests using a small, independently labeled corpus."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from calder import storage
from calder.testing import workspace
from calder.evaluation import audit, benchmark
from calder.memory import Memory
from calder.runtime import Team, configuration, excerpts


DOCS = [
    {"id": "A", "title": "Return policy RT-15",
     "text": "Return requests require an original receipt within 30 days. The depot uses Northstar Desk."},
    {"id": "B", "title": "Regional service",
     "text": "Northstar Desk operates Meridian Warehouse. The facility closes at 18:00."},
    {"id": "C", "title": "Inspections",
     "text": "Meridian Warehouse requires a sealed carton for inspection."},
    {"id": "D", "title": "Security", "text": "Staff badges expire after 90 days."},
]
CHECKS = [{"name": "Seal", "level": "warn"}, {"name": "Receipt", "level": "ok"}]
FACTS = "Two cartons await inspection."


def steps(state):
    return [event["key"] for event in state["events"]]


def wire(state):
    return json.loads(json.dumps(state, allow_nan=False))


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.team = Team(DOCS, facts=FACTS, checks=CHECKS)

    def test_plan_routes_identifiers_relationships_and_ordinary_queries(self):
        for question, method in (("RT-15", "lexical"),
                                 ("How is Northstar Desk linked to Meridian Warehouse?", "graph"),
                                 ("Return requests", "hybrid")):
            with self.subTest(question=question):
                state = self.team.run(question)
                self.assertEqual(state["method"], method)
                self.assertEqual(state["status"], "answered")
                self.assertEqual(steps(state)[0], "plan")
                self.assertEqual("graph" in steps(state), method == "graph")
                self.assertTrue(state["audit"]["passed"])
                self.assertEqual(state["flags"], ["Seal"])
                self.assertEqual(state["sources"][0]["id"], "case:live")
                self.assertNotIn(FACTS, state["answer"])
                if method == "graph":
                    self.assertLess(steps(state).index("search"), steps(state).index("graph"))
                    paths = next(event["output"]["paths"] for event in state["events"]
                                 if event["key"] == "graph")
                    self.assertTrue(paths)
                    for path in paths:
                        self.assertEqual(path["id"], path["path"][-1])
                        self.assertLessEqual(len(path["path"]), state["config"]["hops"] + 1)

    def test_low_query_coverage_triggers_a_second_specialist_in_auto_mode(self):
        question = "Return requests drift basalt gecko helix"
        auto = self.team.run(question)
        self.assertEqual(auto["events"][0]["output"]["method"], "hybrid")
        search = next(e for e in auto["events"] if e["key"] == "search")
        self.assertTrue(search["output"]["escalation"])
        self.assertEqual(search["next"], "graph")
        explicit = self.team.run(question, {"mode": "hybrid"})
        self.assertNotIn("graph", steps(explicit))

    def test_explicit_dense_search_and_reordered_tools(self):
        order = ["record", "search", "recall"]
        state = self.team.run("Staff badges", {"mode": "dense", "order": order, "limit": 1})
        self.assertEqual(steps(state), ["plan", *order, "write", "audit"])
        self.assertEqual([hit["id"] for hit in state["hits"]], ["D"])
        self.assertEqual([doc["id"] for doc in state["sources"]], ["case:live", "D"])
        self.assertIn("90 days. [2]", state["answer"])

    def test_record_step_is_optional_and_only_evidence_is_cited(self):
        bare = Team(DOCS).run("RT-15")
        self.assertNotIn("record", steps(bare))
        self.assertEqual(bare["sources"][0]["id"], "A")
        isolated = self.team.run("RT-15", {"order": ["search"]})
        self.assertEqual(steps(isolated), ["plan", "search", "write", "audit"])
        self.assertEqual(isolated["facts"], "")
        self.assertNotIn(FACTS, isolated["answer"])

    def test_memory_guides_automatic_search_without_becoming_a_source(self):
        with workspace() as database, storage.connect(database) as db:
            book = Memory(db, "operator", "returns")
            book.remember("procedural", "Staff badges search=lexical", "Desk manual")
            book.remember("semantic", "Staff badges search=graph", "Unverified note")
            notes = book.recall("staff badges")
        state = self.team.run("Staff badges", memories=notes)
        self.assertEqual(state["method"], "lexical")
        self.assertEqual(state["recall"], notes)
        self.assertTrue(all(doc["id"] in {"case:live", "D"} for doc in state["sources"]))
        self.assertNotIn("search=", state["answer"])
        explicit = self.team.run("Staff badges", {"mode": "dense"}, memories=notes)
        self.assertEqual(explicit["method"], "dense")
        semantic_only = [note for note in notes if note["kind"] == "semantic"]
        unaffected = self.team.run("Staff badges", memories=semantic_only)
        self.assertEqual(unaffected["method"], "hybrid")

    def test_missing_evidence_retries_once_and_withholds_even_with_memory_and_facts(self):
        notes = [{"text": "quasarxy", "kind": "episodic"} for _ in range(7)]
        state = self.team.run("quasarxy", memories=notes)
        self.assertEqual(state["status"], "abstained")
        self.assertEqual(len(state["recall"]), 5)
        self.assertEqual(steps(state)[-2:], ["retry", "stop"])
        self.assertEqual(steps(state).count("retry"), 1)
        self.assertNotIn("write", steps(state))
        self.assertEqual(state["sources"], [])
        self.assertEqual(state["events"][-1]["output"]["reason"], "retrieval")
        self.assertNotIn(FACTS, state["answer"])

    def test_unknown_order_cannot_match_a_shared_prefix_or_be_revived_by_graph(self):
        docs=[{"id":"SO-318","title":"Depot order","text":"Harbor Depot sends the first order."},
              {"id":"A","title":"Shipping","text":"Harbor Depot ships SO-913 via courier."}]
        team=Team(docs)
        for method in ("lexical","dense","hybrid","graph","auto"):
            for question in ("Where is SO-7777?", "How does SO-7777 affect SO-318?"):
                with self.subTest(method=method,question=question):
                    run=team.run(question,{"mode":method})
                    self.assertEqual(run["status"],"abstained")
                    self.assertFalse(run["sources"])
            if method!="auto":
                self.assertEqual(team.search("Where is so-318?",method)[0]["id"],"SO-318")
        self.assertEqual([d["id"] for d in team.search("SO-913")],["A"])

    def test_retry_records_the_method_that_supplied_the_answer(self):
        team=Team(DOCS)
        with patch.object(team.graph,"search",return_value=[]):
            state=team.run("How is Northstar Desk linked to Meridian Warehouse?")
        self.assertEqual(state["status"],"answered")
        self.assertIn("retry",steps(state))
        self.assertEqual(state["method"],"hybrid")

    def test_threshold_can_reject_existing_hits_without_retrying_explicit_mode(self):
        state = self.team.run("Staff badges", {"mode": "lexical", "minimum": 100})
        search = next(e["output"] for e in state["events"] if e["key"] == "search")
        self.assertTrue(search["results"])
        self.assertEqual(search["retained"], 0)
        self.assertEqual(state["status"], "abstained")
        self.assertNotIn("retry", steps(state))

    def test_checkpoint_json_roundtrip_and_parent_trace(self):
        state = self.team.start("Return requests")
        while state["status"] == "running":
            original = deepcopy(state)
            next_state = self.team.advance(state)
            self.assertEqual(state, original)
            self.assertEqual(next_state["events"][-1]["key"], original["next"])
            state = wire(next_state)
        self.assertIsNone(state["next"])
        with self.assertRaises(ValueError):
            self.team.advance(state)
        trace = wire(self.team.trace(state))
        self.assertEqual(trace["result"], state["answer"])
        self.assertEqual(len(trace["spans"]), len(state["events"]))
        for index, span in enumerate(trace["spans"]):
            self.assertEqual(span["id"], str(index + 1))
            self.assertEqual(span["parents"], [str(index)] if index else [])
            self.assertEqual(span["inputs"]["assigned"], state["events"][index]["agent"])
            self.assertGreaterEqual(span["ms"], 0)
        self.assertAlmostEqual(sum(s["ms"] for s in trace["spans"]), trace["duration"], places=3)

    def test_handed_out_record_checkpoint_cannot_mutate_team_checks(self):
        first = self.team.start("Staff badges", {"order": ["record", "search"]})
        planned = self.team.advance(first)
        recorded = self.team.advance(planned)
        self.assertEqual(recorded["events"][-1]["key"], "record")
        emitted = recorded["events"][-1]["output"]["checks"]
        emitted[0]["level"] = "ok"
        emitted.clear()
        self.assertEqual(self.team.checks, CHECKS)
        fresh = self.team.advance(planned)
        self.assertEqual(fresh["events"][-1]["output"]["checks"], CHECKS)
        self.assertEqual(fresh["flags"], ["Seal"])

    def test_an_exhausted_checkpoint_cannot_execute_another_step(self):
        state = self.team.start("Return requests")
        state["events"] = [{} for _ in range(14)]
        with self.assertRaises(ValueError):
            self.team.advance(state)

    def test_fake_inference_schedules_only_ready_tools_and_writes_cited_answer(self):
        calls = []

        def fake(task, payload):
            calls.append((task, deepcopy(payload)))
            if task == "schedule":
                self.assertNotIn("graph", payload["allowed"])
                return "record" if "record" in payload["allowed"] else payload["allowed"][0]
            self.assertEqual(task, "write")
            self.assertEqual(payload["evidence"][0], {"ref": 1, "text": FACTS})
            self.assertEqual(payload["evidence"][1]["text"], DOCS[3]["text"])
            return "Staff badges expire after 90 days. [2]"

        team = Team(DOCS, facts=FACTS, inference=fake)
        result = team.run("Staff badges", {"model": True})
        self.assertEqual(steps(result)[1], "record")
        self.assertEqual(calls[0][1]["observations"], [result["events"][0]["summary"]])
        self.assertEqual(calls[1][1]["observations"][-1],result["events"][1]["summary"])
        self.assertEqual(calls[-1][0], "write")
        self.assertEqual(result["status"], "answered")
        self.assertNotIn("repair", steps(result))
        self.assertTrue(result["audit"]["passed"])

    def test_invalid_planner_and_missing_model_are_rejected(self):
        with self.assertRaises(ValueError):
            self.team.start("Return requests", {"model": True})
        # A custom adapter cannot fabricate a parallel turn without native call IDs.
        for choice in ("graph", "undeclared", "write", ["search", "record"]):
            with self.subTest(choice=choice), self.assertRaises(ValueError):
                Team(DOCS, inference=lambda task, payload: choice).run("Return requests", {"model": True})

    def test_unsupported_inference_replaced_by_extract_and_reaudited(self):
        def wrong_number(task, payload):
            self.assertEqual(task, "write")
            return "Staff badges expire after 900 days. [1]"

        state = Team(DOCS, inference=wrong_number).run("Staff badges",
                                                      {"order": ["search"], "model": True})
        self.assertEqual(steps(state)[-4:], ["write", "audit", "repair", "audit"])
        self.assertFalse(state["events"][-3]["output"]["passed"])
        self.assertTrue(state["audit"]["passed"])
        self.assertNotIn("900", state["answer"])
        self.assertEqual(state["answer"], DOCS[3]["text"] + " [1]")

    def test_repair_budget_prevents_unbounded_retry_on_empty_claim(self):
        docs = [{"id": "empty", "title": "Vendor policies", "text": "the and of"}]
        state = Team(docs).run("Vendor policies", {"order": ["search"]})
        self.assertEqual(state["status"], "abstained")
        self.assertEqual(steps(state).count("repair"), 1)
        self.assertEqual(steps(state).count("audit"), 2)
        self.assertEqual(state["events"][-1]["output"]["reason"], "review")

    def test_configuration_is_validated_and_copied(self):
        valid = {"order": ["recall", "search"]}
        copy = configuration(valid)
        copy["order"].clear()
        self.assertEqual(valid["order"], ["recall", "search"])
        for config in ([], {"extra": False}, {"mode": "invalid"}, {"model": 1},
                       {"limit": 0}, {"limit": 7}, {"limit": True}, {"minimum": 101},
                       {"hops": 0}, {"hops": 4}, {"order": ["recall"]},
                       {"order": ["search", "search"]}, {"order": ["graph", "search"]},
                       {"mode": "graph", "order": ["search"]}, {"order": ["search", "unlisted"]}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                configuration(config)
        for bad in ("", " ", "x" * 321, None, 12):
            with self.subTest(query=bad), self.assertRaises(ValueError):
                self.team.start(bad)


class EvaluationTests(unittest.TestCase):
    def test_quantity_must_belong_to_the_right_sentence(self):
        sources=[{"text":"Eight projectors are ready. Four more are due on Thursday."}]
        self.assertTrue(audit("Eight projectors are ready. [1]",sources)["passed"])
        for amount in ("Twelve","Four","4"):
            verdict=audit(amount+" projectors are ready. [1]",sources)
            self.assertFalse(verdict["passed"])
            self.assertIn("Unsupported numbers"," ".join(verdict["claims"][0]["issues"]))

    def test_citation_validation_and_line_support(self):
        result = audit("Staff badges expire after 90 days. [1]\n"
                       "Staff badges expire after 30 days. [1]\n"
                       "Staff badges expire after 90 days.\n"
                       "Staff badges expire after 90 days. [0] [2]", [DOCS[3]])
        self.assertFalse(result["passed"])
        self.assertEqual(result["support"], 0.25)
        self.assertTrue(result["claims"][0]["supported"])
        self.assertIn("30", " ".join(result["claims"][1]["issues"]))
        for claim in result["claims"][2:]:
            self.assertIn("Missing or invalid citation", claim["issues"])

    def test_low_overlap_negation_and_empty_claims(self):
        result = audit("Staff badges never expire after 90 days. [1]", [DOCS[3]])
        self.assertFalse(result["passed"])
        self.assertTrue(any("negation" in issue for issue in result["claims"][0]["issues"]))
        self.assertFalse(audit("The fleet launched yesterday. [1]", [DOCS[3]])["passed"])
        self.assertFalse(audit("  ", DOCS)["passed"])
        for malformed in (None, "a" * 10001):
            with self.assertRaises(ValueError):
                audit(malformed, DOCS)

    def test_removing_a_leading_negation_cannot_pass_as_a_substring_quote(self):
        for document in ("No charges are allowed.", "Receipts are accepted. No charges are allowed."):
            with self.subTest(document=document):
                sources = [{"text": document}]
                reversed_claim = audit("Charges are allowed [1]", sources)
                self.assertFalse(reversed_claim["passed"])
                self.assertTrue(any("negation" in issue for issue in reversed_claim["claims"][0]["issues"]))
                self.assertTrue(audit("No charges are allowed. [1]", sources)["passed"])
        self.assertTrue(audit("Receipts are accepted. [1]", sources)["passed"])

    def test_literal_reference_in_document_is_distinct_from_generated_citation(self):
        sources = [{"text": "See policy [42] for replacement kits."}]
        quote = excerpts("replacement kits", sources)
        self.assertEqual(quote, "See policy (42) for replacement kits. [1]")
        result = audit(quote, sources)
        self.assertTrue(result["passed"])
        self.assertEqual(result["claims"][0]["refs"], [1])

    def test_benchmark_compares_methods_on_labeled_hits_and_misses(self):
        examples = [{"question": "Staff badges", "expected": ["D"]},
                    {"question": "quasarxy", "expected": []}]
        evaluation = benchmark(Team(DOCS), examples, limit=2)
        self.assertEqual(evaluation["questions"], 2)
        self.assertEqual({row["mode"] for row in evaluation["methods"]},
                         {"lexical", "dense", "hybrid", "graph"})
        for result in evaluation["methods"]:
            self.assertEqual(result["rows"][0]["actual"][0], "D")
            self.assertEqual(result["rows"][1]["actual"], [])
            self.assertEqual(result["recall"], 1)
            self.assertEqual(result["precision"], 0.5)
            self.assertEqual(result["mrr"], 1)
            self.assertEqual(result["abstention"], 1)
            self.assertGreaterEqual(result["mean_ms"], 0)
            self.assertEqual(result["p95"], max(row["ms"] for row in result["rows"]))

    def test_benchmark_distinguishes_missing_labels_from_wrong_answers(self):
        engine = Team(DOCS)
        result = benchmark(engine, [{"question": "Staff badges", "expected": ["A"]}], limit=1)
        for method in result["methods"]:
            self.assertEqual(method["mrr"], 0)
            self.assertEqual(method["recall"], 0)
            self.assertIsNone(method["abstention"])
        negative = benchmark(engine, [{"question": "Staff badges", "expected": []}])
        for method in negative["methods"]:
            self.assertIsNone(method["recall"])
            self.assertIsNone(method["precision"])
            self.assertIsNone(method["mrr"])
            self.assertEqual(method["abstention"], 0)

    def test_benchmark_requires_known_labels_and_bounded_samples(self):
        engine = Team(DOCS)
        example = {"question": "RT-15", "expected": ["A"]}
        for bad in (None, [], [example] * 31, [{"question": "", "expected": []}],
                    [{"question": "RT-15", "expected": ["unknown"]}], ["malformed"]):
            with self.subTest(value=str(bad)[:40]), self.assertRaises(ValueError):
                benchmark(engine, bad)
        for bad in (0, False, 9):
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                benchmark(engine, [example], limit=bad)


if __name__ == "__main__":
    unittest.main()
