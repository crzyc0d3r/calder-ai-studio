"""Exercise only a loopback fixture and in-memory provider responses."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from threading import Event, Thread
import unittest
from unittest.mock import patch

from calder.providers import CompletionLimit, catalog, chat, completion_limit


MESSAGES = [{"role": "user", "content": "How many are ready?"}]
PROFILE = dict(id="demo", label="Demo model", provider="Private gateway",
               model="demo-chat", base_url="https://provider.invalid/api/v1/",
               key_env="DEMO_KEY", input_per_million=2.5, output_per_million=10)


def chunk(**delta):
    return {"choices": [{"index": 0, "delta": delta}]}


def stream(*packets):
    return b"".join(b"data: " + json.dumps(p).encode() + b"\r\n\r\n" for p in packets)


class Answer(BytesIO):
    status = 200

    def __init__(self, data, event_stream=True):
        super().__init__(data)
        self.mime = "text/event-stream; charset=UTF-8" if event_stream else "application/json"

    def getheader(self, name, default):
        return self.mime if name == "Content-Type" else default


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "CALDER_MODEL": "gemma-4-example", "CALDER_OLLAMA_MODEL": "small",
            "CALDER_CEREBRAS_MODELS": "",
            "CALDER_PROVIDERS_JSON": json.dumps([PROFILE]), "DEMO_KEY": "secret-example-key"
        }))

    def test_catalog_includes_only_public_metadata(self):
        rows = catalog()
        self.assertEqual([p["id"] for p in rows], ["lmstudio", "ollama", "demo"])
        self.assertEqual([p["local"] for p in rows], [True, True, False])
        for row in rows:
            self.assertEqual(set(row)-{"primary","reasoning_default","reasoning_options","instance_id"}, {"id","label","provider","model","local","policy",
                                        "input_per_million","output_per_million"})
        for name in ("secret-example-key", "DEMO_KEY", "provider.invalid"):
            self.assertNotIn(name, json.dumps(rows))

    @patch("calder.providers.HTTPConnection")
    def test_binary_reasoning_metadata_uses_chat_effort_and_stays_editable_after_change(self,client):
        from calder import operations, providers
        owner=operations.Owner("test","test")
        model=dict(id="lmstudio",model="any-server-model",reasoning_options=["none","on"])
        with operations.bind(owner),patch("calder.lmstudio.chat_profiles",return_value=[model]):
            identity=providers._identity(providers._selected("lmstudio"))
            owner.model_preferences={identity:dict(providers.policy("lmstudio"),reasoning_effort="on")}
            client.return_value.getresponse.return_value=Answer(stream(chunk(content="OK"))+b"data: [DONE]\n\n")
            chat("lmstudio",MESSAGES)
            self.assertEqual(json.loads(client.return_value.request.call_args.args[2])["reasoning_effort"],"medium")
            model["reasoning_options"]=["none","low"]
            self.assertIn("policy_error",providers.resolve("lmstudio"))
            with self.assertRaisesRegex(ValueError,"supported reasoning"):
                chat("lmstudio",MESSAGES)
            self.assertEqual(client.return_value.request.call_count,1)

    def test_invalid_profiles_fail_closed_and_hide_values(self):
        for change in ({"id": "ollama"}, {"base_url": "https://secret-example-key@provider.invalid"},
                       {"base_url": "http://provider.invalid/v1"},
                       {"base_url": "https://provider.invalid?key=secret-example-key"},
                       {"base_url": "http://127.0.0.1.invalid/v1"},
                       {"base_url": "file:///tmp/model"}, {"output_per_million": -1},
                       {"input_per_million": float("nan")}, {"api_key": "secret-example-key"}):
            with self.subTest(field=list(change)):
                os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(PROFILE, **change)])
                with self.assertRaises(ValueError) as err:
                    catalog()
                self.assertNotIn("secret-example-key", str(err.exception))

    @patch("calder.providers.HTTPSConnection")
    def test_cerebras_profiles_wire_format_and_owner_settings(self,client):
        from calder import operations, providers, lmstudio
        from calder.testing import workspace
        db=self.enterContext(workspace())
        owner=operations.Owner("operator",db)
        other=operations.Owner("different",db)
        os.environ.update(CALDER_CEREBRAS_MODELS="alpha, beta, alpha",CEREBRAS_API_KEY="",
                          CALDER_CEREBRAS_INPUT_PER_MILLION="2",CALDER_CEREBRAS_OUTPUT_PER_MILLION="3")
        models=[p for p in catalog() if p["provider"]=="Cerebras"]
        self.assertEqual([p["model"] for p in models],["alpha","beta"])
        key=models[0]["id"]
        with self.assertRaisesRegex(ValueError,"API key"):
            chat(key,MESSAGES)
        client.assert_not_called()
        os.environ["CEREBRAS_API_KEY"]="secret-for-fixture"
        config=dict(reasoning_effort="high",parallel_tools="parallel",tool_choice="required",
                    reasoning_tokens=900,writer_mode="quote")
        body=dict(action="model_policy_save",project="atlas",profile=key,policy=config,
                  profile_revision=providers.revision())
        operations.handle(owner,body)
        with self.assertRaisesRegex(ValueError,"changed"):
            operations.handle(owner,body)
        with self.assertRaises(ValueError):
            operations.handle(other,dict(body,policy=dict(config,reasoning_tokens=True)))
        lmstudio.attach(other)
        with operations.bind(other):
            self.assertEqual(providers.policy(key)["reasoning_effort"],"default")
        same=operations.Owner("operator",db)
        lmstudio.attach(same)
        with operations.bind(same):
            self.assertEqual({k:providers.policy(key)[k] for k in config},config)
            self.assertEqual(providers.policy(models[1]["id"])["parallel_tools"],"auto")
            client.return_value.getresponse.side_effect=[
                Answer(stream(chunk(reasoning="private"),chunk(content="Confirmed"),
                            {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":3}})+b"data: [DONE]\n\n")
                for _ in range(2)]
            trace={}
            result=chat(key,MESSAGES,tools=[dict(type="function",function=dict(name="search"))],trace=trace)
            self.assertEqual(client.call_args.args[0],"api.cerebras.ai")
            method,path,body,headers=client.return_value.request.call_args.args
            self.assertEqual((method,path),("POST","/v1/chat/completions"))
            self.assertEqual(headers["Authorization"],"Bearer secret-for-fixture")
            request=json.loads(body)
            self.assertEqual(request["model"],"alpha")
            self.assertEqual(request["max_completion_tokens"],1540)
            self.assertEqual(request["reasoning_effort"],"high")
            self.assertTrue(request["parallel_tool_calls"])
            self.assertEqual(request["tool_choice"],"required")
            self.assertNotIn("stream_options",request)
            self.assertNotIn("max_tokens",request)
            self.assertAlmostEqual(result["cost_usd"],.000029)
            for secret in ("secret-for-fixture","private","CEREBRAS_API_KEY"):
                self.assertNotIn(secret,json.dumps([trace,result,catalog()]))
            chat(key,MESSAGES)
            plain=json.loads(client.return_value.request.call_args.args[2])
            self.assertFalse({"tool_choice","parallel_tool_calls"}&plain.keys())

    @patch("calder.providers.HTTPSConnection")
    def test_provider_errors_never_include_body(self,client):
        for code in (400,401,403,404,429,503):
            response=client.return_value.getresponse.return_value
            response.status=code
            response.read.return_value=b"private provider detail"
            with self.assertRaisesRegex(ValueError,"HTTP "+str(code)) as caught:
                chat("demo",MESSAGES)
            self.assertNotIn("private",str(caught.exception))
            response.read.assert_not_called()

    @patch("calder.providers.HTTPSConnection")
    def test_no_request_to_browser_supplied_url_or_missing_key(self, client):
        del os.environ["DEMO_KEY"]
        for profile in ("https://provider.invalid", "demo", {}, None):
            with self.assertRaises(ValueError):
                chat(profile, MESSAGES)
        client.assert_not_called()

    def test_loopback_stream_arrives_before_generation_completes(self):
        ready, observed = Event(), Event()
        captured = {}

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                captured["path"] = self.path
                captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b": ping\n\n" + stream(chunk(content="Eight")))
                self.wfile.flush()
                if ready.wait(timeout=3):
                    observed.set()
                self.wfile.write(stream(chunk(content=" ready."), {"choices": [],
                    "usage":{"prompt_tokens":10,"completion_tokens":3,"total_tokens":13}}))
                self.wfile.write(b"data: [DONE]\n\n")

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Server))
        t = Thread(target=server.serve_forever, args=(.02,), daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(server.shutdown)
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([
            dict(PROFILE, base_url=f"http://127.0.0.1:{server.server_port}/v1")])
        events, trace = [], {}

        def receive(event):
            events.append(event)
            if event.get("text") == "Eight":
                ready.set()

        schema = {"type":"json_schema","json_schema":{"name":"draft","strict":True,
                  "schema":{"type":"object","properties":{"answer":{"type":"string"}}}}}
        result = chat("demo", MESSAGES, response_format=schema, on_event=receive, trace=trace)
        self.assertTrue(observed.is_set())
        self.assertEqual(captured["path"], "/v1/chat/completions")
        self.assertEqual(captured["body"]["response_format"], schema)
        self.assertTrue(captured["body"]["stream_options"]["include_usage"])
        self.assertEqual(trace["inputs"]["request"], captured["body"])
        self.assertEqual(result["usage"]["total_tokens"], 13)
        self.assertAlmostEqual(result["cost_usd"], .000055)
        self.assertEqual(result, trace["outputs"])
        self.assertEqual([e["text"] for e in events], ["Eight", " ready."])
        self.assertEqual(result["content"], "Eight ready.")

    @patch("calder.providers.HTTPConnection")
    def test_parallel_native_calls_assembled_by_index_from_fragments(self, client):
        data = stream(chunk(tool_calls=[
            {"index":1,"id":"b","type":"function","function":{"name":"lookup","arguments":'{"id":'}},
            {"index":0,"id":"a","type":"function","function":{"name":"sea","arguments":"{"}}]),
            chunk(tool_calls=[{"index":0,"function":{"name":"rch","arguments":'"q":"museum"}'}},
                              {"index":1,"function":{"arguments":'42}'}}]),
            {"choices":[{"finish_reason":"tool_calls","delta":{}}]},
            {"choices":[],"usage":{"prompt_tokens":44,"completion_tokens":16}})
        client.return_value.getresponse.return_value = Answer(data+b"data: [DONE]\n\n")
        tools = [{"type":"function","function":{"name":name}} for name in ("search","lookup")]
        events, trace = [], {}
        result = chat("lmstudio", MESSAGES, tools=tools, trace=trace, on_event=events.append)
        request = trace["inputs"]["request"]
        self.assertEqual(request["tools"], tools)
        self.assertNotIn("reasoning_effort", request)
        self.assertNotIn("parallel_tool_calls", request)
        self.assertEqual(json.loads(client.return_value.request.call_args.args[2]), request)
        self.assertEqual(trace["outputs"]["finish_reason"], "tool_calls")
        self.assertEqual(result["content"], "")
        self.assertEqual(result["cost_usd"], 0)
        self.assertEqual([c["id"] for c in result["tool_calls"]], ["a", "b"])
        self.assertEqual([c["function"]["name"] for c in result["tool_calls"]], ["search", "lookup"])
        self.assertEqual([json.loads(c["function"]["arguments"]) for c in result["tool_calls"]],
                         [{"q":"museum"}, {"id":42}])
        self.assertEqual([e["index"] for e in events if e["type"]=="tool_delta"], [1,0,0,1])

    @patch("calder.providers.HTTPSConnection")
    def test_plain_response_whitelists_data_and_keeps_key_out_of_trace(self, client):
        payload = dict(choices=[dict(message=dict(content="Fine", reasoning_content="private"),
                                    finish_reason="stop")],
                       usage={"prompt_tokens":10, "completion_tokens":True, "debug":"private"},
                       headers={"Authorization":"secret-example-key"})
        client.return_value.getresponse.return_value = Answer(json.dumps(payload).encode(), False)
        trace, events = {}, []
        result = chat("demo", MESSAGES, trace=trace, on_event=events.append)
        method, path, body, headers = client.return_value.request.call_args.args
        self.assertEqual((method,path), ("POST","/api/v1/chat/completions"))
        self.assertNotIn("reasoning_effort", json.loads(body))
        self.assertEqual(headers["Authorization"], "Bearer secret-example-key")
        self.assertEqual(result["usage"], {"prompt_tokens":10})
        self.assertIsNone(result["cost_usd"])
        for field in ("secret-example-key","private","Authorization","provider.invalid"):
            self.assertNotIn(field, json.dumps([trace,events,result]))

    @patch("calder.providers.HTTPConnection")
    def test_split_reasoning_tags_are_never_emitted(self, client):
        data = stream(chunk(reasoning_content="private"), chunk(content="<thi"),
                      chunk(content="nk>private</th"), chunk(content="ink>Eight "),
                      chunk(content="<|channel>thought\nprivate<channel|>ready."),
                      {"choices":[{"delta":{},"finish_reason":"stop"}]})
        client.return_value.getresponse.return_value = Answer(data)
        trace, events = {}, []
        result = chat("ollama", MESSAGES, trace=trace, on_event=events.append)
        self.assertEqual(result["content"], "Eight ready.")
        self.assertEqual("".join(e["text"] for e in events), "Eight ready.")
        self.assertNotIn("private", json.dumps([trace,events]))
        self.assertNotIn("reasoning_effort", trace["inputs"]["request"])
        self.assertIsNone(result["cost_usd"])

    @patch("calder.providers.HTTPSConnection")
    def test_malformed_truncated_or_sensitive_packets_do_not_complete(self, client):
        for data in (b'data: {"error":"secret-example-key"}\n\n', stream(chunk(content="partial")),
                     stream(chunk(content="secret-ex"),chunk(content="ample-key")) + b"data: [DONE]\n\n",
                     stream(chunk(content="<analysis>private")) + b"data: [DONE]\n\n",
                     b"data: not-json\n\n"):
            client.return_value.getresponse.return_value = Answer(data)
            trace, events = {}, []
            with self.assertRaises(ValueError) as err:
                chat("demo", MESSAGES, trace=trace, on_event=events.append)
            self.assertNotIn("outputs", trace)
            self.assertNotIn("secret-example-key", json.dumps([trace,events,str(err.exception)]))
            self.assertNotIn("private", json.dumps(events))
            self.assertTrue(client.return_value.close.called)

    @patch("calder.lmstudio.chat_profiles", return_value=[dict(id="lmstudio", model="local-model", reasoning_default=True, reasoning_options=[])])
    @patch("calder.providers.HTTPConnection")
    def test_reasoning_headroom_preserves_explicit_and_workflow_limits(self, client, _):
        from calder import supervisor
        os.environ["CALDER_MODEL"] = "qwen/qwen4-35b-a3b"
        data = stream(chunk(reasoning_content="private"),chunk(content="Ready."),
                      {"choices":[{"delta":{},"finish_reason":"stop"}]})
        client.return_value.getresponse.side_effect = [Answer(data), Answer(data)]
        self.assertEqual(completion_limit("ollama",192),192)
        self.assertEqual(completion_limit("lmstudio",192),2240)
        trace = {}
        self.assertEqual(chat("lmstudio",MESSAGES,trace=trace)["content"],"Ready.")
        self.assertEqual(trace["inputs"]["request"]["max_tokens"],2688)
        self.assertNotIn("private",json.dumps(trace))
        self.assertNotIn("reasoning_effort",trace["inputs"]["request"])
        chat("lmstudio",MESSAGES,max_tokens=42,trace=trace)
        self.assertEqual(trace["inputs"]["request"]["max_tokens"],42)
        limits = dict(calls=2,seconds=60,tokens=1500,dollars=1)
        token = supervisor.current_budget.set(supervisor.Budget(limits))
        try:
            with self.assertRaisesRegex(supervisor.Stop, "token budget"):
                chat("lmstudio",MESSAGES)
        finally:
            supervisor.current_budget.reset(token)
        self.assertEqual(client.return_value.request.call_count,2)

    @patch("calder.providers.HTTPConnection")
    def test_length_stop_rejects_reasoning_only_and_partial_structured_results(self, client):
        tool = dict(index=0,id="c",type="function",function=dict(name="search",arguments="{}"))
        for delta in [dict(reasoning_content="private"),dict(content="<think>private"),
                      dict(content='{"claims":'),dict(tool_calls=[tool])]:
            with self.subTest(delta=delta):
                data = stream(chunk(**delta),{"choices":[{"delta":{},"finish_reason":"length"}]},
                              {"choices":[],"usage":{"completion_tokens":192}})
                client.return_value.getresponse.return_value = Answer(data)
                trace,events = {},[]
                with self.assertRaisesRegex(CompletionLimit,"token limit"):
                    chat("lmstudio",MESSAGES,trace=trace,on_event=events.append)
                self.assertEqual(trace["outputs"]["finish_reason"],"length")
                self.assertEqual(trace["outputs"]["usage"]["completion_tokens"],192)
                self.assertNotIn("content",trace["outputs"])
                self.assertNotIn("tool_calls",trace["outputs"])
                self.assertNotIn("private",json.dumps([events,trace]))


if __name__ == "__main__":
    unittest.main()
