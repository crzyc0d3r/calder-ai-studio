"""LM Studio host selection, typed discovery and offline behavior without live models."""
import json
import os
import unittest
from unittest.mock import patch

from calder import experiments, lmstudio, local, neural, providers, operations, storage, target_eval
from calder.testing import workspace


CHAT = {"type": "llm", "key": "responder", "loaded_instances": [{"id": "writer"}]}
REASONER = {"type": "llm", "key": "qwen", "loaded_instances": [{"id": "planner"}],
            "capabilities": {"reasoning": {"allowed_options": ["off", "low", "high"], "default": "high"}}}
EMBED = {"type": "embedding", "key": "nomic", "loaded_instances": []}
HOST = "host.docker.internal"


class LMStudioTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "CALDER_MODEL": "", "CALDER_EMBED_MODEL": "", "CALDER_OLLAMA_MODEL": "",
            "CALDER_LM_STUDIO_DISCOVER": "1", "CALDER_LM_STUDIO_HOST": HOST,
            "CALDER_LM_STUDIO_SCHEME": "http", "CALDER_LM_STUDIO_NETWORK_EMBEDDINGS": "0",
            "CALDER_LM_STUDIO_PORT": "3210", "CALDER_PROVIDERS_JSON": "[]", "CALDER_CEREBRAS_MODELS": "",
        }))
        self.enterContext(patch.dict(lmstudio._cache, clear=True))
        self.client = self.enterContext(patch("calder.lmstudio.HTTPConnection"))
        self.enterContext(patch("calder.lmstudio.HTTPSConnection", self.client))
        self.response = self.client.return_value.getresponse.return_value
        self.response.status = 200
        self.set_models(CHAT, EMBED)

    def set_models(self, *rows):
        self.response.read.return_value = json.dumps({"models": rows}).encode()

    def test_manual_mode_never_probes_and_keeps_only_server_pins(self):
        owner = operations.Owner("alice", "example")
        owner.model_discovery = False
        with operations.bind(owner):
            self.assertFalse(lmstudio.discovery())
            self.assertFalse(lmstudio.public_settings(owner)["discover"])
            self.assertEqual(lmstudio.models(), ("", ""))
            self.assertEqual(providers.catalog(), [])
            self.assertEqual(neural.capabilities()["hyde"], "")
            os.environ.update(CALDER_MODEL="pinned-chat", CALDER_EMBED_MODEL="pinned-vectors")
            self.assertEqual(lmstudio.models(), ("pinned-chat", "pinned-vectors"))
            self.assertEqual(providers.catalog()[0]["model"], "pinned-chat")
            os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
            self.assertEqual(lmstudio.models(), ("pinned-chat", ""))
            owner.lmstudio = lmstudio.connection("192.168.1.6", 1234, "https", True, "writer")
            settings = lmstudio.public_settings(owner)
            self.assertEqual(settings["host"], "192.168.1.6")
            self.assertEqual(settings["chat_model"], "writer")
            self.assertFalse(settings["discover"])
            self.assertEqual(settings["chats"], [])
            self.assertEqual(lmstudio.models(), ("", ""))
            self.assertEqual(providers.catalog(), [])
            providers.revision()
        self.client.assert_not_called()

    def test_discovery_preference_overrides_defaults_and_cached_models_per_owner(self):
        os.environ["CALDER_LM_STUDIO_DISCOVER"] = "0"
        alice, bob = (operations.Owner(name, "example") for name in ("alice", "bob"))
        alice.lmstudio_models = None
        self.assertFalse(lmstudio.discovery(alice))
        alice.model_discovery = True
        with operations.bind(alice):
            self.assertTrue(lmstudio.discovery())
            self.assertFalse(lmstudio.discovery(bob))
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))
            self.assertIsNotNone(alice.lmstudio_models)
            alice.model_discovery = False
            self.assertEqual(lmstudio.models(), ("", ""))
            self.assertEqual(lmstudio.primary_id(), "")
        bob.lmstudio = lmstudio.connection(HOST, 3210)
        bob.model_discovery = None
        self.assertTrue(lmstudio.discovery(bob))
        self.assertEqual(lmstudio.public_settings(bob)["chats"], ["writer"])
        self.client.assert_called_once()

    def test_explicit_probe_and_save_do_not_turn_discovery_back_on(self):
        owner = operations.Owner("alice", self.enterContext(workspace()))
        lmstudio.attach(owner)
        with operations.bind(owner):
            operations.handle(owner, dict(action="model_discovery_save", project="supplypilot",
                                          discover=False, settings_revision=providers.settings_revision(owner)))
            self.assertFalse(lmstudio.discovery())
        self.client.reset_mock()
        body = dict(project="supplypilot", host=HOST, port=3210, scheme="http", revision=0,
                    chat_model="writer")
        for action in ("lmstudio_test", "lmstudio_save"):
            result = operations.handle(owner, dict(body, action=action))
            self.assertEqual(result["chats"], ["writer"])
            self.assertFalse(lmstudio.discovery(owner))
        self.assertEqual(self.client.call_count, 2)
        self.client.reset_mock()
        owner = operations.Owner("alice", owner.database)
        lmstudio.attach(owner)
        with operations.bind(owner):
            settings = lmstudio.public_settings(owner)
            self.assertTrue(settings["overridden"])
            self.assertFalse(settings["discover"])
            self.assertEqual(settings["chat_model"], "writer")
            self.assertEqual(lmstudio.chat_profiles(), [])
            self.assertEqual(neural.capabilities()["neural"], "")
        self.client.assert_not_called()

    def test_discovery_supplies_real_chat_and_embedding_paths(self):
        self.set_models(EMBED, {"type": "llm", "key": "other"}, CHAT)
        profile, = providers.catalog()
        self.assertEqual((profile["id"], profile["model"], profile["local"]), ("lmstudio", "writer", True))
        self.assertNotIn(HOST, json.dumps(profile))
        self.assertEqual(neural.capabilities()["neural"], "nomic")
        self.assertEqual(neural.capabilities()["hyde"], "writer")
        self.client.assert_called_once_with(HOST, 3210, timeout=2)
        self.assertEqual(self.client.return_value.request.call_args.args, ("GET", "/api/v1/models"))
        with patch("calder.providers.HTTPConnection") as client:
            res = client.return_value.getresponse.return_value
            res.status = 200
            res.getheader.return_value = "application/json"
            res.read.return_value = b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'
            self.assertEqual(providers.chat("lmstudio", [{"role":"user", "content":"test"}])["content"], "ok")
            self.assertEqual(client.call_args.args, (HOST, 3210))
            method, path, body, *_ = client.return_value.request.call_args.args
            self.assertEqual((method, path, json.loads(body)["model"]), ("POST", "/v1/chat/completions", "writer"))
        with patch("calder.neural.HTTPConnection") as client:
            res = client.return_value.getresponse.return_value
            res.status = 200
            res.read.return_value = b'{"data":[{"index":0,"embedding":[3,4]}]}'
            self.assertEqual(neural.vectors(["test"], "nomic"), [[0.6,0.8]])
            self.assertEqual(client.call_args.args, (HOST, 3210))
            method, path, body, *_ = client.return_value.request.call_args.args
            self.assertEqual((method, path, json.loads(body)["model"]), ("POST", "/v1/embeddings", "nomic"))

    def test_explicit_ids_override_discovery_and_target_changes_revision(self):
        os.environ.update(CALDER_MODEL="chosen", CALDER_EMBED_MODEL="vectors", CALDER_LM_STUDIO_DISCOVER="0")
        self.assertEqual(lmstudio.models(), ("chosen", "vectors"))
        self.assertFalse(lmstudio.chat_profiles()[0]["reasoning_default"])
        first = providers.revision()
        os.environ["CALDER_LM_STUDIO_PORT"] = "1234"
        self.assertNotEqual(providers.revision(), first)
        self.client.assert_not_called()
        os.environ["CALDER_LM_STUDIO_DISCOVER"] = "1"
        del os.environ["CALDER_EMBED_MODEL"]
        self.set_models(REASONER, EMBED)
        self.assertEqual(lmstudio.models(), ("chosen", "nomic"))
        self.assertFalse(lmstudio.chat_profiles()[0]["reasoning_default"])

    def test_loaded_chat_switches_between_requests_without_changing_inflight_runs(self):
        original, fresh = (operations.Owner("alice", "example", role="operator") for _ in range(2))
        lmstudio.attach(original)
        self.set_models(CHAT, dict(REASONER, loaded_instances=[]), EMBED)
        with patch("calder.lmstudio.monotonic", return_value=1), operations.bind(original):
            before = providers.revision()
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))
            self.assertFalse(lmstudio.chat_profiles()[0]["reasoning_default"])
        self.set_models(dict(CHAT, loaded_instances=[]), REASONER, dict(EMBED, key="different"))
        with patch("calder.lmstudio.monotonic", return_value=10):
            self.assertEqual(lmstudio.models().chat, "writer")
            self.assertEqual(self.client.call_count, 1)
        lmstudio.attach(fresh)
        with patch("calder.lmstudio.monotonic", return_value=11), operations.bind(fresh):
            self.assertTrue(lmstudio.chat_profiles()[0]["reasoning_default"])
            self.assertEqual(lmstudio.models(), ("planner", "nomic"))
            self.assertNotEqual(providers.revision(), before)
        with operations.bind(original):
            self.assertEqual(lmstudio.models().chat, "writer")
            self.assertFalse(lmstudio.chat_profiles()[0]["reasoning_default"])
            self.assertEqual(providers.revision(), before)
        self.assertEqual(self.client.call_count, 2)

    def test_remote_chat_refresh_respects_model_defaults_and_ambiguity(self):
        os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
        for now, default, enabled in [(1, "on", True), (11, "off", False), (21, None, False)]:
            self.set_models(dict(CHAT, capabilities={"reasoning": {"default": default}}), EMBED)
            with patch("calder.lmstudio.monotonic", return_value=now):
                self.assertEqual(lmstudio.models(), ("writer", ""))
                self.assertIs(lmstudio.chat_profiles()[0]["reasoning_default"], enabled)
        self.set_models(CHAT, REASONER, EMBED)
        with patch("calder.lmstudio.monotonic", return_value=31):
            self.assertEqual(lmstudio.models(), ("", ""))
            self.assertEqual(lmstudio.primary_id(), "")
            self.assertEqual({p["model"]: p["reasoning_default"] for p in lmstudio.chat_profiles()},
                             {"writer": False, "planner": True})

    def test_multiple_loaded_instances_keep_stable_ids_and_individual_capabilities(self):
        wide = "group/model name/" + "a" * 200
        multi = dict(REASONER, loaded_instances=[
            {"id":"planner"},
            {"id":wide, "capabilities":{"reasoning":{
                "allowed_options":["on", "off", "unsupported", None, {}, "on"], "default":"off"}}},
            {"id":""}, {"id":"bad\nname"}, {"id":"x"*513}, None,
        ])
        self.set_models(CHAT, multi, EMBED)
        with patch("calder.lmstudio.monotonic", return_value=1):
            rows = lmstudio.chat_profiles()
            by_model = {p["model"]:p for p in rows}
            self.assertEqual(set(by_model), {"writer", "planner", wide})
            self.assertEqual(len({p["id"] for p in rows}), 3)
            self.assertEqual(by_model["planner"]["reasoning_options"], ["none","low","high"])
            self.assertTrue(by_model["planner"]["reasoning_default"])
            self.assertEqual(by_model[wide]["reasoning_options"], ["none","on"])
            self.assertFalse(by_model[wide]["reasoning_default"])
            self.assertEqual(by_model["writer"]["reasoning_options"], [])
            for profile in rows:
                self.assertRegex(profile["id"], r"^lmstudio-[0-9a-f]{16,64}$")
            before = providers.revision()
            self.assertEqual(lmstudio.models(), ("", "nomic"))
            self.assertEqual(neural.capabilities()["hyde"], "")
            with patch("calder.providers.chat") as chat, self.assertRaisesRegex(ValueError,"HyDE"):
                neural.hypothesis("Search?", None)
            chat.assert_not_called()
        self.set_models(EMBED, dict(multi, loaded_instances=multi["loaded_instances"][::-1]), CHAT)
        with patch("calder.lmstudio.monotonic", return_value=12):
            self.assertEqual(lmstudio.chat_profiles(), rows)
            self.assertEqual(providers.revision(), before)

    def test_explicit_primary_keeps_alternative_profiles_and_routes_hyde(self):
        os.environ.update(CALDER_MODEL="planner", CALDER_EMBED_MODEL="vectors")
        self.set_models(REASONER, CHAT, EMBED)
        profiles = lmstudio.chat_profiles()
        self.assertEqual(profiles[0]["id"], "lmstudio")
        self.assertEqual(profiles[0]["model"], "planner")
        self.assertTrue(profiles[0]["reasoning_default"])
        primary = lmstudio.instance_id("planner")
        self.assertEqual(lmstudio.primary_id(), primary)
        self.assertEqual({p["id"] for p in profiles[1:]}, {primary, lmstudio.instance_id("writer")})
        self.assertEqual(lmstudio.models(), ("planner","vectors"))
        with patch("calder.providers.chat", return_value={"content":"Example."}) as chat:
            self.assertEqual(neural.hypothesis("Search?", None), "Example.")
            self.assertEqual(chat.call_args.args[0], primary)
        before = providers.revision()
        os.environ["CALDER_MODEL"] = "writer"
        self.assertEqual(lmstudio.primary_id(), lmstudio.instance_id("writer"))
        self.assertNotEqual(providers.revision(), before)
        self.assertEqual(self.client.call_count, 1)

    def test_saved_graph_lists_the_hyde_primary_and_the_distinct_writer(self):
        self.set_models(CHAT, REASONER)
        writer = lmstudio.instance_id("writer")
        spec = dict(models=dict(writer=writer), evidence=dict(advanced=True, hyde=True))
        row = ("version", "designer", "Search", "created", json.dumps(spec))
        blocked, _, _ = target_eval._resolve(None, None, "sample", row)
        self.assertIn("primary chat model",blocked["reason"])
        self.assertEqual(blocked["profiles"], [writer])
        os.environ["CALDER_MODEL"] = "planner"
        target, _, _ = target_eval._resolve(None, None, "sample", row)
        self.assertEqual(target["reason"], "")
        self.assertEqual(set(target["profiles"]), {writer, lmstudio.instance_id("planner")})

    @patch("calder.providers.HTTPConnection")
    def test_saved_instance_binding_survives_other_model_unloading(self, client):
        os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
        self.set_models(CHAT, REASONER)
        reply = client.return_value.getresponse.return_value
        reply.status = 200
        reply.getheader.return_value = "application/json"
        reply.read.return_value = b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'
        with patch("calder.lmstudio.monotonic", return_value=1):
            profiles = providers.catalog()
            self.assertEqual({p["model"] for p in profiles}, {"writer", "planner"})
            self.assertTrue(all(p.get("trusted_lan") and not p["local"] for p in profiles))
            self.assertNotIn("lmstudio", {p["id"] for p in profiles})
            saved = {p["model"]: p["id"] for p in profiles}
        self.set_models(CHAT)
        with patch("calder.lmstudio.monotonic", return_value=12):
            self.assertEqual(lmstudio.primary_id(), "lmstudio")
            spec = dict(models=dict(writer=saved["writer"]))
            target, _, _ = target_eval._resolve(None,None,"sample",
                                                ("version","designer","Search","created",json.dumps(spec)))
            self.assertEqual(target["reason"], "")
            self.assertFalse(target_eval.selected_profiles(target)[0]["local"])
            with self.assertRaisesRegex(ValueError, "Confirm the remote"):
                experiments._methods({}, dict(chain=True, chain_profile=saved["writer"]))
            result = providers.chat(saved["writer"], [{"role":"user", "content":"test"}])
            self.assertEqual(result["model"], "writer")
            self.assertEqual(json.loads(client.return_value.request.call_args.args[2])["model"], "writer")
            with self.assertRaises(ValueError):
                providers.chat(saved["planner"], [])
            self.assertEqual(client.return_value.request.call_count, 1)

    def test_primary_is_validated_and_scoped_to_owner_and_request(self):
        db = self.enterContext(workspace())
        alice, bob = (operations.Owner(name, db) for name in ("alice", "bob"))
        self.set_models(CHAT, REASONER)
        body = dict(project="supplypilot", action="lmstudio_save", host=HOST, port=3210,
                    scheme="http", revision=0)
        for invalid in (True, None, "unknown", "writer ", "name"*130, "bad\nname"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "primary chat"):
                operations.handle(alice, dict(body, chat_model=invalid))
        probe = operations.handle(alice, dict(body, action="lmstudio_test"))
        self.assertEqual(probe["chats"], ["planner", "writer"])
        self.assertEqual(probe["chat"], "")
        lmstudio.attach(alice)
        with operations.bind(alice):
            before = providers.revision()
            save = operations.handle(alice, dict(body, chat_model="planner"))
            self.assertEqual(save["chats"], probe["chats"])
            self.assertEqual(save["chat"], "planner")
            self.assertEqual(lmstudio.primary_id(), "")
        fresh = operations.resolve("alice", db)
        lmstudio.attach(fresh)
        with operations.bind(fresh):
            settings = lmstudio.public_settings(fresh)
            self.assertEqual(settings["chat_model"], "planner")
            self.assertEqual(settings["primary_id"], lmstudio.instance_id("planner"))
            self.assertEqual(lmstudio.models().chat, "planner")
            with self.assertRaisesRegex(ValueError, "profiles changed"):
                providers.check_selection({"config": {"model": True}, "profile_revision": before})
        lmstudio.attach(bob)
        with operations.bind(bob):
            self.assertEqual(lmstudio.primary_id(), "")
            self.assertEqual(lmstudio.public_settings(bob)["chat_model"], "")
        # If an explicitly chosen model goes away, never switch to its neighbor.
        self.set_models(CHAT)
        with patch.dict(lmstudio._cache, clear=True), operations.bind(fresh):
            lmstudio.attach(fresh)
            self.assertEqual(lmstudio.models().chat, "")
            self.assertEqual(lmstudio.primary_id(), "")
            self.assertEqual([p["id"] for p in lmstudio.chat_profiles()], [lmstudio.instance_id("writer")])
        operations.handle(fresh, dict(project="bidforge", action="lmstudio_reset", revision=1))
        lmstudio.attach(fresh)
        self.assertEqual(lmstudio.public_settings(fresh)["chat_model"], "")

    def test_unavailable_server_retries_missing_models_after_cooldown(self):
        with patch("calder.lmstudio.monotonic", return_value=1):
            self.client.return_value.request.side_effect = ConnectionRefusedError()
            self.assertEqual(providers.catalog(), [])
            self.client.return_value.request.side_effect = None
            self.assertEqual(neural.capabilities()["neural"], "")
            self.assertEqual(self.client.call_count, 1)
        with patch("calder.lmstudio.monotonic", return_value=12):
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))

    def test_ambiguous_roles_are_not_guessed_and_resolved_ids_stay_stable(self):
        self.set_models(CHAT, dict(CHAT, loaded_instances=[{"id": "second"}]), EMBED,
                        None, {"type": "unknown", "key": "unknown"})
        with patch("calder.lmstudio.monotonic", return_value=1):
            self.assertEqual(lmstudio.models(), ("", "nomic"))
        self.set_models(CHAT, dict(EMBED, key="different"))
        with patch("calder.lmstudio.monotonic", return_value=15):
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))

    def test_invalid_or_inaccessible_server_keeps_offline_available(self):
        for status, raw in [(200, b"invalid"), (200, b"[]"), (401, b"{}"),
                            (302, b"{}"), (200, b"x" * 1_000_001)]:
            with self.subTest(status=status), patch.dict(lmstudio._cache, clear=True):
                self.response.status, self.response.read.return_value = status, raw
                self.assertEqual(lmstudio.models(), ("", ""))

    def test_native_default_stays_loopback_and_offline(self):
        self.enterContext(patch.dict(storage._ENV, clear=True))
        for key in ("CALDER_LM_STUDIO_HOST", "CALDER_LM_STUDIO_PORT", "CALDER_LM_STUDIO_DISCOVER"):
            del os.environ[key]
        self.assertEqual(providers.catalog(), [])
        self.assertEqual(lmstudio.endpoint().geturl(), "http://127.0.0.1:1234/v1")
        self.client.assert_not_called()

    def test_docker_alias_permission_is_limited_to_builtin_lm_studio(self):
        for name, value in (("HOST", "host.docker.internal.example"), ("HOST", "192.168.1.5/"),
                            ("HOST", "localhost@elsewhere"), ("PORT", "0"), ("PORT", "65536")):
            with patch.dict(os.environ, {"CALDER_LM_STUDIO_" + name: value}):
                with self.assertRaises(ValueError):
                    providers.catalog()
        self.client.assert_not_called()
        os.environ["CALDER_LM_STUDIO_DISCOVER"] = "0"
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(
            id="lmstudio", provider="LM Studio", label="custom", model="custom",
            base_url="http://host.docker.internal:3210/v1")])
        with self.assertRaises(ValueError):
            providers.catalog()
        self.client.assert_not_called()

    def test_ip_and_protocol_policy(self):
        for host in ["0.0.0.0", "169.254.169.254", "224.1.2.3", "::", "fe80::1", "fd00::1%eth0",
                     "::ffff:127.0.0.1", "127.1", "localhost:1234", "http://localhost", "other.example",
                     "10.0.0.1@localhost", "8.8.8.8", "192.168.0.300", None, 1]:
            with self.subTest(host=host), self.assertRaises(ValueError):
                lmstudio.connection(host, 1234)
        for port in [0, 65536, True, 1.5, "12/34", None]:
            with self.assertRaises(ValueError):
                lmstudio.connection("10.1.2.3", port)
        for host in ["10.1.2.3", "172.16.1.2", "192.168.1.5", "100.67.1.2", "fd00::1"]:
            self.assertFalse(lmstudio.connection(host, 1234).local)
        self.assertEqual(lmstudio.connection("fd00::1", 443, "https").target.geturl(),
                         "https://[fd00::1]:443/v1")
        self.assertFalse(lmstudio.connection("8.8.8.8", 443, "https").local)
        self.client.assert_not_called()

    def test_env_ip_is_remote_and_embedding_permission_is_enforced_at_dispatch(self):
        os.environ.update(CALDER_LM_STUDIO_HOST="192.168.1.5", CALDER_EMBED_MODEL="pinned")
        profile, = providers.catalog()
        self.assertFalse(profile["local"])
        self.assertTrue(profile["trusted_lan"])
        self.assertEqual(neural.capabilities()["neural"], "")
        self.assertEqual(neural.capabilities()["hyde"], "")
        before = providers.revision()
        with patch("calder.neural.HTTPConnection") as client:
            with self.assertRaisesRegex(ValueError, "network embeddings"):
                neural.vectors(["private text"], "pinned")
            client.assert_not_called()
        os.environ["CALDER_LM_STUDIO_NETWORK_EMBEDDINGS"] = "1"
        self.assertEqual(neural.capabilities()["neural"], "pinned")
        self.assertNotEqual(providers.revision(), before)
        with self.assertRaises(ValueError):
            providers.check_selection(dict(config=dict(model=True), profile_revision=before))

    def test_private_retrieval_uses_discovered_models_and_native_reranker_setting(self):
        os.environ.update(CALDER_LM_STUDIO_HOST="192.168.1.5", CALDER_RERANK_URL="")
        os.environ.pop("CALDER_RERANK_MODEL", None)
        self.enterContext(patch.dict(storage._ENV, CALDER_RERANK_MODEL="nomic-pairs"))
        with patch("calder.providers.chat", return_value=dict(content="Search terms.")) as send:
            self.assertEqual(neural.capabilities(), dict(neural="", hyde="", cross_encoder=""))
            with self.assertRaisesRegex(ValueError, "network retrieval"):
                neural.hypothesis("Test question?", None)
            send.assert_not_called()
            os.environ["CALDER_LM_STUDIO_NETWORK_EMBEDDINGS"] = "1"
            self.assertEqual(neural.capabilities(), dict(neural="nomic", hyde="writer", cross_encoder="nomic-pairs"))
            self.assertEqual(neural.hypothesis("Test question?", None), "Search terms.")
            self.assertEqual(send.call_args.args[0], "lmstudio")
            self.assertEqual(send.call_args.args[1][-1], dict(role="user",content="Test question?"))
            os.environ["CALDER_LM_STUDIO_NETWORK_EMBEDDINGS"] = "0"
            with self.assertRaisesRegex(ValueError, "network retrieval"):
                neural.hypothesis("Second question?", None)
            send.assert_called_once()

    def test_embedding_permission_does_not_enable_hyde_on_untrusted_hosts(self):
        os.environ.update(CALDER_LM_STUDIO_NETWORK_EMBEDDINGS="1", CALDER_LM_STUDIO_SCHEME="https",
                          CALDER_MODEL="writer", CALDER_EMBED_MODEL="nomic", CALDER_LM_STUDIO_DISCOVER="0")
        with patch("calder.providers.chat") as send:
            for host in ("8.8.8.8", "100.64.1.2"):
                os.environ["CALDER_LM_STUDIO_HOST"] = host
                self.assertEqual(neural.capabilities()["hyde"], "")
                with self.assertRaisesRegex(ValueError, "HyDE"):
                    neural.hypothesis("Question?", None)
            send.assert_not_called()
        self.client.assert_not_called()

    def test_only_private_builtin_addresses_skip_repeated_chat_confirmation(self):
        os.environ.update(CALDER_MODEL="writer", CALDER_LM_STUDIO_SCHEME="https", CALDER_LM_STUDIO_DISCOVER="0")
        private = ["10.0.0.7", "172.16.0.4", "172.31.255.2", "192.168.1.5", "fc00::1", "fd10::2"]
        other = ["100.64.1.2", "8.8.8.8", "172.32.0.1", "2606:4700:4700::1111"]
        for host in private + other:
            with self.subTest(host=host), patch.dict(os.environ, CALDER_LM_STUDIO_HOST=host):
                profile, = providers.catalog()
                self.assertFalse(profile["local"])
                self.assertIs(profile.get("trusted_lan", False), host in private)
                self.assertNotIn(host, json.dumps(profile))

    def test_custom_profile_cannot_claim_private_lm_studio_trust(self):
        os.environ.update(CALDER_LM_STUDIO_HOST="192.168.1.5", CALDER_LM_STUDIO_DISCOVER="0")
        custom = dict(id="custom", provider="LM Studio", model="writer", label="writer",
                      base_url="https://192.168.1.5:3210/v1")
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([custom])
        self.assertNotIn("trusted_lan", providers.catalog()[0])
        self.assertNotIn("reasoning_effort", providers._profiles()["custom"])
        for reserved in ("lmstudio", lmstudio.instance_id("writer")):
            os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(custom, id=reserved)])
            with self.assertRaisesRegex(ValueError, "Invalid model profile"):
                providers.catalog()
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(custom, trusted_lan=True)])
        with self.assertRaisesRegex(ValueError, "Invalid model profile"):
            providers.catalog()

    def test_shared_server_trust_requires_a_saved_admin_connection(self):
        os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
        os.environ["CALDER_LM_STUDIO_NETWORK_EMBEDDINGS"] = "1"
        owner = operations.Owner("alice", self.enterContext(workspace()), accounts=self.enterContext(workspace()))
        with operations.bind(owner):
            lmstudio.attach(owner)
            self.assertNotIn("trusted_lan", providers.catalog()[0])
            self.assertEqual(neural.capabilities()["hyde"], "")
            operations.handle(owner, dict(project="supplypilot", action="lmstudio_save", host="192.168.1.5",
                                          port=3210, scheme="http", revision=0, confirm_network=True,
                                          network_embeddings=True))
            lmstudio.attach(owner)
            profile, = providers.catalog()
            self.assertTrue(profile["trusted_lan"])
            self.assertFalse(profile["local"])
            self.assertEqual(neural.capabilities()["hyde"], "writer")

    def test_private_chat_still_requires_explicit_remote_use(self):
        os.environ["CALDER_LM_STUDIO_HOST"] = "10.1.2.3"
        self.assertTrue(providers.catalog()[0]["trusted_lan"])
        with self.assertRaisesRegex(ValueError, "Choose a configured model"):
            local.assignments({})
        body = dict(config=dict(model=True, models={"writer": "lmstudio"}), profile_revision=providers.revision())
        with self.assertRaisesRegex(ValueError, "Confirm the remote model"):
            experiments._methods({}, body)
        with self.assertRaisesRegex(ValueError, "Model profiles changed"):
            providers.check_selection(dict(config=body["config"]))

    def test_https_for_discovery_chat_and_vectors(self):
        os.environ.update(CALDER_LM_STUDIO_SCHEME="https", CALDER_LM_STUDIO_HOST="10.1.2.3",
                          CALDER_LM_STUDIO_NETWORK_EMBEDDINGS="1")
        with patch("calder.lmstudio.HTTPSConnection") as client:
            client.return_value.getresponse.return_value = self.response
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))
            self.assertEqual(client.call_args.args, ("10.1.2.3", 3210))
        with patch("calder.providers.HTTPSConnection") as client:
            client.return_value.getresponse.return_value.status = 403
            with self.assertRaises(ValueError):
                providers.chat("lmstudio", [])
            self.assertEqual(client.call_args.args, ("10.1.2.3", 3210))
        with patch("calder.neural.HTTPSConnection") as client:
            client.return_value.getresponse.return_value.status = 403
            with self.assertRaises(ValueError):
                neural.vectors(["example"], "nomic")
            self.assertEqual(client.call_args.args, ("10.1.2.3", 3210))
        self.client.assert_not_called()

    def test_user_settings_persist_across_projects_not_owners_and_reset_safely(self):
        db = self.enterContext(workspace())
        alice, bob = (operations.Owner(name, db) for name in ("alice", "bob"))
        body = dict(project="supplypilot", host="192.168.1.5", port=8787, scheme="http", revision=0)
        operations.handle(alice, dict(body, action="lmstudio_test"))
        self.assertEqual(self.client.return_value.request.call_args.args, ("GET", "/api/v1/models"))
        lmstudio.attach(alice)
        self.assertFalse(lmstudio.public_settings(alice)["overridden"])
        save = dict(body, action="lmstudio_save", network_embeddings=True, confirm_network=True)
        self.set_models(REASONER, EMBED)
        operations.handle(alice, save)
        self.set_models(CHAT, EMBED)
        with operations.bind(alice):
            self.assertEqual(lmstudio.endpoint().hostname, HOST)  # in-flight requests keep the snapshot
        fresh = operations.resolve("alice", db)
        lmstudio.attach(fresh)
        with operations.bind(fresh):
            self.assertFalse(providers.catalog()[0]["local"])
            self.assertEqual(lmstudio.models().chat, "planner")
            self.assertTrue(lmstudio.chat_profiles()[0]["reasoning_default"])
            self.assertEqual(lmstudio.endpoint().geturl(), "http://192.168.1.5:8787/v1")
            self.assertEqual(neural.capabilities()["neural"], "nomic")
        lmstudio.attach(bob)
        self.assertEqual(lmstudio.public_settings(bob)["host"], HOST)
        with storage.connect(db,owner=bob) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM lmstudio_settings").fetchone()[0],0)
        with self.assertRaisesRegex(ValueError, "another tab"):
            operations.handle(fresh, save)
        self.response.status = 302
        with self.assertRaisesRegex(ValueError, "Could not read"):
            operations.handle(fresh, dict(save, revision=1, port=8788))
        lmstudio.attach(fresh)
        self.assertEqual(lmstudio.public_settings(fresh)["port"], 8787)
        operations.handle(fresh, dict(project="bidforge", action="lmstudio_reset", revision=1))
        lmstudio.attach(fresh)
        self.assertEqual(lmstudio.public_settings(fresh)["revision"], 2)
        self.assertEqual(lmstudio.public_settings(fresh)["host"], HOST)

    def test_require_permission_and_network_confirmation_before_saving(self):
        body = dict(project="supplypilot", host="192.168.1.5", port=1234,
                    scheme="http", action="lmstudio_save", revision=0)
        with self.assertRaisesRegex(ValueError, "Confirm"):
            operations.handle(operations.Owner("alice","example"), body)
        for owner in [operations.Owner("bob","example",role="operator"),
                      operations.Owner("eve","example",denied=["model"])]:
            self.assertIsNone(lmstudio.public_settings(owner))
            for action in ("lmstudio_save","lmstudio_test","lmstudio_reset"):
                with self.assertRaisesRegex(ValueError,"permission"):
                    operations.handle(owner,dict(body,action=action,confirm_network=True))
        self.client.assert_not_called()
