"""LM Studio host selection, typed discovery and offline behavior without live models."""
import json
import os
import unittest
from unittest.mock import patch

from calder import experiments, lmstudio, local, neural, providers, operations, storage
from calder.testing import workspace


CHAT = {"type": "llm", "key": "gemma", "loaded_instances": [{"id": "writer"}]}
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
            "CALDER_LM_STUDIO_PORT": "3210", "CALDER_PROVIDERS_JSON": "[]",
        }))
        self.enterContext(patch.dict(lmstudio._cache, clear=True))
        self.client = self.enterContext(patch("calder.lmstudio.HTTPConnection"))
        self.response = self.client.return_value.getresponse.return_value
        self.response.status = 200
        self.set_models(CHAT, EMBED)

    def set_models(self, *rows):
        self.response.read.return_value = json.dumps({"models": rows}).encode()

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
        os.environ.update(CALDER_MODEL="chosen", CALDER_EMBED_MODEL="vectors")
        self.assertEqual(lmstudio.models(), ("chosen", "vectors"))
        self.assertFalse(lmstudio.reasoning_enabled())
        first = providers.revision()
        os.environ["CALDER_LM_STUDIO_PORT"] = "1234"
        self.assertNotEqual(providers.revision(), first)
        self.client.assert_not_called()
        del os.environ["CALDER_EMBED_MODEL"]
        self.set_models(REASONER, EMBED)
        self.assertEqual(lmstudio.models(), ("chosen", "nomic"))
        self.assertFalse(lmstudio.reasoning_enabled())

    def test_loaded_chat_switches_between_requests_without_changing_inflight_runs(self):
        original, fresh = (operations.Owner("alice", "example", role="operator") for _ in range(2))
        lmstudio.attach(original)
        self.set_models(CHAT, dict(REASONER, loaded_instances=[]), EMBED)
        with patch("calder.lmstudio.monotonic", return_value=1), operations.bind(original):
            before = providers.revision()
            self.assertEqual(lmstudio.models(), ("writer", "nomic"))
            self.assertFalse(lmstudio.reasoning_enabled())
        self.set_models(dict(CHAT, loaded_instances=[]), REASONER, dict(EMBED, key="different"))
        with patch("calder.lmstudio.monotonic", return_value=10):
            self.assertEqual(lmstudio.models().chat, "writer")
            self.assertEqual(self.client.call_count, 1)
        lmstudio.attach(fresh)
        with patch("calder.lmstudio.monotonic", return_value=11), operations.bind(fresh):
            self.assertTrue(lmstudio.reasoning_enabled())
            self.assertEqual(lmstudio.models(), ("planner", "nomic"))
            self.assertNotEqual(providers.revision(), before)
        with operations.bind(original):
            self.assertEqual(lmstudio.models().chat, "writer")
            self.assertFalse(lmstudio.reasoning_enabled())
            self.assertEqual(providers.revision(), before)
        self.assertEqual(self.client.call_count, 2)

    def test_remote_chat_refresh_respects_model_defaults_and_ambiguity(self):
        os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
        for now, default, enabled in [(1, "on", True), (11, "off", False), (21, None, False)]:
            self.set_models(dict(CHAT, capabilities={"reasoning": {"default": default}}), EMBED)
            with patch("calder.lmstudio.monotonic", return_value=now):
                self.assertEqual(lmstudio.models(), ("writer", ""))
                self.assertIs(lmstudio.reasoning_enabled(), enabled)
        self.set_models(CHAT, REASONER, EMBED)
        with patch("calder.lmstudio.monotonic", return_value=31):
            self.assertEqual(lmstudio.models(), ("", ""))
            self.assertFalse(lmstudio.reasoning_enabled())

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

    def test_only_private_builtin_addresses_skip_repeated_chat_confirmation(self):
        os.environ.update(CALDER_MODEL="writer", CALDER_LM_STUDIO_SCHEME="https")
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
        custom = dict(id="lmstudio", provider="LM Studio", model="writer", label="writer",
                      base_url="https://192.168.1.5:3210/v1")
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([custom])
        self.assertNotIn("trusted_lan", providers.catalog()[0])
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(custom, trusted_lan=True)])
        with self.assertRaisesRegex(ValueError, "Invalid model profile"):
            providers.catalog()

    def test_shared_server_trust_requires_a_saved_admin_connection(self):
        os.environ["CALDER_LM_STUDIO_HOST"] = "192.168.1.5"
        owner = operations.Owner("alice", self.enterContext(workspace()), accounts=self.enterContext(workspace()))
        with operations.bind(owner):
            lmstudio.attach(owner)
            self.assertNotIn("trusted_lan", providers.catalog()[0])
            operations.handle(owner, dict(project="supplypilot", action="lmstudio_save", host="192.168.1.5",
                                          port=3210, scheme="http", revision=0, confirm_network=True))
            lmstudio.attach(owner)
            profile, = providers.catalog()
            self.assertTrue(profile["trusted_lan"])
            self.assertFalse(profile["local"])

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
            self.assertTrue(lmstudio.reasoning_enabled())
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
