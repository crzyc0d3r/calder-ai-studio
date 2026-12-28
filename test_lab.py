"""Integration checks for the local Calder workbench and installed products."""
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from calder.lab import Workbench

# The standalone framework distribution can run the Atlas tests without the apps.
WITH_APPS = Path(__file__).with_name("lab_bridge.py").is_file()
if WITH_APPS:
    import run


class AtlasWorkbenchTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"CALDER_MODEL": ""}))
        self.database = Path(directory) / "atlas.sqlite3"
        self.bench = Workbench(self.database)

    def call(self, action, **data):
        return self.bench.open("owner", "atlas", dict(action=action, **data))

    def test_preview_and_benchmark_are_read_only(self):
        self.assertFalse(self.bench.catalog()["integrated"])
        preview = self.call("preview")
        self.assertIsNone(preview["id"])
        self.assertEqual(preview["runs"], [])
        self.assertEqual(preview["memory"], [])
        metrics = self.call("benchmark", limit=2)
        self.assertEqual(metrics["questions"], len(preview["examples"]))
        self.assertEqual({m["mode"] for m in metrics["methods"]}, {"lexical", "dense", "hybrid", "graph"})
        for method in metrics["methods"]:
            self.assertEqual(len(method["rows"]), metrics["questions"])
            self.assertGreaterEqual(method["recall"], 0)
            self.assertLessEqual(method["mrr"], 1)
            self.assertGreaterEqual(method["p95"], 0)
        again = self.call("preview")
        self.assertEqual((again["runs"], again["memory"]), ([], []))

    def test_resume_after_reopen_and_fork_uses_the_original_sources(self):
        supplement = ("Skybridge memo\nThe Skybridge courier uses Bay 28.\n---\n"
                      "Access plan\nThe loading entrance opens on Friday.")
        first = self.call("step", question="Which bay does the Skybridge courier use?",
                          supplement=supplement, config={"mode":"lexical"})
        self.assertEqual(first["result"]["status"], "running")
        self.assertEqual(len(first["result"]["events"]), 1)
        self.assertEqual(first["counts"]["episodic"], 0)
        self.bench = Workbench(self.database)
        second = self.call("step", parent=first["id"])
        self.assertEqual(len(second["result"]["events"]), 2)
        saved = self.call("run", parent=second["id"])
        self.assertEqual(saved["result"]["status"], "answered")
        self.assertTrue(saved["result"]["audit"]["passed"])
        self.assertEqual(saved["result"]["hits"][0]["id"], "trial-1")
        self.assertIn("Bay 28", saved["result"]["answer"])
        self.assertEqual(saved["result"]["events"][:2], second["result"]["events"])
        self.assertEqual(saved["counts"]["episodic"], 1)
        self.assertIn(saved["id"], saved["memory"][0]["source"])
        self.assertNotIn("remaining", saved["result"])
        self.assertNotIn("memories", saved["result"])
        with self.assertRaises(ValueError):
            self.call("run", parent=saved["id"])
        fork = self.call("fork", parent=saved["id"], question="Which day is the loading entrance open?",
                         config={"mode":"hybrid"}, supplement="Changed\nNewer source")
        self.assertEqual(fork["docs"], first["docs"])
        self.assertEqual(fork["supplement"], supplement)
        self.assertNotEqual(fork["id"], saved["id"])
        self.assertEqual(fork["result"]["method"], "hybrid")
        self.assertIn("Friday", fork["result"]["answer"])
        self.assertEqual(fork["counts"]["episodic"], 1)
        loaded = self.call("load", parent=first["id"])
        self.assertEqual(loaded["result"], first["result"])
        self.assertEqual(loaded["memory"], saved["memory"])
        lineage = {item["id"]: item["parent"] for item in loaded["runs"]}
        self.assertEqual(lineage, {first["id"]: None, second["id"]: first["id"],
                                   saved["id"]: second["id"], fork["id"]: saved["id"]})
        self.assertEqual(self.call("preview")["docs"], first["docs"][:-2])

    def test_fork_inherits_saved_question_and_config_and_preview_rejects_a_parent(self):
        original = self.call("run", question="How much does a courier upgrade cost?",
                             config={"mode":"lexical", "limit":2, "order":["search"]})
        parent = original["id"]
        with self.assertRaises(ValueError):
            self.call("preview", parent=parent)
        fork = self.call("fork", parent=parent)
        for key in ("question", "config", "answer", "status"):
            self.assertEqual(fork["result"][key], original["result"][key])
        self.assertEqual(len(fork["runs"]), 2)
        self.assertEqual(fork["counts"]["episodic"], 1)

    def test_notes_can_guide_retrieval_but_cannot_substitute_for_evidence(self):
        note = self.call("remember", kind="procedural", text="Projector freight search=lexical")
        checkpoint = self.call("step", question="Projector freight")
        self.call("retire", id=note["memory"][0]["id"])
        done = self.call("run", parent=checkpoint["id"])
        self.assertEqual(done["result"]["method"], "lexical")
        self.assertEqual(done["counts"]["procedural"], 0)
        self.call("remember", kind="semantic", text="Zephyrox resides at Pier 99.")
        rejected = self.call("run", question="Zephyrox")
        self.assertEqual(rejected["result"]["status"], "abstained")
        self.assertEqual(rejected["result"]["sources"], [])
        self.assertTrue(rejected["result"]["recall"])
        self.assertEqual(rejected["counts"]["episodic"], 2)
        self.assertEqual(self.call("recall", query="Zephyrox")["counts"]["episodic"], 2)

    def test_repeated_runs_do_not_displace_a_matching_procedure(self):
        self.call("remember",kind="procedural",text="For freight use search=lexical")
        for _ in range(7):
            saved=self.call("run",question="When does standard freight leave?")
            self.assertEqual(saved["result"]["method"],"lexical")
            self.assertLessEqual(len(saved["result"]["recall"]),5)

    def test_audit_checks_saved_evidence_and_refuses_fabricated_claims(self):
        saved = self.call("run", question="Who signs the handover?", config={"mode":"lexical"})
        parent = saved["id"]
        self.assertTrue(self.call("audit", parent=parent, claim=saved["result"]["answer"])["passed"])
        for claim in ("A charge of $98765432 is due [1]", "Atlas Museum [999]", "Uncited statement"):
            with self.subTest(claim=claim):
                result = self.call("audit", parent=parent, claim=claim)
                self.assertFalse(result["passed"])
                self.assertTrue(result["claims"][0]["issues"])
        self.assertEqual(self.call("load", parent=parent)["runs"], saved["runs"])

    def test_invalid_requests_leave_no_saved_runs(self):
        for action, data in (
            ("audit", {"claim": "Unlinked"}), ("load", {}), ("fork", {}),
            ("run", {"question": " "}), ("run", {"config": {"model": True}}),
            ("run", {"config": {"order": ["graph", "search"]}}),
            ("run", {"supplement": "x"*10001}), ("run", {"supplement": "\n---\n".join(["memo"]*9)}),
            ("benchmark", {"examples": [{"question": "Check stock?", "expected": ["missing"]}]}),
            ("unknown", {}),
        ):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.call(action, **data)
        self.assertEqual(self.call("preview")["runs"], [])


@unittest.skipUnless(WITH_APPS, "The standalone framework has no product adapter")
class LabHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not run.PRODUCTS:
            raise unittest.SkipTest("No product installed")
        directory = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(patch.object(run, "DB", Path(directory) / "lab.sqlite3"))
        cls.enterClassContext(patch.dict(os.environ, {"CALDER_MODEL": ""}))
        server = cls.enterClassContext(ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace))
        if server.server_port == 48850:
            server = cls.enterClassContext(ThreadingHTTPServer(("127.0.0.1", 0), run.Workspace))
        cls.address = server.server_address
        thread = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.cookie = ""
        self.catalog = self.http("/lab/api/catalog")
        self.project = next(iter(run.PRODUCTS))

    def http(self, path, body=None, expected=200, **headers):
        if self.cookie:
            headers.setdefault("Cookie", self.cookie)
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        with closing(HTTPConnection(*self.address, timeout=10)) as client:
            client.request("GET" if body is None else "POST", path, body, headers)
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(response.status, expected, (path, raw[:250]))
            if not self.cookie:
                session = SimpleCookie(response.getheader("Set-Cookie"))["calder_session"]
                self.assertTrue(session["httponly"])
                self.assertEqual(session["samesite"].lower(), "strict")
                self.cookie = f"{session.key}={session.value}"
            data = json.loads(raw)
            if expected != 200:
                self.assertTrue(data["detail"])
            return data

    def session(self, action, expected=200, **kwargs):
        body = {"project": self.project, "action": action, **kwargs}
        return self.http("/lab/api/session", body, expected)

    def test_chain_and_agent_surfaces_share_records_across_installed_products(self):
        self.assertEqual(set(self.catalog["chain"]["products"]),set(run.PRODUCTS))
        for slug in run.PRODUCTS:
            with self.subTest(product=slug):
                self.project=slug
                def chain(action,**values):
                    return self.http("/lab/api/chain",dict(project=slug,action=action,**values))
                initial=self.http(f"/{slug}/api/state")
                preview=chain("preview")["current"]
                self.assertIsNone(preview["id"])
                self.assertEqual(preview["decision"],initial["flow"])
                self.assertTrue(any(s["calls"] for s in preview["spans"]))
                saved=self.http(f"/{slug}/api/run",dict(question=preview["question"],
                    config={"note":"An independent trial note."}))
                self.assertEqual(chain("load",id=saved["id"]),saved)
                agent=chain("agents",id=saved["id"])
                self.assertEqual(agent["result"]["question"],saved["question"])
                self.assertEqual(agent["docs"][-1]["text"],"An independent trial note.")
                replay=chain("preview",agent=agent["id"])["current"]
                self.assertEqual(replay["agent_parent"],agent["id"])
                self.assertEqual(replay["question"],saved["question"])
                self.assertEqual(replay["version"],initial["version"])
                self.assertEqual(self.http(f"/{slug}/api/state")["state"],initial["state"])

    def test_catalog_and_read_only_end_to_end_across_installed_products(self):
        self.assertTrue(self.catalog["integrated"])
        self.assertEqual(set(self.catalog["projects"]), set(run.PRODUCTS))
        self.assertIn("search", self.catalog["roles"])
        for slug, product in run.PRODUCTS.items():
            with self.subTest(product=slug):
                self.project = slug
                self.assertEqual(self.catalog["projects"][slug]["name"], product.NAME)
                path = f"/{slug}/api/state"
                original = self.http(path)
                overview = self.session("preview")
                self.assertEqual(overview["version"], original["version"])
                self.assertEqual(overview["index"]["documents"], len(overview["docs"]))
                self.assertEqual(overview["knowledge"]["nodes"], len(overview["graph"]["nodes"]))
                paused = self.session("step")
                self.assertEqual(paused["result"]["status"], "running")
                final = self.session("run", parent=paused["id"])
                self.assertEqual(final["result"]["status"], "answered")
                self.assertEqual(final["trace"]["result"], final["result"]["answer"])
                self.assertEqual(len(final["trace"]["spans"]), len(final["result"]["events"]))
                self.assertEqual(final["counts"]["episodic"], 1)
                self.assertEqual(final["result"]["sources"][0]["id"], "case:live")
                self.assertEqual(self.session("load", parent=paused["id"])["result"], paused["result"])
                metrics = self.session("benchmark", parent=final["id"])
                self.assertEqual(len(metrics["methods"]), 4)
                self.assertEqual(metrics["questions"], len(overview["examples"]))
                self.assertEqual(self.http(path), original)
                self.assertEqual(self.http(f"/{slug}/api/studio")["runs"], [])

    def test_evaluation_http_for_every_product_uses_the_real_case_and_keeps_runs_isolated(self):
        def call(action, **values):
            return self.http("/lab/api/evaluate",dict(project=self.project,action="eval_"+action,**values))
        for slug in run.PRODUCTS:
            with self.subTest(slug=slug):
                self.project=slug
                source={"full":True,"seed":29,"count":10}
                item=call("prepare",source=source)
                self.assertGreater(len(item["cases"]),3)
                self.assertEqual(call("index")["suites"],[])
                if slug=="revenueguard":
                    self.assertIn("WO-812",[d["id"] for d in item["snapshot"]["docs"]])
                suite=call("save",source=source,fingerprint=item["fingerprint"],cases=item["cases"])
                result=call("run",suite=suite["id"],config={"limit":2})
                self.assertEqual(len(result["methods"]),4)
                self.assertEqual(call("report",id=result["id"]),result)
                preview=self.session("preview")
                self.assertEqual(preview["runs"],[])
                self.assertEqual(preview["memory"],[])
                self.assertEqual(len(call("index")["runs"]),1)
                self.assertEqual(self.http(f"/{slug}/api/state")["version"],0)

    def test_file_transport_and_invalid_flags(self):
        endpoint="/lab/api/evaluate"
        payload=dict(project=self.project,action="eval_prepare",source={"include":"false"})
        self.http(endpoint,payload,422)
        self.http(endpoint,dict(project=self.project,action="run"),422)
        self.http("/lab/api/extract",b"Test record.",403,Origin="https://foreign.invalid")
        self.assertEqual(self.http("/lab/api/extract",b"Test record.")["text"],"Test record.")
        self.http("/lab/api/extract",b"Bad\x00file",422)

    def test_development_questions_prevent_the_original_semantic_regression(self):
        if "revenueguard" not in run.PRODUCTS:
            self.skipTest("Requires RevenueGuard")
        from calder.runtime import Team
        team=Team(run.PRODUCTS["revenueguard"].DOCS)
        examples=[
            ("Which document would let us drop the setup charge at property twelve?","W12"),
            ("Who has to sign off when we withdraw a customer's confirmation of completed work?","RC-1"),
            ("Can a customer pay only part of what they owe?","CASH"),
            ("How should previously authorized credits affect the amount still owed?","FIN")]
        for mode in ("dense","hybrid","graph","auto"):
            for question,expected in examples:
                with self.subTest(method=mode,question=question):
                    state=team.run(question,{"mode":mode,"limit":1})
                    self.assertEqual([h["id"] for h in state["hits"]],[expected])
            result=team.run("What interest rate do we charge on overdue invoices?",{"mode":mode})
            self.assertEqual(result["status"],"abstained")

    def test_forks_keep_the_saved_revision_after_a_live_change(self):
        action, data = {
            "bidforge": ("partner", {"id":"4.2", "signed":True}),
            "fieldsense": ("scan", {"serial":"CC-07-2271"}),
            "invoiceiq": ("receipt", {"qty":1}),
            "revenueguard": ("waiver", {}),
            "supplypilot": ("allocate", {}),
        }[self.project]
        original = self.session("run")
        live = self.http(f"/{self.project}/api/action", {"action": action, "data": data, "version": 0})
        self.assertEqual(live["version"], 1)
        fork = self.session("fork", parent=original["id"], config={"mode":"lexical"})
        self.assertEqual(fork["version"], 0)
        self.assertEqual(fork["docs"], original["docs"])
        self.assertEqual(fork["result"]["facts"], original["result"]["facts"])
        self.assertEqual(self.session("preview")["version"], 1)
        self.assertEqual(self.http(f"/{self.project}/api/state"), live)

    def test_browser_and_project_scopes_protect_memories_and_runs(self):
        note = self.session("remember", kind="semantic", text="Iridium depot inventory", key="stock")
        note_id = note["memory"][0]["id"]
        key = self.session("run")["id"]
        original = self.cookie
        self.cookie = ""
        self.http("/lab/api/catalog")
        self.assertNotEqual(original, self.cookie)
        self.assertEqual(self.session("recall", query="Iridium")["memory"], [])
        self.session("load", 422, parent=key)
        self.session("retire", 422, id=note_id)
        self.cookie = original
        for other in set(run.PRODUCTS) - {self.project}:
            self.assertEqual(self.session("recall", project=other, query="Iridium")["memory"], [])
            self.session("load", 422, project=other, parent=key)
            self.session("retire", 422, project=other, id=note_id)
        self.assertEqual(self.session("recall", query="Iridium")["memory"][0]["id"], note_id)
        self.assertEqual(self.session("retire", id=note_id)["counts"]["semantic"], 0)
        self.session("retire", 422, id=note_id)
        self.assertEqual(self.session("load", parent=key)["counts"]["episodic"], 1)

    def test_transport_and_validation_errors_cannot_write_an_experiment(self):
        path = "/lab/api/session"
        body = {"project": self.project, "action": "run"}
        self.http("/lab/api/catalog", expected=403, Host="foreign.invalid")
        self.http(path, body, 403, Origin="https://foreign.invalid")
        self.http(path, body, 415, **{"Content-Type":"text/plain"})
        self.http(path, [], 422)
        self.http(path, b"{", 422, **{"Content-Type":"application/json"})
        self.http(path, b"x"*120001, 413, **{"Content-Type":"application/json"})
        self.http("/lab/api/catalog", body, 404)
        self.http("/lab/../run.py", expected=404)
        self.session("run", 422, project="unavailable")
        self.session("load", 422, parent="not a run")
        self.session("run", 422, config={"mode":"unknown"})
        self.session("remember", 422, kind="other", text="Bad memory kind")
        self.assertEqual(self.session("preview")["runs"], [])


if __name__ == "__main__":
    unittest.main()
