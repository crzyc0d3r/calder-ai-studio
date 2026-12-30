"""Contracts for actual chain calls, streaming events and saved agent snapshots."""
from copy import deepcopy
import json
import os
import threading
import unittest
from unittest.mock import patch

from calder import storage
from calder.testing import workspace
from chain import Parallel, Route, Tool
from research import investigate
import studio


class EventTests(unittest.TestCase):
    def test_disconnected_subscriber_never_repeats_a_completed_call(self):
        invocations = []

        def observe(event):
            if event["type"] == "call_end":
                raise ConnectionError("Listener left")

        def dispatch(value, call):
            call("Submit", invocations.append, value)

        stage = Tool("Dispatch", dispatch, with_calls=True, attempts=3)
        with self.assertRaisesRegex(ConnectionError, "Listener left"):
            stage.invoke("request", on_event=observe)
        self.assertEqual(invocations, ["request"])

    def test_attempts_capture_clean_inputs_errors_and_nested_results(self):
        requests = []
        events = []

        def quote(payload):
            requests.append(payload)
            payload["stops"].append("dock")
            if len(requests) == 1:
                raise TimeoutError("Depot offline")
            return payload

        def dispatch(value, call):
            return call("Get quote", quote, value)

        def observe(event):
            events.append(deepcopy(event))
            event["inputs"]["stops"].clear()
            if "span" in event:
                event["span"]["calls"].clear()

        request = {"stops": ["store"]}
        run = Tool("Estimate", dispatch, with_calls=True, attempts=2).invoke(request, on_event=observe)
        span, = run["spans"]
        self.assertEqual(request, {"stops": ["store"]})
        self.assertEqual(run["result"], {"stops": ["store", "dock"]})
        self.assertEqual([e["type"] for e in events], [
            "start", "call_start", "call_error", "retry", "start", "call_start", "call_end", "end"])
        self.assertEqual(events[-1]["span"], span)
        self.assertEqual(span["attempts"], 2)
        self.assertEqual(span["status"], "ok")
        self.assertEqual([a["inputs"] for a in span["attempt_log"]], [request, request])
        self.assertEqual([a["status"] for a in span["attempt_log"]], ["error", "ok"])
        self.assertEqual(span["attempt_log"][0]["error_type"], "TimeoutError")
        first, second = span["calls"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["error"], "Depot offline")
        self.assertEqual(first["attempt"], 1)
        self.assertEqual(second["attempt"], 2)
        self.assertEqual(second["outputs"], run["result"])
        self.assertEqual(second["parent"], span["id"])
        self.assertEqual(json.loads(json.dumps(run, allow_nan=False)), run)

    def test_invalid_tool_output_and_route_fail_in_the_responsible_step(self):
        tool = Tool("Invoke", lambda value, call: call("Bad", lambda _: float("nan"), value),
                    attempts=3, with_calls=True)
        route = Route("Gate", lambda _: "none", first=tool, second=tool)
        for pipeline in (tool, route):
            events = []
            with self.assertRaises(ValueError):
                pipeline.invoke(None, on_event=events.append)
            self.assertEqual(events[-1]["type"], "error")
            failure = events[-1]["span"]
            self.assertEqual(failure["attempts"], 1)
            self.assertIsNone(failure["outputs"])
            self.assertEqual(failure["status"], "error")
            self.assertEqual(failure["error_type"], "ValueError")
            json.dumps(events, allow_nan=False)
            if pipeline is tool:
                self.assertEqual(failure["calls"][0]["status"], "error")
            else:
                self.assertEqual(failure["kind"], "route")
                self.assertEqual(len(events), 2)

    def test_parallel_events_are_live_and_the_saved_graph_stays_ordered(self):
        started = threading.Barrier(2, timeout=5)
        released = threading.Event()
        events = []

        def left(value):
            started.wait()
            self.assertTrue(released.wait(5))
            return value

        def right(value):
            started.wait()
            return value

        def observe(event):
            events.append(event)
            if event["name"] == "Right" and event["type"] == "end":
                released.set()

        pipeline = Parallel(left=Tool("Left", left), right=Tool("Right", right)) | Tool("Merge", dict)
        run = pipeline.invoke(1, on_event=observe)
        self.assertEqual([e["name"] for e in events if e["type"] == "end"], ["Right", "Left", "Merge"])
        first, second, join = run["spans"]
        self.assertEqual([first["name"], second["name"]], ["Left", "Right"])
        self.assertEqual(join["parents"], [first["id"], second["id"]])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.case = dict(facts="One crate is missing.", version=7, agent_parent="a"*24,
                         checks=[dict(level="warn", name="Missing stock", value="1")],
                         docs=[dict(id="A1", title="Harbor Depot stock", text="Two crates in stock."),
                               dict(id="B1", title="Shipping", text="Harbor ships next week.")])

    def test_saved_calls_join_both_branches_and_preserve_the_agent_snapshot_on_fork(self):
        events = []
        body = dict(question="Harbor Depot stock", config={"limit": 1, "note": "Harbor freight"})
        with workspace() as database, storage.connect(database) as db:
            run = studio.execute(db, "owner", "bidforge", self.case, body, "Studio", on_event=events.append)
            saved = studio.load(db, "owner", "bidforge", run["id"])["run"]
            self.assertEqual(saved, run)
            fork = studio.execute(db, "owner", "bidforge", {}, dict(body, fork=run["id"]), "Studio")
            self.assertEqual(fork["agent_parent"], self.case["agent_parent"])
            self.assertEqual(fork["answer"], run["answer"])
        complete = {e["id"]: e["span"] for e in events if e["type"] == "end"}
        calls = {}
        for span in run["spans"]:
            self.assertEqual(complete[span["id"]], span)
            for call in span["calls"]:
                self.assertEqual(call["parent"], span["id"])
                self.assertGreaterEqual(call["start_ms"], span["start_ms"])
                self.assertLessEqual(call["start_ms"]+call["ms"], span["start_ms"]+span["ms"]+0.0002)
                calls[call["name"]] = call
        self.assertEqual(calls["Load source library"]["outputs"], self.case["docs"])
        self.assertEqual(calls["Split trial note"]["inputs"], body["config"]["note"])
        self.assertEqual(calls["Find unresolved checks"]["outputs"], ["Missing stock"])
        self.assertEqual(calls["Read case facts"]["outputs"], self.case["facts"])
        selected, *discarded = calls["Apply ranking rules"]["outputs"]
        self.assertEqual(selected["decision"], "selected")
        self.assertEqual(selected["id"], run["sources"][0]["id"])
        self.assertTrue(discarded and all(d["decision"] == "over limit" for d in discarded))
        self.assertIn(calls["Extract passage"]["outputs"]["text"], run["answer"])
        self.assertEqual(run["citations"], [1])
        self.assertEqual(len(self.case["docs"]), 2)

    def test_no_excerpts_or_model_call_on_abstention(self):
        result = investigate("atlas", "Harbor stock", self.case, {"minimum": 100, "model": True})
        self.assertEqual(result["status"], "abstained")
        self.assertFalse({"context", "model", "parser"} & {s["kind"] for s in result["spans"]})
        rank = next(s for s in result["spans"] if s["kind"] == "rank")
        self.assertEqual(rank["calls"][0]["outputs"][0]["decision"], "below minimum")

    def test_streamed_parser_failure_does_not_save_a_failed_run(self):
        events = []
        with workspace() as database, storage.connect(database) as db:
            body = dict(config={"template": "{facts} {evidence} [2]", "limit": 1, "passages": 2})
            with self.assertRaisesRegex(ValueError, "source does not exist"):
                studio.execute(db, "owner", "atlas", self.case, body, "Studio", on_event=events.append)
            self.assertEqual(studio.recent(db, "owner", "atlas"), [])
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["kind"], "parser")

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_OLLAMA_MODEL="", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_model_trace_has_exact_sent_messages_and_only_reported_counts(self, chat):
        claims = [dict(text="Two crates in stock.", citations=[1])]
        content = json.dumps(dict(claims=claims))
        usage = dict(prompt_tokens=40, completion_tokens=16)
        events = []

        def stream(profile, messages, *, response_format, on_event, max_tokens):
            self.assertEqual(profile, "lmstudio")
            self.assertEqual(response_format["type"], "json_schema")
            for text in (content[:11], content[11:]):
                on_event(dict(type="delta", profile=profile, text=text))
            return dict(profile=profile, model="local-model", usage=usage,
                        cost_usd=0.0, tool_calls=[], content=content)

        chat.side_effect = stream
        run = investigate("atlas", "Harbor stock", self.case, {"model": True}, on_event=events.append)
        model = next(s for s in run["spans"] if s["kind"] == "model")
        call, = model["calls"]
        self.assertEqual(call["inputs"]["profile"], run["config"]["profile"])
        self.assertEqual(call["inputs"]["messages"], chat.call_args.args[1])
        self.assertEqual(call["inputs"]["response_format"], chat.call_args.kwargs["response_format"])
        self.assertEqual(call["inputs"]["messages"][1]["content"], "Harbor stock\n"+model["inputs"])
        self.assertEqual(call["outputs"]["usage"], usage)
        self.assertEqual(call["outputs"]["cost_usd"], 0.0)
        self.assertEqual(call["outputs"]["content"], content)
        self.assertNotIn(self.case["facts"],call["inputs"]["messages"][1]["content"])
        self.assertEqual(run["answer"], "Case record\nOne crate is missing.\n\nTwo crates in stock. [1]")
        self.assertEqual(run["claims"], claims)
        self.assertTrue(run["audit"]["passed"])
        self.assertEqual(run["citations"], [1])
        deltas = [event for event in events if event["type"]=="delta"]
        self.assertEqual("".join(event["text"] for event in deltas), content)
        self.assertEqual([event["role"] for event in deltas], ["chain", "chain"])

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.lmstudio.chat_profiles", return_value=[dict(id="lmstudio", model="local-model", reasoning_default=True, reasoning_options=[])])
    @patch("calder.providers.chat")
    def test_reasoning_writer_receives_policy_context_and_returns_cited_rules(self, chat, _):
        from revenueguard.product import DOCS
        case = dict(facts="Private ledger summary", version=0, docs=DOCS)
        for question, source, sentence in [
            ("Which credits reduce the balance?", "FIN", "Apply approved credits to the remaining balance."),
            ("How does the signed waiver affect unbilled work?", "W12",
             "The installation fee at Hotel 12 is waived only when the countersigned amendment is on file.")
        ]:
            with self.subTest(question=question):
                doc = next(d for d in DOCS if d["id"] == source)
                claim = dict(text=sentence, citations=[1])
                chat.return_value = dict(content=json.dumps(dict(claims=[claim])), tool_calls=[])
                out = investigate("revenueguard", question, case, dict(model=True,profile="lmstudio"))
                model = next(s for s in out["spans"] if s["kind"]=="model")
                request = model["calls"][0]["inputs"]
                prompt = request["messages"][1]["content"]
                self.assertIn("[1] "+doc["title"]+"\n"+doc["text"],prompt)
                self.assertNotIn(case["facts"],prompt)
                self.assertEqual(request["max_tokens"],chat.call_args.kwargs["max_tokens"])
                self.assertGreater(request["max_tokens"],640)
                self.assertEqual(out["evidence"]["cited"],[source])
                self.assertEqual(out["status"],"answered")

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.HTTPConnection")
    def test_chain_stream_preserves_only_public_model_data(self, connection):
        events = []
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.getheader.return_value = "text/event-stream; charset=utf-8"
        content = '{"claims":[{"text":"Two crates in stock.","citations":[1]}]}'
        chunks = ("<think>excluded", " field</think>"+content[:20], content[20:])
        packets = [dict(choices=[dict(delta=dict(content=c,reasoning_content="excluded"))]) for c in chunks]
        packets.append(dict(choices=[],usage=dict(prompt_tokens=40,completion_tokens=18,other="excluded")))
        response.readline.side_effect = [
            line for packet in packets for line in (b"data: "+json.dumps(packet).encode()+b"\n", b"\n")
        ] + [b"data: [DONE]\n", b"\n"]
        run = investigate("atlas", "Harbor stock", self.case, {"model":True}, on_event=events.append)
        sent = json.loads(connection.return_value.request.call_args.args[2])
        self.assertTrue(sent["stream"])
        call, = run["spans"][-2]["calls"]
        for key in ("messages","response_format","model","max_tokens"):
            self.assertEqual(call["inputs"][key], sent[key])
        self.assertEqual(call["outputs"]["content"], content)
        self.assertEqual(call["outputs"]["usage"], dict(prompt_tokens=40,completion_tokens=18))
        self.assertEqual("".join(e["text"] for e in events if e["type"]=="delta"), content)
        self.assertNotIn("excluded", json.dumps([events,run]))

    @patch.dict(os.environ, CALDER_MODEL="", CALDER_OLLAMA_MODEL="", CALDER_PROVIDERS_JSON=json.dumps([
        dict(id="second",label="Writer",provider="Test",base_url="https://example.invalid/v1",model="writer")]))
    @patch("calder.providers.chat")
    def test_profile_must_be_explicit_for_remote_inference(self, chat):
        for profile in ("", "unknown", "https://arbitrary.invalid/", 12, []):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                investigate("atlas", "Harbor", self.case, dict(model=True, profile=profile))
        investigate("atlas", "Harbor", self.case, dict(model=False, profile="second"))
        chat.assert_not_called()
        chat.return_value = dict(content=json.dumps(dict(claims=[
            dict(text="Harbor ships next week.", citations=[2])])), tool_calls=[],
            profile="second", model="writer", usage={}, cost_usd=None)
        result = investigate("atlas", "Harbor stock", self.case,
                             dict(model=True, profile="second", passages=2))
        self.assertEqual(chat.call_args.args[0], "second")
        self.assertEqual(result["citations"], [2])
        self.assertIsNone(result["spans"][-2]["calls"][0]["outputs"]["cost_usd"])

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_explicit_abstention_keeps_sources_out_of_answer(self, chat):
        chat.return_value = dict(content='{"claims":null}',tool_calls=[])
        run = investigate("atlas", "Harbor stock", self.case, {"model":True})
        self.assertEqual(run["status"], "abstained")
        self.assertEqual(run["citations"], [])
        self.assertTrue(run["evidence"]["offered"])
        self.assertEqual(run["answer"], "The available sources do not answer this question.")

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_invalid_structured_claims_never_reach_the_journal(self, chat):
        # A second passage is ranked but only the first was shown to the model.
        config = dict(model=True, passages=1, limit=2)
        with workspace() as database, storage.connect(database) as db:
            for content in ("plain text [1]", "{}", '{"claims":[]}',
                            '{"claims":[{"text":"Stock","citations":[2]}]}',
                            '{"claims":[{"text":"Stock","citations":[]}]}',
                            '{"claims":[{"text":"Stock [77]","citations":[1]}]}'):
                events = []
                chat.return_value = dict(content=content,tool_calls=[])
                with self.subTest(content=content), self.assertRaises(ValueError):
                    studio.execute(db, "owner", "atlas", self.case,
                                   dict(question="Harbor stock", config=config),
                                   "Studio", on_event=events.append)
                self.assertEqual(events[-1]["type"], "error")
                self.assertEqual(events[-1]["kind"], "parser")
            self.assertEqual(studio.recent(db, "owner", "atlas"), [])

    @patch.dict(os.environ, CALDER_MODEL="local-model", CALDER_PROVIDERS_JSON="[]")
    @patch("calder.providers.chat")
    def test_case_record_is_never_attributed_to_unrelated_numbered_passages(self, chat):
        from calder.lab import DEMO, sample
        case = sample("atlas", DEMO["question"])
        claim = dict(text="Eight projectors are ready and four more are due on Thursday.", citations=[1])
        chat.return_value = dict(content=json.dumps(dict(claims=[claim])),tool_calls=[])
        run = investigate("atlas", DEMO["question"], case, dict(model=True, passages=1))
        self.assertEqual(run["sources"][0]["id"], "SO-318")
        self.assertNotIn(case["facts"], chat.call_args.args[1][-1]["content"])
        self.assertEqual(run["status"],"abstained")
        self.assertEqual(run["citations"], [])
        self.assertFalse(run["audit"]["passed"])
        self.assertIn("Unsupported numbers", str(run["audit"]["claims"][0]["issues"]))
        self.assertNotIn("[1]", run["answer"])
        self.assertIn("Case record\n"+case["facts"],run["answer"])
        valid = dict(text="Supply order SO-318 ships from Harbor Depot.", citations=[1])
        chat.return_value["content"] = json.dumps(dict(claims=[claim,valid]))
        run = investigate("atlas", DEMO["question"], case, dict(model=True, passages=1))
        self.assertEqual(run["status"], "answered")
        self.assertEqual(run["claims"],[valid])
        self.assertNotIn(claim["text"], run["answer"])
        self.assertIn(valid["text"]+" [1]", run["answer"])


if __name__ == "__main__":
    unittest.main()
