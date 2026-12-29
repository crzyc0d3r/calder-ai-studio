"""Exercise the local run journal and HTTP studio without touching a demo workspace."""

import json
import os
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from calder import storage
from calder.testing import server_workspace, workspace
import run
import studio


# Each change produces a different business snapshot, even with just one product installed.
CHANGES = {
    "bidforge": ("partner", {"id": "4.2", "signed": True}),
    "fieldsense": ("scan", {"serial": "CC-07-2271"}),
    "invoiceiq": ("receipt", {"qty": 1}),
    "revenueguard": ("waiver", {}),
    "supplypilot": ("allocate", {}),
}


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not run.PRODUCTS:
            raise unittest.SkipTest("No product installed")
        database = cls.enterClassContext(server_workspace())
        cls.enterClassContext(patch.object(run, "DB", database))
        inference = patch.dict(os.environ, {"CALDER_MODEL": ""})
        inference.start()
        cls.addClassCleanup(inference.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace)
        cls.addClassCleanup(server.server_close)
        if server.server_port == 48850:
            server = ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace)
            cls.addClassCleanup(server.server_close)
        cls.address = server.server_address
        worker = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        worker.start()
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.product = next(iter(run.PRODUCTS))
        self.cookie = ""
        self.catalog = self.call("/api/catalog")
        self.question = self.catalog["products"][self.product]["examples"][0]

    def call(self, endpoint, body=None, status=200):
        path = endpoint if endpoint.startswith("/") else f"/{self.product}/api/{endpoint}"
        headers = {"Cookie": self.cookie} if self.cookie else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        with closing(HTTPConnection(*self.address, timeout=10)) as client:
            client.request("GET" if body is None else "POST", path,
                           None if body is None else json.dumps(body).encode(), headers)
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, (path, raw[:200]))
            if not self.cookie:
                session = SimpleCookie(response.getheader("Set-Cookie"))["calder_session"]
                self.cookie = f"{session.key}={session.value}"
            payload = json.loads(raw)
            if status != 200:
                self.assertTrue(payload["detail"])
            return payload

    def check_spans(self, spans):
        self.assertTrue(spans)
        seen = set()
        for span in spans:
            self.assertIsInstance(span["id"], str)
            self.assertTrue(span["id"])
            self.assertNotIn(span["id"], seen)
            self.assertTrue(span["name"])
            self.assertTrue(span["kind"])
            self.assertIsInstance(span["parents"], list)
            self.assertTrue(set(span["parents"]) <= seen)
            self.assertGreaterEqual(span["start_ms"], 0)
            self.assertGreaterEqual(span["ms"], 0)
            self.assertIn("inputs", span)
            self.assertIn("outputs", span)
            seen.add(span["id"])
        self.assertTrue(any(len(s["parents"]) > 1 for s in spans), "Expected a branch join")

    def test_graph_view_assets_and_mime_types_over_http(self):
        assets = {
            "?view=graph": "text/html", "trace.html": "text/html",
            "graph-layout.js": "text/javascript", "graph-model.js": "text/javascript",
            "graph-view.js": "text/javascript", "graph-view.css": "text/css",
            "example.json": "application/json",
        }
        for resource, mime in assets.items():
            with self.subTest(resource=resource), closing(HTTPConnection(*self.address, timeout=10)) as client:
                client.request("GET", "/studio/" + resource)
                response = client.getresponse()
                body = response.read()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), mime)
                self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
                self.assertTrue(body.strip())
                file = "index.html" if resource == "?view=graph" else resource
                self.assertEqual(body, (run.ROOT / "viewer" / file).read_bytes())
                if resource == "example.json":
                    self.check_spans(json.loads(body)["spans"])

    def test_studio_serves_only_named_files(self):
        # The index is served at /studio/ only, even though index.html exists.
        for resource in ("index.html", "graph-layout.js.map", "notes.json", "extra.css",
                         "../viewer/example.json", "%2e%2e/viewer/example.json", "sub/graph-view.js"):
            with self.subTest(resource=resource):
                self.call("/studio/" + resource, status=404)
        self.call("/studio/example.json", {}, 404)

    def test_preview_supplies_graph_topology_and_trace_for_every_product(self):
        for slug in run.PRODUCTS:
            with self.subTest(slug=slug):
                self.product = slug
                preview = self.call("studio")["current"]
                self.check_spans(preview["spans"])
                # Evidence and check nodes attach to rank and policy spans respectively.
                kinds = {span["kind"] for span in preview["spans"]}
                self.assertTrue({"rank", "policy", "parser"} <= kinds)
                self.assertTrue(preview["checks"])
                for check in preview["checks"]:
                    self.assertTrue(check["name"] and check["value"])
                    self.assertIn(check["level"], {"ok", "warn", "info"})
                self.assertEqual([step["id"] for step in preview["trace"]],
                                 [span["id"] for span in preview["spans"]])
                self.assertTrue(preview["sources"])
                for source in preview["sources"]:
                    self.assertTrue(source["id"] and source["title"] and source["text"])
                    self.assertGreaterEqual(source["score"], 0)
                self.assertTrue(preview["citations"])
                self.assertTrue(all(1 <= n <= len(preview["sources"]) for n in preview["citations"]))
                decision = preview["decision"]
                nodes = {node["name"]: node for node in decision["nodes"]}
                self.assertEqual(len(nodes), len(decision["nodes"]))
                self.assertTrue(nodes[decision["cursor"]]["wait"])
                for node in nodes.values():
                    self.assertTrue(set(node["exits"]) <= nodes.keys())
                self.assertTrue(decision["trace"])
                for step in decision["trace"]:
                    self.assertIn(step["next"], nodes[step["node"]]["exits"])
                self.assertEqual(decision["trace"][-1]["next"], decision["cursor"])

    def test_catalog_and_preview_are_scoped_and_read_only(self):
        self.assertEqual(set(self.catalog["products"]), set(run.PRODUCTS))
        self.assertEqual(self.catalog["model"], "")
        self.assertIs(self.catalog["defaults"]["model"], False)
        for slug, product in run.PRODUCTS.items():
            with self.subTest(slug=slug):
                self.product = slug
                item = self.catalog["products"][slug]
                self.assertEqual(item["name"], product.NAME)
                self.assertEqual(item["examples"], studio.EXAMPLES[slug])
                original = self.call("state")
                snapshot = self.call("studio")
                current = snapshot["current"]
                self.assertEqual(current["origin"], "Preview")
                self.assertIsNone(current["id"])
                self.assertEqual(current["question"], item["examples"][0])
                self.assertEqual(current["product"], slug)
                self.assertEqual(current["version"], 0)
                self.assertEqual(current["decision"], original["flow"])
                self.assertEqual(current["checks"], original["checks"])
                self.assertEqual(current["event"], [])
                self.assertEqual(current["config"], self.catalog["defaults"])
                self.assertEqual(current["status"], "answered")
                self.assertTrue(current["sources"])
                self.assertEqual(self.call("studio")["runs"], [])
                self.assertEqual(self.call("state"), original)

    def test_decisions_fork_old_evidence_without_rewinding_live_case(self):
        for slug in run.PRODUCTS:
            with self.subTest(slug=slug):
                self.product = slug
                action, data = CHANGES[slug]
                question = studio.EXAMPLES[slug][0]
                changed = self.call("action", dict(version=0, action=action, data=data))
                first = self.call("studio")
                self.assertEqual(len(first["runs"]), 1)
                saved = first["runs"][0]
                self.assertRegex(saved["id"], "^[a-f0-9]{24}$")
                self.assertEqual((saved["origin"], saved["version"]), ("Decision", 1))
                parent = self.call("runs/" + saved["id"])
                self.assertEqual(parent["decision"], changed["flow"])
                self.assertEqual(parent["event"], changed["history"][-1:])
                self.assertEqual(parent["checks"], changed["checks"])
                self.assertEqual(first["current"]["answer"], parent["answer"])
                self.call("action", dict(version=0, action=action, data=data), 409)
                self.assertEqual(self.call("studio")["runs"], first["runs"])
                latest = self.call("action", dict(version=1, action="__reset__"))
                self.assertNotEqual(changed["state"], latest["state"])
                fork = self.call("run", dict(question=question, fork=parent["id"],
                                             config={"template": "Review {facts}\n{evidence}"}))
                self.assertNotEqual(fork["id"], parent["id"])
                self.assertEqual(fork["fork"], parent["id"])
                self.assertEqual(fork["origin"], "Fork")
                self.assertEqual(fork["answer"], "Review " + parent["answer"].replace("\n\n", "\n", 1))
                for key in ("version", "checks", "decision", "event", "sources"):
                    self.assertEqual(fork[key], parent[key], key)
                self.assertEqual(self.call("runs/" + parent["id"]), parent)
                self.assertEqual(self.call("runs/" + fork["id"]), fork)
                final = self.call("studio")
                self.assertEqual(final["current"]["version"], 2)
                self.assertEqual(final["current"]["checks"], latest["checks"])
                self.assertEqual([(r["origin"],r["version"]) for r in final["runs"]],
                                 [("Fork",1), ("Decision",2), ("Decision",1)])
                self.assertEqual(self.call("state"), latest)

    def test_decision_log_excludes_experiments_and_preserves_revision_links(self):
        self.assertEqual(self.call("studio")["decisions"], [])
        first=self.call("action", {"version":0,"action":"__reset__"})
        saved=self.call("studio")["runs"][0]
        self.call("run", {"question":self.question,"fork":saved["id"]})
        self.call("ask", {"question":self.question})
        self.call("action", {"version":1,"action":"__reset__"})
        log=self.call("studio")["decisions"]
        self.assertEqual([entry["version"] for entry in log],[2,1])
        self.assertEqual(log[1]["summary"],first["history"][-1]["summary"])
        self.assertEqual(log[1]["id"],saved["id"])
        for event in log:
            snapshot=self.call("runs/"+event["id"])
            self.assertEqual(snapshot["version"],event["version"])
            self.assertEqual(snapshot["origin"],"Decision")
        self.cookie=""
        self.assertEqual(self.call("studio")["decisions"],[])

    def test_notes_templates_and_trace_are_saved_but_not_installed(self):
        original = self.call("state")
        question = "zinnia491"
        config = dict(note="zinnia491 short test note.\nzinnia491 second result.",
                      template="Sources\n{evidence}\nCase\n{facts}",
                      passages=2, limit=2, minimum=1, expand=False, rerank=False)
        result = self.call("run", dict(question=question, config=config))
        self.assertEqual(result["config"], self.catalog["defaults"] | config)
        self.assertEqual(result["origin"], "Studio")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"], [1, 2])
        self.assertEqual({s["id"] for s in result["sources"]}, {"NOTE-1", "NOTE-2"})
        self.assertTrue(result["answer"].startswith("Sources\n"))
        self.assertIn("[2]\nCase\n", result["answer"])
        self.assertEqual(result["version"], 0)
        self.assertGreaterEqual(result["duration"], 0)
        self.assertEqual([step["id"] for step in result["trace"]], [s["id"] for s in result["spans"]])
        seen = set()
        for span in result["spans"]:
            self.assertNotIn(span["id"], seen)
            self.assertTrue(set(span["parents"]) <= seen)
            self.assertGreaterEqual(span["ms"], 0)
            seen.add(span["id"])
        self.assertTrue({"search","rank","record","policy","route","prompt","parser"} <=
                        {s["kind"] for s in result["spans"]})
        self.assertEqual(result, self.call("runs/" + result["id"]))
        fresh = self.call("ask", {"question": question})
        self.assertEqual(fresh["origin"], "Ask")
        self.assertEqual(fresh["status"], "abstained")
        self.assertEqual(fresh["sources"], [])
        self.assertEqual(fresh["citations"], [])
        self.assertNotIn("prompt", [s["kind"] for s in fresh["spans"]])
        self.assertEqual(fresh["config"], self.catalog["defaults"])
        self.assertEqual([r["id"] for r in self.call("studio")["runs"]], [fresh["id"], result["id"]])
        self.assertEqual(self.call("state"), original)

    def test_literal_brackets_in_excerpts_do_not_create_citations(self):
        note = "zinnia491 shipment [42] references lot [2]."
        answer = self.call("run", dict(question="zinnia491", config={"note":note}))
        self.assertEqual(answer["sources"][0]["text"], note)
        self.assertIn(note+" [1]", answer["answer"])
        self.assertEqual(answer["citations"], [1])

    @unittest.skipUnless("bidforge" in run.PRODUCTS, "Requires BidForge")
    def test_bracketed_bid_obligation_survives_decision_journal(self):
        self.product = "bidforge"
        clause = "Vendor must guarantee four-hour service at all hotels under clause [42]."
        changed = self.call("action", dict(version=0, action="import", data={"text":clause}))
        self.assertEqual(changed["version"], 1)
        self.assertEqual(self.call("state"), changed)
        saved = self.call("studio")["runs"][0]
        journal = self.call("runs/"+saved["id"])
        self.assertIn("[42]",journal["answer"])
        self.assertEqual(journal["citations"],[1, 2, 3])
        self.assertEqual(journal["evidence"]["cited"], journal["evidence"]["offered"])

    def test_score_threshold_and_source_limit(self):
        body = {"question": "zinnia491", "config": dict(note="zinnia491\nzinnia491", limit=1)}
        saved = self.call("run", body)
        self.assertEqual(len(saved["sources"]), 1)
        body["config"]["minimum"] = 100
        filtered = self.call("run", body)
        self.assertEqual(filtered["status"], "abstained")
        self.assertIn("stop", [s["kind"] for s in filtered["spans"]])
        self.assertEqual(self.call("runs/" + saved["id"]), saved)

    def test_filters_are_applied_in_user_order_and_stored_before_ranking(self):
        filters = ["Exact terms", "Remove duplicates", "Prefer trial notes", "Best match only"]
        self.assertEqual(set(self.catalog["filters"]), set(filters + ["Official records only"]))
        config = dict(note="zinnia491 sample.\nzinnia491 SAMPLE!\nzinnia491 test.",
                      filters=filters, expand=False)
        result = self.call("run", dict(question="zinnia491", config=config))
        self.assertEqual(result["config"]["filters"],filters)
        transforms = [s for s in result["spans"] if s["kind"]=="filter"]
        self.assertEqual([s["name"] for s in transforms], filters)
        self.assertEqual([len(s["outputs"]["matches"]) for s in transforms], [3, 2, 2, 1])
        for before, after in zip(transforms,transforms[1:]):
            self.assertEqual(before["outputs"],after["inputs"])
        rank = next(s for s in result["spans"] if s["kind"]=="rank")
        self.assertEqual(rank["inputs"],transforms[-1]["outputs"])
        prefer = transforms[2]
        self.assertAlmostEqual(prefer["outputs"]["matches"][0]["weight"],
                               2 * prefer["inputs"]["matches"][0]["weight"])
        self.assertEqual(len(result["sources"]),1)
        config["filters"]=["Official records only"]
        fork=self.call("run",dict(question="zinnia491", fork=result["id"], config=config))
        self.assertEqual(fork["status"],"abstained")
        self.assertEqual(self.call("runs/"+result["id"]),result)

    def test_other_sessions_and_products_cannot_see_load_or_fork_a_run(self):
        owner = self.cookie
        primary = self.product
        first = self.call("run", {"question": self.question})
        self.cookie = ""
        self.assertEqual(self.call("studio")["runs"], [])
        self.assertNotEqual(owner, self.cookie)
        self.call("runs/" + first["id"], status=422)
        self.call("run", {"question": self.question, "fork": first["id"]}, 422)
        self.assertEqual(self.call("studio")["runs"], [])
        other = self.call("run", {"question": self.question})
        self.cookie = owner
        for slug in set(run.PRODUCTS) - {primary}:
            with self.subTest(product=slug):
                self.product = slug
                self.assertEqual(self.call("studio")["runs"], [])
                self.call("runs/" + first["id"], status=422)
                self.call("run", {"question": self.question, "fork": first["id"]}, 422)
                self.assertEqual(self.call("studio")["runs"], [])
        self.product = primary
        self.call("runs/" + other["id"], status=422)
        self.assertEqual([r["id"] for r in self.call("studio")["runs"]], [first["id"]])

    def test_invalid_requests_never_change_journal_or_case(self):
        state = self.call("state")
        self.call("/absent/api/studio", status=404)
        self.call("run", {}, 422)
        for value in (False, 45, " ", "x" * 321):
            self.call("run", {"question": value}, 422)
        for config in ([], {"unknown": 1}, {"limit": False}, {"limit": 0}, {"minimum": 101},
                       {"expand": 1}, {"rerank": "yes"}, {"model": 1}, {"passages": 4},
                       {"filters": "Exact terms"}, {"filters": ["unknown"]},
                       {"filters": ["Exact terms"]*5}, {"filters": [False]},
                       {"note": "x"*6001}, {"template": "{facts}"}, {"template": "{evidence}"},
                       {"template": "{facts} {evidence} {unknown}"},
                       {"template": "{facts!r} {evidence}"}, {"template": "{facts} {evidence} [9]"}):
            with self.subTest(setting=list(config)[:1]):
                self.call("run", dict(question=self.question, config=config), 422)
        disabled = self.call("run", dict(question=self.question, config={"model": True}), 422)
        self.assertIn("disabled", disabled["detail"].lower())
        self.assertEqual(self.call("studio")["runs"], [])
        self.assertEqual(self.call("state"), state)

    def test_unknown_and_malformed_references(self):
        saved = self.call("run", {"question": self.question})
        for ref in ("invalid", "0"*24, "other/"+saved["id"]):
            self.call("runs/" + ref, status=422)
        for ref in (False, "", 0, [], "invalid", "0"*24):
            with self.subTest(fork=ref):
                self.call("run", dict(question=self.question, fork=ref), 422)
        self.assertEqual([r["id"] for r in self.call("studio")["runs"]], [saved["id"]])

    def test_decision_and_run_save_are_one_transaction(self):
        original = self.call("state")
        with patch.object(studio, "execute", side_effect=ValueError("Simulated journal failure")):
            self.call("action", {"version":0, "action":"__reset__"}, 422)
        self.assertEqual(self.call("state"), original)
        self.assertEqual(self.call("studio")["runs"], [])

    def test_saved_case_keeps_latest_event_and_recent_history_is_bounded(self):
        case = self.call("state")
        case["history"] = [{"action":"earlier"}, {"action":"current"}]
        with workspace() as database:
            with storage.connect(database) as db:
                self.assertEqual(studio.recent(db, "sample", self.product), [])
            with storage.connect(database) as db:
                first = studio.execute(db, "sample", self.product, case, {}, "Decision")
                for _ in range(60):
                    last = studio.execute(db, "sample", self.product, case, {}, "Decision")
                recent = studio.recent(db, "sample", self.product)
                self.assertEqual(len(recent), 60)
                self.assertEqual(recent[0]["id"], last["id"])
                self.assertNotIn(first["id"], [row["id"] for row in recent])
                archived = studio.load(db, "sample", self.product, first["id"])
                self.assertEqual(archived["run"], first)
                self.assertEqual(archived["case"]["history"], [{"action":"current"}])
                self.assertEqual(case["history"][0]["action"], "earlier")


if __name__ == "__main__":
    unittest.main()
