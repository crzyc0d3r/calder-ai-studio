"""Black-box checks of the local HTTP workspaces with an isolated PostgreSQL schema."""

import json
import threading
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from calder.testing import server_workspace
import run


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not run.PRODUCTS:
            raise unittest.SkipTest("No product workspace installed")
        database = cls.enterClassContext(server_workspace())
        cls.enterClassContext(patch.object(run, "DB", database))
        server = ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace)
        cls.addClassCleanup(server.server_close)
        if server.server_port == 48850:
            # Keep that port reserved while choosing a different test port.
            server = ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace)
            cls.addClassCleanup(server.server_close)
        cls.address = server.server_address
        thread = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.open_product(next(iter(run.PRODUCTS)))

    def http(self, path, body=None, headers=None):
        # A fresh connection per call makes persistence depend on the cookie alone.
        opts = dict(headers or {})
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            opts.setdefault("Content-Type", "application/json")
        connection = HTTPConnection(*self.address, timeout=10)
        try:
            connection.request("GET" if body is None else "POST", path, body, opts)
            response = connection.getresponse()
            raw = response.read()
            if response.headers.get_content_type() == "application/json":
                raw = json.loads(raw)
            return response.status, raw, response.headers
        finally:
            connection.close()

    def open_product(self, slug):
        if slug not in run.PRODUCTS:
            self.skipTest(f"{slug} is absent from this checkout")
        self.base = f"/{slug}/"
        status, first, headers = self.http(self.base + "api/state")
        self.assertEqual(status, 200)
        session = SimpleCookie(headers["Set-Cookie"])["calder_session"]
        self.assertTrue(session["httponly"])
        self.assertEqual(session["samesite"].lower(), "strict")
        self.cookie = {"Cookie": f"{session.key}={session.value}"}
        self.assertEqual(first["version"], 0)
        self.first = self.case = first

    def api(self, endpoint, body=None, expected=200, **headers):
        status, result, _ = self.http(self.base + "api/" + endpoint, body, self.cookie | headers)
        self.assertEqual(status, expected, result)
        if expected != 200:
            self.assertTrue(result["detail"])
        return result

    def step(self, action, **data):
        version = self.case["version"]
        self.case = self.api("action", dict(action=action, version=version, data=data))
        self.assertEqual(self.case["version"], version + 1)
        self.assertEqual(self.case["history"][-1]["action"], action)
        self.assertEqual(self.api("state"), self.case)
        return self.case["report"]

    def reject(self, action, **data):
        body = dict(action=action, version=self.case["version"], data=data)
        self.api("action", body, expected=422)
        self.assertEqual(self.api("state"), self.case)

    def evidence(self, question, fact):
        answer = self.api("ask", {"question": question})
        self.assertEqual(answer["version"], self.case["version"])
        self.assertIn(fact, answer["answer"])
        self.assertIn("[1]", answer["answer"])
        self.assertTrue(answer["sources"][0]["text"])
        self.assertTrue(answer["trace"])
        self.assertEqual(self.api("state"), self.case)
        return {doc["id"] for doc in answer["sources"]}

    def check_reset(self):
        self.assertEqual(self.step("__reset__"), self.first["report"])
        self.assertEqual(self.case["state"], self.first["state"])
        self.assertEqual(self.case["flow"]["cursor"], self.first["flow"]["cursor"])
        self.assertGreater(len(self.case["history"]), 1)

    def test_revenue_investigations_use_a_separate_versioned_register(self):
        self.open_product("revenueguard")
        info = self.api("investigations")
        self.assertEqual(info["cases"], [])
        body = dict(title="December run", action="investigate", model="", files=info["sample"])
        self.api("investigations", body, expected=403, Origin="https://foreign.invalid")
        first = self.api("investigations", body)
        self.assertEqual(first["total"], 370125)
        self.assertEqual(set(first["fingerprints"]), set(first["files"]))
        self.assertEqual(self.api("state"), self.first)
        url = "investigations?id=" + first["id"]
        self.assertEqual(self.api(url), first)
        self.assertEqual(self.http(self.base + "api/" + url)[0], 422)
        edit = dict(id=first["id"], revision=1, action="dismiss", order="NL-104", note="Fee under review")
        self.assertEqual(self.api("investigations", edit)["total"], 240100)
        self.api("investigations", edit, expected=422)
        self.assertEqual(self.api(url + "&revision=1"), first)
        self.assertEqual(self.api("investigations")["cases"][0]["revision"], 2)
        self.assertEqual(self.http("/bidforge/api/investigations", body, self.cookie)[0], 404)

    def test_bidforge(self):
        self.open_product("bidforge")
        self.reject("approve", id="4.2")
        self.reject("export", id="4.2", kind="csv")
        question = "Does Northline cover hotels 11 and 12?"
        self.assertNotIn("PARTNER", self.evidence(question, "signed agreement"))
        self.step("partner", id="4.2", signed=True)
        self.assertIn("PARTNER", self.evidence(question, "All 12"))
        self.step("approve", id="4.2")
        self.step("export", id="4.2", kind="csv")
        self.assertIn("Partner agreement", self.case["state"]["export"]["content"])
        self.check_reset()

    def test_fieldsense(self):
        self.open_product("fieldsense")
        self.step("scan", serial="CC-07-2271")
        sources = self.evidence("Which valve kit fits replacement revision B?", "VP-18")
        self.assertIn("SB-41B", sources)
        self.assertNotIn("SB-41A", sources)
        dispatch = dict(sku="VP-18", serial="CC-07-2271", slot="t2")
        self.reject("dispatch", **dispatch)
        self.step("request")
        self.reject("receive", sku="VP-14")
        self.step("receive", sku="VP-18")
        self.step("dispatch", **dispatch)
        final = self.step("sign", passed=True, note="Verified flow restored.")
        self.assertEqual(final["phase"], "closed")
        self.check_reset()

    def test_invoiceiq(self):
        self.open_product("invoiceiq")
        self.assertIn("REC", self.evidence("Which supplier receipts count?", "$7,000"))
        self.reject("post")
        self.assertTrue(self.step("receipt")["ready"])
        self.assertTrue(self.step("post")["posted"])
        debit, credit = self.case["state"]["ledger"]
        self.assertEqual(debit["debit"], credit["credit"])
        self.assertEqual(debit["debit"], 4_200_000)
        self.reject("post")
        self.check_reset()

    def test_revenueguard(self):
        self.open_product("revenueguard")
        self.assertEqual(self.step("draft")["total"], 960_000)
        self.step("waiver")
        self.reject("approve")
        self.assertIn("W12", self.evidence("What does the waiver exclude?", "$8,400"))
        self.step("draft")
        self.assertEqual(self.step("approve")["posted"], 840_000)
        self.reject("approve")
        self.check_reset()

    def test_supplypilot(self):
        self.open_product("supplypilot")
        self.assertIn("RATE-7", self.evidence("Which freight route is cheapest?", "$185"))
        self.reject("reserve", route="shared")
        self.step("reserve", route="peninsula")
        self.step("dispatch", transfer="SJ-247")
        self.reject("deliver", transfer="SJ-247", stop="H12")
        self.step("deliver", transfer="SJ-247", stop="H11")
        self.reject("deliver", transfer="SJ-247", stop="H11")
        self.assertEqual(self.step("deliver", transfer="SJ-247", stop="H12")["in_transfer"], 0)
        self.assertEqual(self.case["state"]["stage"], "complete")
        self.check_reset()

    def test_same_revision_allows_only_one_writer(self):
        start = threading.Barrier(2, timeout=10)

        def submit():
            start.wait()
            return self.http(self.base + "api/action", {"version": 0, "action": "__reset__"}, self.cookie)[0]

        with ThreadPoolExecutor(2) as pool:
            writes = [pool.submit(submit) for _ in range(2)]
            self.assertCountEqual([f.result() for f in writes], [200, 409])
        saved = self.api("state")
        self.assertEqual((saved["version"], len(saved["history"])), (1, 1))
        self.api("action", {"version": True, "action": "__reset__"}, expected=409)
        self.assertEqual(self.api("state"), saved)
        _, unrelated, _ = self.http(self.base + "api/state")
        self.assertEqual(unrelated, self.first)

    def test_text_and_simple_pdf(self):
        note = "Meridian Hotels · Field crews must carry valve kits."
        self.assertEqual(self.api("extract", note.encode("utf-8-sig"))["text"], note)
        stream = zlib.compress(rb"BT (Order \050507\051) Tj ET")
        pdf = b"%PDF-1.4\n<< /Filter /FlateDecode >>\nstream\n" + stream + b"\nendstream\n%%EOF"
        self.assertEqual(self.api("extract", pdf)["text"], "Order (507)")
        multiline=b"%PDF-1.4\n<<>>\nstream\nBT (Invoice: 889) Tj 0 -12 Td (PO: 507) Tj ET\nendstream\n%%EOF"
        self.assertEqual([line.strip() for line in self.api("extract",multiline)["text"].splitlines()],
                         ["Invoice: 889","PO: 507"])
        for invalid in (b"\x00", b" ", b"%PDF-1.4\n/Encrypt", b"\xff"):
            self.api("extract", invalid, expected=422)
        self.assertEqual(self.api("state"), self.first)

    def test_abstention_and_request_validation(self):
        no_hits = self.api("ask", {"question": "qzxvqzxv"})
        self.assertEqual(no_hits["sources"], [])
        self.assertNotIn("[1]", no_hits["answer"])
        self.api("ask", {"question": " "}, expected=422)
        self.api("action", {}, expected=415, **{"Content-Type": "text/plain"})
        self.api("action", [], expected=422)
        self.reject("nonexistent")

    def test_local_request_boundaries(self):
        self.api("state", expected=403, Host="example.invalid")
        self.api("action", {"action": "__reset__", "version": 0},
                 expected=403, Origin="https://example.invalid")
        self.assertEqual(self.api("state"), self.first)
        for name in run.PRODUCTS:
            with self.subTest(product=name):
                root = f"/{name}/"
                status, page, _ = self.http(root)
                self.assertEqual(status, 200)
                self.assertIn(b'href="actions.css"', page)
                self.assertIn(b'aria-controls="appUtilities"', page)
                actions = [b"more", b"activity", b"reset", b"ask"]
                if name == "bidforge":
                    actions.insert(1, b"export")
                self.assertEqual([part.split(b'"', 1)[0] for part in page.split(b'data-symbol="')[1:]], actions)
                self.assertEqual(self.http(root + "agent.js")[0], 200)
                status, _, headers = self.http(root + "actions.css")
                self.assertEqual(status, 200)
                self.assertEqual(headers.get_content_type(), "text/css")
                for path in ("../product.py", "../docs/architecture.svg", "%2e%2e/product.py"):
                    self.assertEqual(self.http(root + path)[0], 404)


if __name__ == "__main__":
    unittest.main()
