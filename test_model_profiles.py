"""Manual model profiles through the public configuration and inference paths."""
import json
import os
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from calder import lmstudio, model_profiles, operations, providers, supervisor
from calder.testing import workspace
from test_providers import Answer, MESSAGES


MANUAL = dict(label="Draft", provider="Custom", model="arbitrary-model",
              base_url="http://127.0.0.1:1234/v1")
SAMPLE = dict(temperature=0.65, top_p=0.92, top_k=40, min_p=0.03, seed=0,
              presence_penalty=-0.2, frequency_penalty=0.1, repetition_penalty=1.1,
              stream=False, max_tokens=800, reasoning_effort="high", reasoning_tokens=176)


class ManualProfiles(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(workspace())
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="", CALDER_EMBED_MODEL="",
            CALDER_OLLAMA_MODEL="", CALDER_LM_STUDIO_DISCOVER="1", CALDER_PROVIDERS_JSON="[]",
            CALDER_CEREBRAS_MODELS="", CEREBRAS_API_KEY="", CALDER_MODEL_KEYS_JSON="{}"))
        self.discovery = self.enterContext(patch("calder.lmstudio._discover", side_effect=AssertionError("probe")))
        self.enterContext(patch.object(lmstudio, "_cache", {}))
        self.enterContext(patch.object(model_profiles, "_sessions", {}))
        self.owner = self.load("alice")
        self.enterContext(operations.bind(self.owner))

    def load(self, name):
        owner = operations.Owner(name, self.db)
        lmstudio.attach(owner)
        return owner

    def change(self, action="model_profile_save", **kwargs):
        kwargs.setdefault("settings_revision",providers.settings_revision(self.owner))
        return operations.handle(self.owner, dict(action=action,project="atlas",**kwargs))

    def manual(self):
        self.change("model_discovery_save",discover=False)

    def test_models_can_be_defined_edited_and_removed_while_server_is_down(self):
        rev=providers.settings_revision(self.owner)
        first=self.change(definition=MANUAL,policy=SAMPLE)["profile"]
        self.change("model_policy_save",profile=first,policy=SAMPLE)
        with self.assertRaisesRegex(ValueError,"changed"):
            self.change(definition=MANUAL,policy={},settings_revision=rev)
        self.manual()
        second=self.change(definition=dict(MANUAL,label="Fast"),policy={"temperature":0})["profile"]
        self.assertNotEqual(first,second)
        self.assertEqual(len(providers.catalog()),2)
        self.assertEqual(providers.default_local(),"")
        self.assertEqual(providers.policy(first)["temperature"],0.65)
        self.assertEqual(providers.policy(second)["temperature"],0)
        self.assertNotEqual(providers.writer_signature(first),providers.writer_signature(second))
        self.change("model_policy_save",profile=second,policy=SAMPLE)
        self.assertEqual(providers.writer_signature(first),providers.writer_signature(second))
        self.change("model_policy_save",profile=second,policy={"temperature":0})
        self.assertNotIn("base_url",json.dumps(providers.catalog()))
        self.change(profile=first,definition=dict(MANUAL,model="replacement"),policy={"temperature":1.4})
        with operations.bind(self.load("alice")):
            self.assertFalse(lmstudio.discovery())
            self.assertEqual(providers.resolve(first)["model"],"replacement")
            self.assertEqual(providers.policy(first)["temperature"],1.4)
            self.assertEqual(providers.policy(second)["temperature"],0)
        bob=self.load("bob")
        self.assertTrue(lmstudio.discovery(bob))
        self.assertEqual(bob.manual_profiles,{})
        with self.assertRaises(ValueError):
            operations.handle(bob,dict(project="atlas",action="model_profile_remove",profile=second,
                                       settings_revision=providers.settings_revision(bob)))
        self.change("model_profile_remove",profile=second)
        self.assertIsNone(providers.resolve(second))
        self.assertEqual(providers.default_local(),first)
        self.assertEqual(len(self.load("alice").model_preferences),1)
        self.discovery.assert_not_called()

    @patch("calder.providers.HTTPConnection")
    def test_large_token_stream_allows_packet_overhead_but_bounds_individual_events(self,client):
        self.manual()
        key=self.change(definition=MANUAL,policy={"max_tokens":20000})["profile"]
        item=dict(model="m"*100,choices=[dict(delta=dict(content="x"))])
        data=(b"data: "+json.dumps(item).encode()+b"\n\n")*16000+b"data: [DONE]\n\n"
        self.assertGreater(len(data),providers._LIMIT)
        client.return_value.getresponse.side_effect=[Answer(data),Answer(b"data: "+b"x"*providers._LIMIT)]
        self.assertEqual(len(providers.chat(key,MESSAGES)["content"]),16000)
        with self.assertRaisesRegex(ValueError,"Model request failed"):
            providers.chat(key,MESSAGES)

    @patch("calder.providers.HTTPConnection")
    def test_wire_options_reach_call_and_budget(self,client):
        self.manual()
        key=self.change(definition=MANUAL,policy=SAMPLE)["profile"]
        reply=dict(choices=[dict(message=dict(content="OK"),finish_reason="stop")])
        client.return_value.getresponse.side_effect=[Answer(json.dumps(reply).encode(), False) for _ in range(2)]
        trace={}
        self.assertEqual(providers.completion_limit(key,230),976)
        self.assertEqual(providers.chat(key,MESSAGES,trace=trace,temperature=0.1)["content"],"OK")
        _,path,body,headers=client.return_value.request.call_args.args
        self.assertEqual(path,"/v1/chat/completions")
        self.assertEqual(headers["Accept"],"application/json")
        expected=dict(SAMPLE,model=MANUAL["model"],messages=MESSAGES,max_tokens=976)
        expected.pop("reasoning_tokens")
        self.assertEqual(json.loads(body),expected)
        self.assertEqual(trace["inputs"]["request"],expected)
        scope=supervisor.current_budget.set(supervisor.Budget(dict(calls=2,seconds=20,tokens=900,dollars=2)))
        try:
            with self.assertRaisesRegex(supervisor.Stop,"token budget"):
                providers.chat(key,MESSAGES)
        finally:
            supervisor.current_budget.reset(scope)
        self.assertEqual(client.return_value.request.call_count,1)
        self.change(profile=key,definition=dict(MANUAL,max_tokens_field="max_completion_tokens",stream_usage=False),
                    policy=dict(stream=True,omit_temperature=True,reasoning_effort="none",top_k=0))
        providers.chat(key,MESSAGES,temperature=0.55)
        request=json.loads(client.return_value.request.call_args.args[2])
        self.assertEqual(request,dict(model=MANUAL["model"],messages=MESSAGES,stream=True,
                                      max_completion_tokens=640,reasoning_effort="none",top_k=0))

    def test_invalid_config_is_atomic_and_admin_only(self):
        self.manual()
        for cfg in [dict(top_k=True),dict(top_k=1.2),dict(top_p=0),dict(min_p=1.01),
                    dict(seed=-1),dict(temperature=3),dict(stream=1),dict(max_tokens=-10),
                    dict(temperature=.1,omit_temperature=True),dict(top_p=float("nan")),
                    dict(reasoning_tokens=True),dict(frequency_penalty=3),dict(external="field")]:
            with self.subTest(config=cfg),self.assertRaises(ValueError):
                self.change(definition=MANUAL,policy=cfg)
            lmstudio.attach(self.owner)
            self.assertEqual(providers.catalog(),[])
        for fields in [dict(key_env="PRIVATE_KEY"),dict(credential="PRIVATE_KEY"),dict(api_key="secret"),
                       dict(local=True),dict(stream_usage="yes"),dict(input_per_million=-1),dict(label=" ")]:
            with self.assertRaises(ValueError):
                self.change(definition=dict(MANUAL,**fields),policy={})
        for denied in [operations.Owner("eve",self.db,role="viewer"),operations.Owner("eve",self.db,denied=["model"])]:
            with self.assertRaises(ValueError):
                operations.handle(denied,dict(project="atlas",action="model_profile_save",definition=MANUAL,policy={}))

    @patch("calder.providers.HTTPSConnection")
    def test_credentials_are_bound_to_a_single_server_and_never_in_reports(self,client):
        self.manual()
        base="https://inference.example.com/v1"
        secret="opaque-test-key"
        os.environ["CALDER_MODEL_KEYS_JSON"]=json.dumps({"work":dict(base_url=base,api_key=secret)})
        self.assertNotIn(secret,json.dumps(model_profiles.credentials()))
        definition=dict(MANUAL,base_url=base,credential="work")
        key=self.change(definition=definition,policy={})["profile"]
        for url in ["https://inference.example.com/other","https://example.com/v1","https://example.com/v1?key=x",
                    "https://inference.example.com/v1/../other"]:
            with self.assertRaises(ValueError):
                self.change(profile=key,definition=dict(definition,base_url=url),policy={})
        client.return_value.getresponse.return_value=Answer(b'{"choices":[{"message":{"content":"OK"}}]}',False)
        trace={}
        providers.chat(key,MESSAGES,trace=trace)
        self.assertEqual(client.return_value.request.call_args.args[-1]["Authorization"],"Bearer "+secret)
        self.assertNotIn(secret,json.dumps([trace,providers.catalog(),self.owner.manual_profiles]))
        os.environ["CALDER_MODEL_KEYS_JSON"]=json.dumps({"work":dict(base_url="https://new.example.com/v1",api_key=secret)})
        with self.assertRaisesRegex(ValueError,"credential"):
            providers.chat(key,MESSAGES)
        self.assertEqual(client.return_value.request.call_count,1)

    def test_custom_gateway_receives_exact_path_and_header_only_on_explicit_test(self):
        self.manual()
        seen = []

        class Gateway(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers, data))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"OK"}}]}')

            def log_message(self, *_):
                pass

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Gateway))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        path = "/team/alpha/complete/?api-version=2024-10-21"
        row = dict(MANUAL, base_url=f"http://127.0.0.1:{server.server_port}"+path, url_mode="exact",
                   credential="@session", auth_header="X-Workspace-Key", auth_scheme="raw")
        secret = "fake-gateway-secret"
        uid = self.change(definition=row, policy=SAMPLE, api_key=secret)["profile"]
        self.assertEqual(seen, [])
        owner = self.load("alice")
        self.assertNotIn(secret, json.dumps([owner.manual_profiles, owner.model_preferences, providers.catalog()]))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.change("model_profile_test", profile=uid, profile_revision="old")
        result = self.change("model_profile_test", profile=uid, profile_revision=providers.revision())
        self.assertEqual(result["model"], row["model"])
        self.assertTrue(result["ok"])
        self.assertEqual(len(seen), 1)
        target, headers, data = seen[0]
        self.assertEqual(target, path)
        self.assertEqual(headers["X-Workspace-Key"], secret)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn(secret, json.dumps([data, result]))
        self.assertEqual(data["messages"], [dict(role="user", content="Reply only with OK.")])
        self.assertEqual(data["top_k"], SAMPLE["top_k"])
        self.assertLessEqual(data["max_tokens"], 512)

    @patch("calder.providers.HTTPSConnection")
    def test_each_call_resolves_a_single_profile_for_format_budget_and_dispatch(self, client):
        self.manual()
        rows = [
            dict(MANUAL, model="planner", base_url="https://plan.example.org/v1/chat/completions",
                 credential="@session", output_mode="prompt"),
            dict(MANUAL, model="writer", base_url="https://write.example.org/tenant/infer", url_mode="exact",
                 credential="@session", auth_header="x-api-key", auth_scheme="raw"),
        ]
        ids = [self.change(definition=row, policy={"temperature":i / 2}, api_key=f"fake-secret-{i}")["profile"]
               for i, row in enumerate(rows)]
        client.return_value.getresponse.side_effect = [
            Answer(b'{"choices":[{"message":{"content":"{}"}}]}',False) for _ in rows]
        with patch.object(providers, "_selected", wraps=providers._selected) as resolve:
            for uid in ids:
                providers.chat(uid, MESSAGES, response_format={"type":"json_object"})
        self.assertEqual([call.args[0] for call in resolve.call_args_list], ids)
        self.assertEqual([call.args[0] for call in client.call_args_list], ["plan.example.org","write.example.org"])
        first, second = [call.args for call in client.return_value.request.call_args_list]
        self.assertEqual(first[1], "/v1/chat/completions")
        self.assertEqual(first[3]["Authorization"], "Bearer fake-secret-0")
        self.assertNotIn("response_format", json.loads(first[2]))
        self.assertEqual(second[1], "/tenant/infer")
        self.assertEqual(second[3]["x-api-key"], "fake-secret-1")
        self.assertNotIn("Authorization", second[3])
        self.assertEqual(json.loads(second[2])["response_format"], {"type":"json_object"})
        self.assertEqual(json.loads(second[2])["temperature"], 0.5)

    @patch("calder.providers.HTTPSConnection")
    def test_temporary_credentials_do_not_transfer_or_survive_removal(self, client):
        self.manual()
        row = dict(MANUAL, base_url="https://api.example.org/team/v1", credential="@session")
        secret = "secret-temporary"
        uid = self.change(definition=row, policy={}, api_key=secret)["profile"]
        self.assertFalse(model_profiles.session_key(self.load("bob"), uid, row))
        self.change(profile=uid, definition=dict(row, label="Edited"), policy={})
        self.assertEqual(model_profiles.session_key(self.owner, uid, row), secret)
        for change in [dict(base_url=row["base_url"]+"/other"), dict(url_mode="exact"),
                       dict(auth_header="api-key", auth_scheme="raw")]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "API key"):
                self.change(profile=uid, definition=dict(row, **change), policy={})
        with self.assertRaisesRegex(ValueError, "API key"):
            self.change(definition=row, policy={})
        with self.assertRaisesRegex(ValueError, "settings"):
            self.change(profile=uid, definition=row, policy={"invalid": 0}, api_key="replacement")
        lmstudio.attach(self.owner)
        self.assertEqual(model_profiles.session_key(self.owner, uid, row), secret)
        rev = providers.revision()
        with self.assertRaisesRegex(ValueError, "Confirm"):
            self.change("model_profile_test", profile=uid, profile_revision=rev)
        client.assert_not_called()
        client.return_value.getresponse.return_value=Answer(b'{"choices":[{"message":{"content":"OK"}}]}',False)
        self.change("model_profile_test", profile=uid, profile_revision=rev, allow_remote=True)
        self.assertEqual(client.return_value.request.call_args.args[-1]["Authorization"], "Bearer "+secret)
        with patch.object(model_profiles, "_sessions", {}):
            with self.assertRaisesRegex(ValueError, "Re-enter"):
                providers.chat(uid, MESSAGES)
        self.assertEqual(client.return_value.request.call_count, 1)
        self.change("model_profile_remove", profile=uid)
        self.assertFalse(model_profiles.session_key(self.owner, uid, row))

    @patch("calder.providers.HTTPSConnection")
    def test_server_keys_bind_the_query_and_use_server_header(self, client):
        self.manual()
        url = "https://gateway.example.org/infer?api-version=2025-04-01"
        entry = dict(base_url=url, url_mode="exact", api_key="server-only-value",
                     auth_header="api-key", auth_scheme="raw")
        os.environ["CALDER_MODEL_KEYS_JSON"] = json.dumps(dict(team=entry))
        row = dict(MANUAL, base_url=url, url_mode="exact", credential="team")
        with self.assertRaisesRegex(ValueError, "credential"):
            self.change(definition=dict(row, base_url=url.replace("2025","2026")), policy={})
        uid = self.change(definition=row, policy={})["profile"]
        self.assertEqual(self.owner.manual_profiles[uid]["auth_header"], "api-key")
        client.return_value.getresponse.return_value=Answer(b'{"choices":[{"message":{"content":"OK"}}]}',False)
        trace = {}
        providers.chat(uid, MESSAGES, trace=trace)
        _, target, _, headers = client.return_value.request.call_args.args
        self.assertEqual(target, "/infer?api-version=2025-04-01")
        self.assertEqual(headers["api-key"], entry["api_key"])
        self.assertNotIn("Authorization", headers)
        self.assertNotIn(entry["api_key"], json.dumps([model_profiles.credentials(), trace]))

    @patch("calder.providers.HTTPConnection")
    def test_structured_output_is_adapted_before_billing_and_preserves_trace_role(self, client):
        self.manual()
        schema = dict(type="json_schema", json_schema=dict(name="critique",schema=dict(type="object")))
        for mode in ("json", "prompt"):
            uid = self.change(definition=dict(MANUAL, output_mode=mode), policy={})["profile"]
            budget = supervisor.Budget(dict(calls=1,seconds=20,tokens=5000,dollars=2))
            client.return_value.getresponse.return_value=Answer(b'{"choices":[{"message":{"content":"{}"}}]}',False)
            scope = supervisor.current_budget.set(budget)
            try:
                providers.chat(uid, MESSAGES, response_format=schema)
            finally:
                supervisor.current_budget.reset(scope)
            data = json.loads(client.return_value.request.call_args.args[2])
            self.assertIn("JSON Schema", data["messages"][0]["content"])
            self.assertEqual(data["messages"], budget.calls[0]["messages"])
            self.assertEqual(budget.calls[0]["options"]["schema_name"], "critique")
            self.assertEqual(data.get("response_format"), {"type":"json_object"} if mode=="json" else None)
            self.assertNotIn("schema_name",data)

    def test_invalid_auth_and_output_are_rejected(self):
        self.manual()
        for header in ["Host","Content-Type","Content-Length","Cookie","Connection","Proxy-Authorization",
                       "X-Forwarded-Host","Transfer-Encoding","Not valid","X-Test\nSecret"]:
            with self.subTest(header=header), self.assertRaises(ValueError):
                model_profiles.definition(dict(MANUAL, credential="@session", auth_scheme="raw", auth_header=header))
        for fields in [dict(output_mode="arbitrary"),dict(auth_scheme="abc"),
                       dict(credential="@session",base_url="http://192.168.4.66:1235/v1")]:
            with self.assertRaises(ValueError):
                model_profiles.definition(dict(MANUAL,**fields))
        for value in ["", "fake\r\nInjected: value", " bad", 123]:
            with self.assertRaises(ValueError):
                self.change(definition=dict(MANUAL, credential="@session"), policy={}, api_key=value)
        self.assertEqual(self.load("alice").manual_profiles, {})

    def test_private_and_public_model_destinations(self):
        self.manual()
        for url in ["http://127.0.0.1:1234/v1","http://[::1]:1133/v1","http://host.docker.internal:1234/v1"]:
            self.assertTrue(model_profiles.endpoint(url)[1])
        for url in ["http://192.168.4.66:1235/v1","https://api.example.org/openai/v1"]:
            key=self.change(definition=dict(MANUAL,base_url=url),policy={})["profile"]
            self.assertFalse(providers.resolve(key)["local"])
            self.assertNotIn("trusted_lan",providers.resolve(key))
        for url in ["http://public.example.org/v1","https://user@example.org/v1","file:///a","http://169.254.169.254",
                    "http://localhost:0","http://localhost:1234/v1/responses","https://host.example/v1#key",
                    "https://example.org/../x","http://127.0.0.1:bad","http://0.0.0.0:1111"]:
            with self.subTest(url=url),self.assertRaises(ValueError):
                model_profiles.endpoint(url)
