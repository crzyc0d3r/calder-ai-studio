"""Contract tests for the custom execution engine. All tools run in memory."""
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from chain import Parallel, Parser, Route, Template, Tool
from calder.experiments import run_experiment
from calder.suites import checked_cases
from research import DEFAULTS, investigate


def identity(value):
    return value


class ChainEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.docs = [
            dict(id="FREIGHT", title="Harbor freight", text="Harbor freight leaves on Monday."),
            dict(id="STOCK", title="Depot inventory", text="The depot inventory includes nine crates."),
            dict(id="ACCESS", title="Depot", text="The depot is in Aster Square."),
        ]
        self.snapshot = dict(version=1, facts="", docs=self.docs, checks=[])
        self.question = "When does harbor freight leave, and what does the depot inventory include?"

    def test_builder_default_and_explicit_restriction_survive_evaluation(self):
        case = dict(question=self.question, expected=["FREIGHT", "STOCK"])
        cases = checked_cases([case], self.docs)
        request = dict(modes=["lexical"], chain=True, chain_config=DEFAULTS)
        full = run_experiment(self.snapshot, cases, request)["methods"][-1]
        self.assertEqual(full["config"]["passages"], 3)
        row, = full["rows"]
        self.assertEqual(row["stage"], "Passed")
        self.assertTrue(set(case["expected"]) <= set(row["citations"]))
        request["chain_config"] = dict(DEFAULTS, passages=1)
        limited = run_experiment(self.snapshot, cases, request)["methods"][-1]
        self.assertEqual(limited["config"]["passages"], 1)
        row, = limited["rows"]
        self.assertEqual(row["actual"][:2], ["FREIGHT", "STOCK"])
        self.assertEqual(row["status"], "abstained")
        self.assertEqual(row["citations"], [])

    @patch.dict(os.environ, CALDER_MODEL="test", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_writer_can_use_two_passages_and_cannot_ignore_a_clause(self, chat):
        claims = [dict(text=d["text"], citations=[i]) for i, d in enumerate(self.docs[:2], 1)]
        for length, expected in ((2, "answered"), (1, "abstained")):
            chat.return_value = dict(content=json.dumps(dict(claims=claims[:length])))
            run = investigate("atlas", self.question, self.snapshot, dict(DEFAULTS, model=True))
            prompt = chat.call_args.args[1][-1]["content"]
            for i, doc in enumerate(self.docs[:2], 1):
                self.assertIn(f"[{i}] {doc['title']}\n{doc['text']}", prompt)
            self.assertEqual(run["status"], expected)
            self.assertEqual(run["evidence"]["cited"], ["FREIGHT", "STOCK"] if length == 2 else [])

    def test_skip_oversized_passage_and_preserve_citation_number(self):
        first = dict(id="BIG", title="Harbor freight", text="Harbor freight " * 24 + "leaves soon.")
        case = dict(self.snapshot, docs=[first, self.docs[0]])
        run = investigate("atlas", "Harbor freight", case, dict(passages=1, evidence=dict(budget=256)))
        self.assertEqual(run["evidence"]["retrieved"], ["BIG", "FREIGHT"])
        self.assertEqual(run["evidence"]["offered"], ["FREIGHT"])
        self.assertEqual(run["sources"][0]["id"], "FREIGHT")
        self.assertEqual(run["citations"], [1])

    def test_lexical_expansion_keeps_inflections_and_preserves_exact_mode(self):
        case = dict(self.snapshot, docs=[dict(id="D", title="Register", text="Installations are signed.")])
        self.assertEqual(investigate("atlas", "installation", case)["evidence"]["cited"], ["D"])
        literal = investigate("atlas", "installation", case, dict(expand=False))
        self.assertFalse(literal["evidence"]["retrieved"])

    @patch.dict(os.environ, CALDER_MODEL="test", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_supported_but_unresponsive_claim_does_not_inherit_an_answer_from_the_record(self, chat):
        first = "WO-445 covers a service upgrade."
        source = dict(id="WO-445", title="WO-445", text=first + " Payment is due on Monday.")
        case = dict(self.snapshot, docs=[source], facts="Payment is due on Monday.")
        query = "When is payment due for WO-445?"
        draft = investigate("atlas", query, case)
        self.assertIn("Payment is due on Monday. [1]", draft["answer"])
        chat.return_value = dict(content=json.dumps(dict(claims=[dict(text=first, citations=[1])])))
        run = investigate("atlas", query, case, dict(model=True, evidence=dict(advanced=True)))
        self.assertFalse(run["audit"]["passed"])
        self.assertEqual(run["status"], "abstained")
        self.assertEqual(run["evidence"]["cited"], [])


class ChainTests(unittest.TestCase):
    def assert_trace(self, run):
        self.assertEqual(json.loads(json.dumps(run, allow_nan=False)), run)
        self.assertGreaterEqual(run["duration"], 0)
        ends = {}
        for span in run["spans"]:
            self.assertIsInstance(span["id"], str)
            self.assertNotIn(span["id"], ends)
            self.assertGreaterEqual(span["start_ms"], 0)
            self.assertGreaterEqual(span["ms"], 0)
            # Offsets and durations round independently to 0.0001 ms.
            for parent in span["parents"]:
                self.assertLessEqual(ends[parent], span["start_ms"] + 0.0002)
            ends[span["id"]] = span["start_ms"] + span["ms"]
            self.assertLessEqual(ends[span["id"]], run["duration"] + 0.0002)
            self.assertIn(span["attempts"], (1, 2, 3))

    def test_sequence_flattens_and_connects_json_stages(self):
        first = Tool("Read", lambda v: {"site": v["hotel"], "part": "VP-18"}, "record")
        prompt = Template("Write", "{site} needs {part}.", ["site", "part"])
        parse = Parser("Check", lambda text: {"message": text})
        for pipeline in ((first | prompt) | parse, first | (prompt | parse)):
            run = pipeline.invoke({"hotel": "H07"})
            self.assert_trace(run)
            self.assertEqual(run["result"], {"message": "H07 needs VP-18."})
            spans = run["spans"]
            self.assertEqual([s["kind"] for s in spans], ["record", "prompt", "parser"])
            self.assertEqual([s["id"] for s in spans], ["1", "2", "3"])
            self.assertEqual([s["parents"] for s in spans], [[], ["1"], ["2"]])
            self.assertEqual(spans[0]["outputs"], spans[1]["inputs"])
            self.assertEqual(spans[1]["outputs"], spans[2]["inputs"])

    def test_parallel_overlap_order_and_branch_isolation(self):
        # Both tools must arrive. Force the second branch to finish its work first.
        both = threading.Barrier(2, timeout=5)
        done = threading.Event()
        order = []

        def slow(value):
            value["records"].append("slow")
            both.wait()
            self.assertTrue(done.wait(5))
            order.append("slow")
            return value

        def fast(value):
            value["records"].append("fast")
            both.wait()
            order.append("fast")
            done.set()
            return value

        payload = {"records": ["base"]}
        pipeline = Parallel(first=Tool("Slow", slow), second=Tool("Fast", fast)) | Tool("Join", identity)
        run = pipeline.invoke(payload)
        self.assert_trace(run)
        self.assertEqual(order, ["fast", "slow"])
        self.assertEqual(list(run["result"]), ["first", "second"])
        self.assertEqual(payload["records"], ["base"])
        for name, label in (("first", "slow"), ("second", "fast")):
            self.assertEqual(run["result"][name]["records"], ["base", label])
        first, second, join = run["spans"]
        self.assertEqual([first["name"], second["name"]], ["Slow", "Fast"])
        self.assertEqual(join["parents"], [first["id"], second["id"]])
        self.assertEqual(first["inputs"], payload)
        self.assertEqual(second["inputs"], payload)

    def test_nested_parallel_offsets_share_the_invocation_clock(self):
        # The outer sibling and both inner tools must all be active together.
        barrier = threading.Barrier(3, timeout=5)

        def meet(value):
            barrier.wait()
            return value

        pair = Parallel(left=Tool("Left", meet), right=Tool("Right", meet))
        pipeline = (Tool("Prepare", identity)
                    | Parallel(inner=Tool("Fork", identity) | pair, sibling=Tool("Sibling", meet))
                    | Tool("Join", identity))
        run = pipeline.invoke(7)
        self.assert_trace(run)
        _, fork, left, right, sibling, join = run["spans"]
        concurrent = (left, right, sibling)
        self.assertGreaterEqual(left["start_ms"], fork["start_ms"])
        self.assertLess(max(s["start_ms"] for s in concurrent),
                        min(s["start_ms"] + s["ms"] for s in concurrent))
        self.assertEqual(join["parents"], [s["id"] for s in concurrent])

    def test_parallel_names_cannot_alias_nested_span_ids(self):
        leaf = Tool("Leaf", identity)
        nested = Parallel(a=leaf, b=leaf)
        for key in ("", "   ", ".", "branch.a", "branch.", ".branch"):
            with self.subTest(name=key), self.assertRaises(ValueError):
                Parallel(branch=nested, **{key: leaf})

    def test_concurrent_invocations_never_share_trace_or_results(self):
        start = threading.Barrier(4, timeout=5)

        def stamp(record):
            start.wait()
            record["log"].append(record["id"])
            return record

        pipeline = Tool("Stamp", stamp) | Tool("Read", identity)
        values = [{"id": i, "log": []} for i in range(4)]
        with ThreadPoolExecutor(max_workers=4) as workers:
            runs = list(workers.map(pipeline.invoke, values))
        for i, run in enumerate(runs):
            self.assert_trace(run)
            self.assertEqual(run["result"]["log"], [i])
            self.assertEqual(len(run["spans"]), 2)
            values[i]["log"].append("changed input")
            run["result"]["log"].append("changed output")
            self.assertEqual(run["spans"][0]["inputs"]["log"], [])
            self.assertEqual(run["spans"][-1]["outputs"]["log"], [i])
        runs[0]["spans"].clear()
        self.assertEqual(len(runs[1]["spans"]), 2)

    def test_route_uses_original_input_and_executes_only_selected_path(self):
        calls = []

        def choose(value):
            selected = value["target"]
            value.clear()
            return selected

        def path(name):
            def record(value):
                calls.append(name)
                return value["amount"]
            return Tool(name, record)

        router = Route("Pick", choose, hold=path("hold"), post=path("post"))
        for name in ("hold", "post"):
            run = router.invoke({"target": name, "amount": 7000})
            self.assert_trace(run)
            switch, action = run["spans"]
            self.assertEqual(switch["kind"], "route")
            self.assertEqual(switch["outputs"], {"selected": name, "choices": ["hold", "post"]})
            self.assertEqual(action["parents"], [switch["id"]])
            self.assertEqual(action["inputs"], {"target": name, "amount": 7000})
            self.assertEqual(run["result"], 7000)
        for invalid in ("missing", [], None, 0):
            with self.assertRaises(ValueError):
                router.invoke({"target": invalid, "amount": 42})
        self.assertEqual(calls, ["hold", "post"])

    def test_nested_parallel_routes_join_only_terminal_parents(self):
        branches = Parallel(left=Tool("Add one", lambda x: x+1),
                            right=Tool("Double", lambda x: x*2) | Tool("Add two", lambda x: x+2))
        nested = Route("Gate", lambda n: "run" if n else "stop", run=branches, stop=Tool("Skip", identity))
        pipeline = (Tool("Input", identity) | Parallel(values=nested, source=Tool("Copy", identity))
                    | Tool("Finish", identity))
        run = pipeline.invoke(3)
        self.assert_trace(run)
        self.assertEqual(run["result"], {"values": {"left": 4, "right": 8}, "source": 3})
        start, gate, left, double, right, copy, finish = run["spans"]
        self.assertEqual(gate["parents"], [start["id"]])
        self.assertEqual(copy["parents"], [start["id"]])
        self.assertEqual(left["parents"], [gate["id"]])
        self.assertEqual(double["parents"], [gate["id"]])
        self.assertEqual(right["parents"], [double["id"]])
        self.assertEqual(finish["parents"], [left["id"], right["id"], copy["id"]])
        skipped = pipeline.invoke(0)
        self.assert_trace(skipped)
        self.assertEqual([span["name"] for span in skipped["spans"]], ["Input", "Gate", "Skip", "Copy", "Finish"])

    def test_template_repeats_named_fields_and_keeps_data_literal(self):
        prompt = Template("Brief", "{{case}} {site} + {site} = {note}", ("site", "note"))
        run = prompt.invoke({"site": "Oakland", "note": "{never_reformatted}"})
        self.assertEqual(run["result"], "{case} Oakland + Oakland = {never_reformatted}")
        with self.assertRaises(KeyError):
            prompt.invoke({"site": "Oakland"})
        for bad in ("{site[0]}", "{site.value}", "{site!r}", "{site:>9}", "{0}", "{}",
                    "{site:{width}}", "{wrong}", "{site", "x"*1601):
            with self.subTest(pattern=bad[:20]), self.assertRaises(ValueError):
                Template("Invalid", bad, ["site"])
        with self.assertRaises(ValueError):
            Template("Omission", "{site}", ["site", "evidence"])

    def test_whitelist_cannot_authorize_field_traversal(self):
        for key in ("site[0]", "site.value", "", "0", "two words", 7):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Template("Invalid field", "{" + str(key) + "}", [key])

    def test_route_named_route_has_distinct_selector_and_tool_ids(self):
        pipeline = Route("Decide", lambda _: "route", route=Tool("Pick", identity),
                         skip=Tool("Skip", identity)) | Tool("Check", identity)
        run = pipeline.invoke({"sites": 12})
        self.assert_trace(run)
        select, pick, check = run["spans"]
        self.assertEqual(pick["parents"], [select["id"]])
        self.assertEqual(check["parents"], [pick["id"]])

    def test_unserializable_request_rejected_before_any_tool_runs(self):
        calls = []
        tool = Tool("Count", lambda payload: calls.append(payload))
        for value in (float("inf"), float("nan"), {"x": {1}}, b"bytes"):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                tool.invoke(value)
        self.assertEqual(calls, [])

    def test_transient_retry_starts_with_clean_input_and_records_attempts(self):
        received = []

        def unstable(data):
            received.append(list(data["items"]))
            data["items"].append("added")
            if len(received) == 1:
                raise TimeoutError("first")
            if len(received) == 2:
                raise ConnectionError("second")
            return data

        run = Tool("Quote", unstable, attempts=3).invoke({"items": []})
        self.assert_trace(run)
        self.assertEqual(received, [[], [], []])
        self.assertEqual(run["result"], {"items": ["added"]})
        self.assertEqual(len(run["spans"]), 1)
        self.assertEqual(run["spans"][0]["attempts"], 3)

    def test_retry_limit_permanent_failure_and_parallel_error(self):
        for error, expected in ((ConnectionError, 2), (TimeoutError, 2), (ValueError, 1)):
            calls = []

            def fail(value):
                calls.append(value)
                raise error("carrier failed")

            pipeline = (Parallel(ok=Tool("Copy", identity), broken=Tool("Fail", fail, attempts=2))
                        | Tool("Unreachable", lambda _: self.fail("Executed after failure")))
            with self.subTest(error=error), self.assertRaisesRegex(error, "carrier failed"):
                pipeline.invoke(42)
            self.assertEqual(calls, [42]*expected)

    def test_invalid_stage_configuration_and_non_json_results(self):
        stage = Tool("Echo", identity)
        with self.assertRaises(TypeError):
            stage | identity
        for attempts in (0, 4, 1.0, True, "1"):
            with self.subTest(attempts=attempts), self.assertRaises(ValueError):
                Tool("Bad", identity, attempts=attempts)
        for init in (lambda: Tool("", identity), lambda: Tool("Bad", None), lambda: Parallel(a=stage),
                     lambda: Parallel(a=identity,b=stage), lambda: Route("Bad", identity, a=stage),
                     lambda: Route("Bad", None, a=stage,b=stage),
                     lambda: Parallel(**{f"n{i}":stage for i in range(9)})):
            with self.assertRaises(ValueError):
                init()
        for value in (float("inf"), float("nan"), {"x": {1}}, b"bytes"):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                Tool("Invalid", lambda _: value).invoke(None)


if __name__ == "__main__":
    unittest.main()
