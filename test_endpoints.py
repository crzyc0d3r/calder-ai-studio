"""Offline checks for endpoint validation, credential scope and wire targets."""
import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from calder.endpoints import destination, endpoint, request_target


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected connection")))

    def test_post_target_for_base_and_exact_urls(self):
        for path, mode, expected in (
            ("", "base", "/chat/completions"),
            ("/", "base", "/chat/completions"),
            ("/v1/", "base", "/v1/chat/completions"),
            ("/v1/chat/completions", "base", "/v1/chat/completions"),
            ("/v1/chat/completions/", "base", "/v1/chat/completions"),
            ("/v1?api-version=2025-03-01-preview", "base", "/v1/chat/completions?api-version=2025-03-01-preview"),
            ("/v1/chat/completions", "exact", "/v1/chat/completions"),
            ("/v1/chat/completions/", "exact", "/v1/chat/completions/"),
            ("/models/test:predict", "exact", "/models/test:predict"),
            ("/tenant/chat/?api_version=v1beta2&v=4", "exact", "/tenant/chat/?api_version=v1beta2&v=4"),
            ("?version=latest", "exact", "/?version=latest"),
            ("", "exact", "/"),
        ):
            with self.subTest(path=path, mode=mode):
                root = "https://server.example.org:8443"
                address, local = endpoint(root + path, mode)
                self.assertFalse(local)
                self.assertEqual(request_target(address, mode), expected)
                self.assertEqual(destination(root + path, mode), root + expected)

    def test_credentials_are_bound_to_the_normalized_full_url(self):
        base = "https://API.example.org:443/Deployment-A/v1/?api-version=2024-10-21"
        exact = "https://api.example.org/Deployment-A/v1/chat/completions?api-version=2024-10-21"
        self.assertEqual(destination(base), exact)
        self.assertEqual(destination(exact), exact)
        self.assertEqual(destination(exact, "exact"), exact)
        self.assertEqual(destination("http://[0:0:0:0:0:0:0:1]:80/v1"), "http://[::1]/v1/chat/completions")
        self.assertEqual(destination("http://[fd00::2]:8000/chat/", "exact"), "http://[fd00::2]:8000/chat/")
        for alternate in (exact.replace("api.", "other."), exact.replace(".org/", ".org:8443/"),
                          exact.replace("Deployment", "deployment"), exact.replace("?", "/?"),
                          exact.replace("2024", "2025"), exact.split("?")[0]):
            with self.subTest(url=alternate):
                self.assertNotEqual(destination(alternate, "exact"), destination(base))
        self.assertNotEqual(destination(base, "exact"), destination(base))

    def test_only_loopback_and_the_docker_host_alias_are_local(self):
        for host in ("127.0.0.1", "127.0.0.2", "[::1]", "LOCALHOST", "host.docker.internal"):
            with self.subTest(host=host):
                self.assertTrue(endpoint("http://" + host + ":8000/v1")[1])
        for host in ("vllm", "my_model-2", "node.local", "gateway.docker.internal", "10.0.0.1",
                     "172.31.1.1", "192.168.4.66", "100.64.1.2", "[fd12:3456::2]"):
            with self.subTest(host=host):
                parsed, local = endpoint("http://" + host + ":8000/v1")
                self.assertFalse(local)
                self.assertEqual(parsed.port, 8000)
        self.assertFalse(endpoint("https://api.example.org/v1")[1])
        self.assertFalse(endpoint("https://8.8.8.8/v1")[1])

    def test_ambiguous_or_unsafe_hosts_are_rejected(self):
        for host in ("0.0.0.0", "[::]", "[fe80::1]", "169.254.169.254", "[fd00:ec2::254]",
                     "100.100.100.200", "168.63.129.16", "metadata", "metadata.google.internal",
                     "instance-data.ec2.internal", "[::ffff:127.0.0.1]", "224.0.0.1", "127.1", "0x7f000001",
                     "0x7f.0.0.1", "2130706433", "0177.0.0.1", "127.0.0.999", "[::1]extra",
                     "host:0", "host:65536", "host:", "host:abc", "-bad", "host..name", ".name"):
            for scheme in ("http", "https"):
                with self.subTest(host=host, scheme=scheme), self.assertRaises(ValueError):
                    endpoint(f"{scheme}://{host}/v1")
        for url in ("http://public.example.org/v1", "http://8.8.8.8/v1", "http://host.docker.internal.example/",
                    "file:///v1", "ftp://localhost/v1", "//missing-scheme/path", "http:///no-host", None, 1):
            with self.subTest(url=url), self.assertRaises(ValueError):
                endpoint(url)

    def test_paths_and_queries_reject_credentials_controls_and_redirects(self):
        for suffix in ("user:secret@server.example/v1", "secret@server.example/v1", "host/v1#secret", "host/v1#",
                       "host/v1/../other", "host/./v1", "host//other.example/v1", "host/v1/%2e%2e",
                       "host/v1/%0d%0aHeader", "host/v1\\other", "host/v1\tsecret", "host/\n", "host/\x00",
                       "host/v1?token=secret", "host/v1?api-key=secret", "host/v1?signature=secret",
                       "host/v1?api-version=2024-10-21&key=secret", "host/v1?version=secret",
                       "host/v1?apiVersion=1&api-version=2", "host/v1?api-version=1;token=secret",
                       "host/v1?next=https://elsewhere.example", "host/v1?version=%31", "host/v1?"):
            for mode in ("base", "exact"):
                with self.subTest(url=suffix, mode=mode), self.assertRaises(ValueError) as error:
                    destination("https://" + suffix, mode)
                self.assertNotIn("secret", str(error.exception))
        with self.assertRaises(ValueError):
            request_target(urlsplit("https://server.example/v1?key=hidden"))
        with self.assertRaises(ValueError):
            endpoint("https://server.example/v1", "guess")
        with self.assertRaises(ValueError):
            endpoint("https://server.example/v1/responses")

    @patch("calder.providers.HTTPSConnection")
    def test_dispatch_preserves_exact_target_and_does_not_follow_redirects(self, client):
        from calder import providers
        target = "/custom/chat/?api-version=2025-01-01-preview"
        profile = dict(id="example", provider="Example", label="Gateway", model="demo",
                       base_url="https://api.example.org"+target, url_mode="exact")
        reply = client.return_value.getresponse.return_value
        reply.status = 307
        reply.getheader.return_value = "https://different.example.org/"
        with patch.dict(os.environ, CALDER_MODEL="", CALDER_OLLAMA_MODEL="", CALDER_CEREBRAS_MODELS="",
                        CALDER_LM_STUDIO_DISCOVER="0", CALDER_PROVIDERS_JSON=json.dumps([profile])):
            with self.assertRaisesRegex(providers.ProviderRejected, "307"):
                providers.chat("example", [{"role":"user", "content":"example"}])
        self.assertEqual(client.call_count, 1)
        self.assertEqual(client.call_args.args[0], "api.example.org")
        client.return_value.request.assert_called_once()
        self.assertEqual(client.return_value.request.call_args.args[:2], ("POST", target))


if __name__ == "__main__":
    unittest.main()
