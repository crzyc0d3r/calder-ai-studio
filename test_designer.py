"""Designer integration tests against the standalone Atlas case. Model calls are local fixtures."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch

from calder import storage
from calder.testing import workspace
from calder import designer, operations, providers, supervisor
from calder.lab import DEMO, Workbench, sample
from calder.memory import Memory


QUESTION = "How many Lumiere projectors does Harbor Depot have ready?"
FACT = "Harbor Depot has eight Lumiere projectors ready."
PROFILE = dict(id="test", label="Test", provider="Fixture", model="fixture",
               base_url="http://127.0.0.1:1234/v1", input_per_million=2, output_per_million=5)


class Completion(BytesIO):
    """Only replace the transport, retaining the provider parser and usage accounting."""

    status = 200

    def __init__(self, answer):
        message = dict(role="assistant", content=json.dumps(answer))
        packet = dict(choices=[dict(message=message, finish_reason="stop")],
                      usage=dict(prompt_tokens=10, completion_tokens=4, total_tokens=14))
        super().__init__(json.dumps(packet).encode())

    def getheader(self, key, default):
        return "application/json" if key == "Content-Type" else default


class DesignerFixture(unittest.TestCase):
    def setUp(self):
        self.lab = Workbench(self.enterContext(workspace()), {"atlas": DEMO, "second": DEMO})
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="", CALDER_OLLAMA_MODEL="",
                                     CALDER_EMBED_MODEL="", CALDER_PROVIDERS_JSON="[]"))
        self.events = []

    def call(self, action, *, owner="default", project="atlas", **data):
        with operations.bind(owner):
            return designer.handle(self.lab, owner, dict(data, action=action, project=project), self.events.append)

    def execute(self, spec=None, *, question=QUESTION, **kwargs):
        kwargs.setdefault("profile_revision", providers.revision())
        return self.call("execute", spec={} if spec is None else spec, question=question, **kwargs)

    def note(self, text, kind="semantic", source="DEPOT", key=None, owner="default"):
        with storage.connect(self.lab.database) as db:
            return Memory(db, owner, "atlas").remember(kind, text, source=source, key=key)


class DesignerWorkflowTests(DesignerFixture):
    def test_real_branches_stream_handoffs_and_finish_with_verified_citations(self):
        catalog = self.call("index")
        self.assertFalse(catalog["runs"])
        spec = catalog["defaults"]
        original = deepcopy(spec)
        result = self.execute(spec)
        self.assertEqual(spec, original)
        self.assertEqual(result["status"], "answered")
        self.assertIn("DEPOT", result["cited"])
        self.assertIn(FACT, result["answer"])
        self.assertEqual(result["usage"]["calls"], 0)
        self.assertIsNone(supervisor.current_budget.get())
        outputs = result["outputs"]
        self.assertEqual(outputs["facts"]["revision"], 1)
        self.assertTrue(outputs["check"]["reviews"][-1]["review"]["passed"])
        self.assertEqual(outputs["links"]["method"], "graph")
        self.assertIn("DEPOT", outputs["merge"]["ranked"])
        self.assertEqual({row["agent"] for row in outputs["merge"]["proposals"]} & {"find", "links"},
                         {"find", "links"})
        self.assertEqual([e["message"] for e in self.events if e["type"] == "message"], result["messages"])
        for kind in ("node_start", "node_end"):
            self.assertCountEqual([e["id"] for e in self.events if e["type"] == kind], list(outputs))
        edges = {(node["id"], p) for node in spec["nodes"] for p in node["after"]}
        self.assertEqual({(m["recipient"], m["sender"]) for m in result["messages"] if m["kind"] == "handoff"}, edges)
        self.assertEqual(self.call("load", id=result["id"]), json.loads(json.dumps(result)))

    def test_graph_only_workflow_uses_selected_retrieval_models_for_seeds(self):
        spec = deepcopy(supervisor.DEFAULT)
        spec["evidence"].update(hyde=True, neural=True, cross_encoder=True)
        spec["nodes"] = [n for n in spec["nodes"] if n["kind"] not in ("search", "record", "recall")]
        for node in spec["nodes"]:
            if node["kind"] == "reconcile":
                node["after"] = ["links"]
        caps = dict(neural="fixture", cross_encoder="nomic-pairs", hyde="writer")
        with patch("calder.neural.hypothesis", return_value="Lumiere projector count") as hint, \
             patch("calder.evidence.capabilities", return_value=caps), \
             patch("calder.evidence.embed", side_effect=lambda texts: [[1., 0.] for _ in texts]):
            result = self.execute(spec)
        hint.assert_called_once()
        graph = result["outputs"]["links"]
        self.assertEqual(graph["trace"]["channels"], ["hybrid", "fixture", "nomic-pairs", "graph"])
        self.assertEqual(graph["trace"]["hypothetical"], "Lumiere projector count")
        self.assertIn("DEPOT", [hit["id"] for hit in graph["hits"]])

    def test_minimal_custom_graph_orders_by_dependencies_and_excludes_case_facts(self):
        spec = deepcopy(supervisor.DEFAULT)
        spec["nodes"] = [n for n in reversed(spec["nodes"]) if n["kind"] not in ("recall", "record", "graph")]
        for node in spec["nodes"]:
            if node["id"] == "find":
                node.update(after=["plan"], method="lexical", label="Lookup")
            if node["id"] == "merge":
                node["after"] = ["find"]
        result = self.execute(spec)
        self.assertEqual(result["status"], "answered")
        self.assertEqual([e["id"] for e in result["events"]], ["plan", "find", "merge", "draft", "check"])
        self.assertEqual(result["outputs"]["find"]["method"], "lexical")
        self.assertNotIn("case:live", [s["id"] for s in result["sources"]])
        self.assertIn("DEPOT", result["cited"])

    def test_save_versions_and_reject_invalid_specifications_without_partial_writes(self):
        self.call("save", spec=dict(name="First"))
        self.call("save", spec=dict(name="Second", limit=2))
        versions = self.call("index")["versions"]
        self.assertCountEqual([v["name"] for v in versions], ["First", "Second"])
        self.assertEqual(len({v["id"] for v in versions}), 2)
        for spec in (None, [], {"script": "x"}, {"limit": True}, {"limit": 0}, {"name": " "},
                     {"temperature": float("nan")}, {"prompt": "x"*1601}, {"hops": 4}, {"minimum": -1},
                     {"models": {"viewer": "test"}}, {"models": {"writer": []}}, {"limits": {"calls": 21}},
                     {"limits": {"steps": 10**400}}, {"limits": {"seconds": 0}}, {"limits": {"dollars": -1}},
                     {"evidence": {"neural": 1}}, {"evidence": {"advanced": False, "neural": True}},
                     {"evidence": {"budget": 255}}, {"nodes": []}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.call("save", spec=spec)
        self.assertEqual(self.call("index")["versions"], versions)

    def test_graph_rejects_cycles_orphans_invalid_edges_and_unregistered_tools(self):
        for uid, change in (
            ("archive", {"after": ["find"]}), ("archive", {"after": []}),
            ("find", {"method": "invalid"}), ("find", {"after": ["plan", "plan"]}),
            ("find", {"after": ["absent"]}), ("find", {"kind": "unregistered"}),
            ("find", {"id": "links"}), ("find", {"kind": "plan"}),
            ("find", {"id": "bad!id"}), ("find", {"x": -1}),
            ("find", {"label": "a"*51}), ("find", {"after": [[]]}),
            ("merge", {"after": ["facts", "links"]}), ("draft", {"after": ["find"]}),
            ("check", {"after": ["merge"]}), ("plan", {"after": ["check"]}),
        ):
            spec = deepcopy(supervisor.DEFAULT)
            next(n for n in spec["nodes"] if n["id"] == uid).update(change)
            with self.subTest(uid=uid, change=change), self.assertRaises(ValueError):
                self.execute(spec)
        self.assertFalse(self.call("index")["runs"])

    def test_unknown_identifiers_abstain_without_retrying_or_accepting_a_rating(self):
        result = self.execute(question="Where is SO-99999?")
        self.assertEqual(result["status"], "abstained")
        self.assertFalse(result["sources"])
        self.assertFalse(result["cited"])
        self.assertNotIn("replan", [m["kind"] for m in result["messages"]])
        with self.assertRaises(ValueError):
            self.call("rate", id=result["id"], rating=1)

    def test_decomposition_and_replanning_after_a_failed_specialist(self):
        split = self.execute(question="How many projectors are ready and when does freight leave?")
        tasks = split["outputs"]["plan"]["tasks"]
        queries = [e["payload"]["query"] for e in split["messages"] if e["kind"] == "observation"]
        self.assertEqual(len(tasks), 2)
        self.assertCountEqual(tasks, queries)
        with patch.object(supervisor.Team, "search", side_effect=ValueError("Graph unavailable")):
            repaired = self.execute()
        self.assertEqual(repaired["outputs"]["links"]["error"], "Graph unavailable")
        self.assertIn("A specialist could not finish.", repaired["outputs"]["merge"]["reasons"])
        self.assertEqual([m["kind"] for m in repaired["messages"] if m["kind"] != "handoff"],
                         ["challenge", "replan"])
        self.assertEqual(repaired["status"], "answered")

    def test_renamed_supervisor_routes_observations_and_replans_to_real_nodes(self):
        spec = deepcopy(supervisor.DEFAULT)
        for node in spec["nodes"]:
            if node["kind"] == "plan":
                node["id"] = "coordinator"
            node["after"] = ["coordinator" if uid == "plan" else uid for uid in node["after"]]
        with patch.object(supervisor.Team, "search", side_effect=ValueError("Graph unavailable")):
            result = self.execute(spec, question="How many projectors are ready and when does freight leave?")
        routes = {(m["kind"], m["sender"], m["recipient"]) for m in result["messages"]}
        self.assertIn(("observation", "find", "coordinator"), routes)
        self.assertIn(("challenge", "merge", "coordinator"), routes)
        self.assertIn(("replan", "coordinator", "merge"), routes)
        for _, sender, recipient in routes:
            self.assertIn(sender, result["outputs"])
            self.assertIn(recipient, result["outputs"])

    def test_fork_uses_original_evidence_and_reuses_only_upstream_nodes(self):
        original = self.execute()
        uid = original["id"]
        self.note("For Harbor Depot projectors use search=dense", kind="procedural")
        self.lab.capture = lambda *_: self.fail("A fork must never read the latest case")
        fork = self.execute(parent=uid, restart="draft")
        self.assertEqual(fork["parent"], uid)
        self.assertEqual(fork["steps"], 2)
        self.assertEqual(fork["answer"], original["answer"])
        self.assertEqual(fork["outputs"]["archive"], original["outputs"]["archive"])
        self.assertEqual([e["id"] for e in fork["events"] if not e["reused"]], ["draft", "check"])
        partial = self.execute(parent=uid, restart="find")
        self.assertEqual({e["id"] for e in partial["events"] if e["reused"]}, {"plan", "archive"})
        compare = self.execute({"limit": 1}, parent=uid)
        self.assertFalse(any(e["reused"] for e in compare["events"]))
        self.assertEqual(compare["version"], original["version"])
        self.assertEqual(self.call("load", id=uid), json.loads(json.dumps(original)))
        self.lab.capture = None
        for bad in [dict(question="A new question?", parent=uid), dict(restart="draft"),
                    dict(parent=uid, restart="unknown"), dict(parent=uid, restart=["draft"]),
                    dict(parent=uid, restart="check", spec={"limit": 2})]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.execute(**bad)

    def test_stopped_run_is_inspectable_but_no_missing_checkpoint_can_be_reused(self):
        spec = dict(limits=dict(steps=5))
        stopped = self.execute(spec)
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["steps"], 5)
        self.assertIn("Step limit", stopped["error"])
        self.assertFalse(stopped["answer"])
        self.assertEqual(self.call("load", id=stopped["id"])["status"], "stopped")
        fork = self.execute(spec, parent=stopped["id"], restart="check")
        self.assertEqual(fork["status"], "failed")
        self.assertIn("checkpoint", fork["error"])
        self.assertFalse(fork["answer"])
        self.assertEqual(self.execute()["status"], "answered")

    def test_owner_project_separation_and_read_only_access(self):
        self.call("save", spec={"name": "private"})
        self.note(FACT)
        first = self.execute()
        self.call("rate", id=first["id"], rating=1)
        for scope in (dict(owner="another"), dict(project="second")):
            with self.subTest(scope=scope):
                index = self.call("index", **scope)
                self.assertFalse(index["runs"])
                self.assertFalse(index["versions"])
                memory = self.call("memory", **scope)
                self.assertFalse(memory["active"])
                self.assertFalse(memory["patterns"])
                for action in ("load", "rate"):
                    with self.assertRaises(ValueError):
                        self.call(action, id=first["id"], rating=1, **scope)
                with self.assertRaises(ValueError):
                    self.execute(parent=first["id"], **scope)
        viewer = operations.Owner("viewer", self.lab.database, role="viewer")
        self.assertFalse(self.call("index", owner=viewer)["runs"])
        with self.assertRaises(ValueError):
            self.execute(owner=viewer)
        with self.assertRaises(ValueError):
            self.call("save", spec={}, owner=viewer)

    def test_restrictions_remove_hidden_facts_and_disable_unavailable_sources(self):
        limited = operations.Owner("limited", self.lab.database, docs={"atlas": ["DEPOT"]}, denied={"memory"})
        answer = self.execute(owner=limited)
        self.assertEqual(answer["cited"], ["DEPOT"])
        self.assertEqual(answer["outputs"]["facts"]["checks"], [])
        self.assertEqual(answer["outputs"]["facts"]["facts"], "")
        self.assertFalse(answer["outputs"]["archive"]["notes"])
        with self.assertRaises(ValueError):
            self.call("memory", owner=limited)
        with self.assertRaises(ValueError):
            self.call("index", project="second", owner=limited)
        for source in ("rollout", "unknown"):
            with self.assertRaises(ValueError):
                self.execute(source=source)
        self.lab.capture = lambda *_: dict(sample("atlas", QUESTION), docs=[])
        with self.assertRaises(ValueError):
            self.execute()


class DesignerMemoryTests(DesignerFixture):
    def test_ratings_change_routing_once_and_explicit_procedure_has_priority(self):
        run = self.execute()
        for invalid in (True, None, 0, 2, "1"):
            with self.assertRaises(ValueError):
                self.call("rate", id=run["id"], rating=invalid)
        self.call("rate", id=run["id"], rating=1)
        memory = self.call("memory", query=QUESTION)
        self.assertEqual(memory["preferred"], run["method"])
        self.assertEqual(len(memory["patterns"]), 1)
        self.assertEqual(memory["patterns"][0]["sources"], run["cited"])
        learned = self.execute()
        self.assertTrue(learned["outputs"]["find"]["learned"])
        self.assertEqual(learned["outputs"]["find"]["method"], run["method"])
        self.assertFalse(self.call("memory", query="How much does express freight cost?")["patterns"])
        explicit = "lexical" if run["method"] != "lexical" else "dense"
        self.note(f"For Harbor Depot projectors use search={explicit}", kind="procedural")
        self.assertEqual(self.execute()["outputs"]["find"]["method"], explicit)
        self.call("rate", id=run["id"], rating=-1)
        changes = self.call("memory", query=QUESTION)["patterns"]
        self.assertEqual([p["rating"] for p in changes], [-1])
        self.assertLess(changes[0]["weight"], 0)

    def test_conflict_graph_blocks_digest_until_corrected_and_preserves_history(self):
        a = self.note("Harbor Depot has 8 projectors ready.")
        b = self.note("Harbor Depot has 9 projectors ready.")
        state = self.call("memory", query=QUESTION)
        ids = [a["id"], b["id"]]
        self.assertCountEqual(state["entities"]["Harbor Depot"], ids)
        self.assertCountEqual(state["conflicts"][0], ids)
        self.assertTrue(all(n["confidence"] <= .4 and n["conflicts"] for n in state["active"]))
        as_of = state["history"][0]["seq"]
        with self.assertRaises(ValueError):
            self.call("digest", ids=ids)
        corrected = self.note("Harbor Depot has 8 projectors ready. Freight leaves Thursday.", key=b["key"])
        self.assertEqual(corrected["version"], 2)
        self.assertFalse(self.call("memory")["conflicts"])
        for bad in (ids, [a["id"]], [a["id"], a["id"]], [a["id"], "unknown"], None):
            with self.assertRaises(ValueError):
                self.call("digest", ids=bad)
        combined = self.call("digest", ids=[a["id"], corrected["id"]])
        digest, = [n for n in combined["active"] if n["source"].startswith("digest:")]
        self.assertIn(a["id"], digest["source"])
        self.assertIn(corrected["id"], digest["source"])
        self.assertEqual(digest["text"].count("Harbor Depot has 8 projectors ready."), 1)
        before = self.call("memory", seq=as_of)
        self.assertCountEqual([n["id"] for n in before["active"]], ids)
        self.assertTrue(before["conflicts"])
        with storage.connect(self.lab.database) as db:
            self.assertTrue(Memory(db, "default", "atlas").forget(corrected["id"]))
        latest = self.call("memory")
        self.assertNotIn(b["key"], [n["key"] for n in latest["active"]])
        self.assertEqual(latest["history"][0]["operation"], "forget")

    def test_negation_suppresses_conflicting_procedures_and_never_becomes_evidence(self):
        self.note("Harbor Depot projectors require approval. Use search=dense.", kind="procedural")
        self.note("Harbor Depot projectors do not require approval. Use search=dense.", kind="procedural")
        self.note("Harbor Depot has 99 projectors ready.", kind="episodic")
        memory = self.call("memory", query=QUESTION)
        self.assertEqual(len(memory["conflicts"]), 1)
        self.assertFalse(memory["preferred"])
        answer = self.execute()
        self.assertTrue(answer["outputs"]["archive"]["notes"])
        self.assertFalse(answer["outputs"]["find"]["learned"])
        self.assertNotIn("99 projectors", answer["answer"])
        self.assertFalse(set(answer["cited"]) & {n["id"] for n in memory["active"]})

    def test_semantic_recall_caches_only_current_note_versions_per_model(self):
        a = self.note(FACT)
        with self.assertRaisesRegex(ValueError, "CALDER_EMBED_MODEL"):
            self.call("memory", query=QUESTION, semantic=True)
        os.environ["CALDER_EMBED_MODEL"] = "embedding-a"
        batches = []

        def embed(texts):
            batches.append(texts)
            return [[1.0, 0.0] for _ in texts]

        with patch("calder.evidence.embed", side_effect=embed):
            first = self.call("memory", query="availability", semantic=True)
            self.assertEqual(first["active"][0]["similarity"], 1)
            self.assertGreater(first["active"][0]["score"], 0)
            self.call("memory", query="projectors", semantic=True)
            self.note("Harbor Depot has nine units.", key=a["key"])
            self.call("memory", query="projectors", semantic=True)
            os.environ["CALDER_EMBED_MODEL"] = "embedding-b"
            self.call("memory", query="projectors", semantic=True)
        self.assertEqual([len(batch) for batch in batches], [2, 1, 2, 2])
        self.assertIn("nine units", batches[2][1])

    def test_memory_boundaries_recency_and_past_state_do_not_learn_future_feedback(self):
        with patch("calder.memory._utcnow", return_value=datetime(2000, 1, 1, tzinfo=timezone.utc)):
            earlier = self.note(FACT)
        self.note(FACT)
        self.note("Harbor Depot has 4 lights.", owner="another")
        r = self.execute()
        self.call("rate", id=r["id"], rating=1)
        now = self.call("memory", query=QUESTION)
        self.assertEqual(len(now["active"]), 2)
        self.assertEqual(now["active"][1]["id"], earlier["id"])
        self.assertGreater(now["active"][0]["score"], now["active"][1]["score"])
        past = self.call("memory", query=QUESTION, seq=now["history"][0]["seq"])
        self.assertFalse(past["patterns"])
        self.assertFalse(past["preferred"])
        for bad in (dict(seq=True), dict(seq=0), dict(query="x"*321)):
            with self.assertRaises(ValueError):
                self.call("memory", **bad)


class DesignerModelTests(DesignerFixture):
    def setUp(self):
        super().setUp()
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([PROFILE])
        self.local = self.enterContext(patch("calder.providers.HTTPConnection"))
        self.remote = self.enterContext(patch("calder.providers.HTTPSConnection"))
        self.client = self.local.return_value
        self.client.getresponse.side_effect = self.respond
        self.models = dict(coordinator="test", writer="test", reviewer="test")
        self.requests = []
        self.reject = 0
        self.bad_number = False

    def test_parallel_panel_with_cerebras_and_local_writer(self):
        from threading import Barrier
        os.environ.update(CALDER_CEREBRAS_MODELS="fixture-cloud",CEREBRAS_API_KEY="fake-secret",
                          CALDER_CEREBRAS_INPUT_PER_MILLION="2",CALDER_CEREBRAS_OUTPUT_PER_MILLION="3")
        remote=next(p["id"] for p in providers.catalog() if p["provider"]=="Cerebras")
        panel=["test",remote]
        spec=dict(models=dict(writer="test"),reasoning=dict(strategy="debate",participants=panel,critic=remote))
        self.call("save",spec=spec)
        version=self.call("index")["versions"][0]
        self.assertEqual(supervisor.profile_ids(version["spec"]),set(panel))
        barrier=Barrier(2,timeout=4)
        def cloud():
            request=json.loads(self.remote.return_value.request.call_args.args[2])
            self.assertEqual(request["model"],"fixture-cloud")
            if request["response_format"]["json_schema"]["name"]=="critique":
                return Completion(dict(feedback="Keep the exact count."))
            records=json.loads(request["messages"][-1]["content"])["records"]
            ref=next(d["ref"] for d in records if FACT in d["text"])
            barrier.wait()
            return Completion(dict(claims=[dict(text=FACT,citations=[ref])]))
        def local():
            if not self.requests:
                barrier.wait()
            return self.respond()
        self.client.getresponse.side_effect=local
        self.remote.return_value.getresponse.side_effect=cloud
        with self.assertRaisesRegex(ValueError,"Confirm remote"):
            self.execute(version["spec"])
        self.remote.assert_not_called()
        self.local.assert_not_called()
        reply=self.execute(version["spec"],allow_remote=True)
        self.assertEqual(reply["status"],"answered",reply["error"])
        self.assertEqual(reply["usage"]["calls"],4)
        self.assertCountEqual([c["profile"] for c in reply["calls"]],panel*2)
        self.assertIn("Keep the exact count.",self.requests[-1]["messages"][-1]["content"])
        self.assertNotIn("fake-secret",json.dumps(reply))
        self.assertEqual(len(reply["outputs"]["draft"]["proposals"]),2)
        self.requests.clear()
        spec["reasoning"]=dict(strategy="consensus",participants=panel)
        consensus=self.execute(spec,allow_remote=True)
        self.assertEqual(consensus["status"],"answered",consensus["error"])
        agreed=consensus["outputs"]["draft"]["agreed_refs"]
        self.assertEqual([consensus["sources"][i-1]["id"] for i in agreed],["DEPOT"])
        self.assertEqual(consensus["usage"]["calls"],3)
        self.requests.clear()
        def abstain():
            barrier.wait()
            return Completion(dict(claims=None))
        self.remote.return_value.getresponse.side_effect=abstain
        tie=self.execute(spec,allow_remote=True)
        self.assertEqual(tie["status"],"abstained",tie["error"])
        self.assertEqual(tie["usage"]["calls"],2)
        self.assertEqual(tie["cited"],[])

    def test_strategy_constraints_and_call_budget(self):
        for mode in (dict(strategy="guess"),dict(strategy="consensus",participants=["test","test"]),
                     dict(strategy="route"),dict(strategy="direct",critic="test"),dict(strategy="plan")):
            with self.assertRaises(ValueError):
                supervisor.validate(dict(models=dict(writer="test"),reasoning=mode))
        planned=self.execute(dict(models=self.models,reasoning=dict(strategy="plan")))
        self.assertEqual(planned["status"],"answered",planned["error"])
        self.assertIn("cover_each_lookup",self.requests[1]["messages"][-1]["content"])
        mode=dict(strategy="reflect")
        limited=self.execute(dict(models=dict(writer="test"),reasoning=mode,limits=dict(calls=1)))
        self.assertEqual(limited["status"],"stopped")
        self.assertEqual(limited["usage"]["calls"],1)
        def reflect():
            request=json.loads(self.client.request.call_args.args[2])
            if request["response_format"]["json_schema"]["name"]=="critique":
                return Completion(dict(feedback="Use the cited source."))
            if "revision_request" not in request["messages"][-1]["content"]:
                return Completion(dict(claims=None))
            return self.respond()
        self.client.getresponse.side_effect=reflect
        revised=self.execute(dict(models=dict(writer="test"),reasoning=mode))
        self.assertEqual(revised["status"],"answered",revised["error"])
        self.assertEqual(revised["usage"]["calls"],3)

    def test_routing_uses_profile_rates_and_measured_project_latency(self):
        other=dict(PROFILE,id="cheap",model="small",input_per_million=1,output_per_million=1,reasoning_default=True)
        os.environ["CALDER_PROVIDERS_JSON"]=json.dumps([PROFILE,other])
        mode=dict(strategy="route",participants=["cheap"],route="cost")
        spec=dict(models=dict(writer="test"),reasoning=mode)
        for rule in ("cost","latency","reasoning","complexity"):
            mode["route"]=rule
            reply=self.execute(spec)
            self.assertEqual(reply["status"],"answered",reply["error"])
            self.assertEqual([c["profile"] for c in reply["calls"]],["cheap"])
        self.assertEqual(supervisor._route("Explain why the order changed",spec,{})[0],"test")

    def respond(self):
        body = json.loads(self.client.request.call_args.args[2])
        self.requests.append(body)
        task = body["response_format"]["json_schema"]["name"]
        if task == "investigation":
            return Completion(dict(method="lexical", tasks=[QUESTION]))
        if task == "claim_review":
            if self.reject:
                self.reject -= 1
                return Completion(dict(supported=False, unsupported=[1]))
            return Completion(dict(supported=True, unsupported=[]))
        self.assertEqual(task, "cited_answer")
        payload = json.loads(body["messages"][-1]["content"])
        ref = next(doc["ref"] for doc in payload["records"] if FACT in doc["text"])
        claim = FACT.replace("eight", "999") if self.bad_number else FACT
        return Completion(dict(claims=[dict(text=claim, citations=[ref])]))

    def test_supervised_writer_can_decline_a_revision(self):
        self.reject = 1
        self.client.getresponse.side_effect = lambda: (Completion(dict(claims=None))
            if len(self.requests)==3 else self.respond())
        reply = self.execute(dict(models=self.models))
        self.assertEqual(reply["status"], "abstained", reply["error"])
        self.assertEqual(reply["cited"], [])
        self.assertEqual(reply["usage"]["calls"], 4)

    def test_planning_draft_review_and_checkpoint_accounting(self):
        spec = dict(models=self.models, temperature=.4, prompt="Write briefly.")
        reply = self.execute(spec)
        self.assertEqual(reply["status"], "answered", reply["error"])
        self.assertEqual(reply["outputs"]["plan"]["source"], "fixture")
        self.assertEqual([row["node"] for row in reply["calls"]], ["plan", "draft", "check"])
        self.assertEqual(reply["cited"], ["DEPOT"])
        self.assertEqual(self.requests[1]["temperature"], .4)
        self.assertIn("Write briefly.", self.requests[1]["messages"][0]["content"])
        self.assertEqual(reply["usage"]["total"], 42)
        self.assertAlmostEqual(reply["usage"]["cost_usd"], .00012)
        self.assertCountEqual([r["role"] for r in reply["usage"]["by_role"]], list(self.models))
        fork = self.execute(spec, parent=reply["id"], restart="check")
        self.assertEqual(fork["usage"]["calls"], 1)
        self.assertEqual(fork["usage"]["total"], 14)
        self.assertEqual(fork["steps"], 1)
        self.assertEqual(fork["answer"], reply["answer"])
        self.call("load", id=fork["id"])
        self.assertEqual(len(self.requests), 4)
        totals = self.lab.open("default", "atlas", {"action": "usage"})
        self.assertEqual(totals["calls"], 4)
        self.assertEqual(totals["total"], 56)
        self.assertAlmostEqual(totals["cost_usd"], .00016)

    def test_rejected_draft_requests_one_revision_then_requires_fresh_review(self):
        self.reject = 1
        reply = self.execute(dict(models=self.models))
        self.assertEqual(reply["status"], "answered", reply["error"])
        self.assertEqual(len(reply["outputs"]["check"]["reviews"]), 2)
        self.assertEqual([c["node"] for c in reply["calls"]], ["plan", "draft", "check", "check", "check"])
        self.assertIn("revision_request", self.requests[3]["messages"][-1]["content"])
        self.assertIn("revision request", [m["kind"] for m in reply["messages"]])
        costs = {r["role"]: r["calls"] for r in reply["usage"]["by_role"]}
        self.assertEqual(costs, dict(coordinator=1, writer=2, reviewer=2))

    def test_unsupported_numbers_cannot_be_overridden_by_reviewer(self):
        self.bad_number = True
        reply = self.execute(dict(models=self.models))
        self.assertEqual(reply["status"], "abstained")
        self.assertEqual(reply["cited"], [])
        self.assertNotIn("999", reply["answer"])
        self.assertEqual(len(reply["outputs"]["check"]["reviews"]), 2)
        self.assertNotIn("claim_review", [b["response_format"]["json_schema"]["name"] for b in self.requests])

    def test_limits_guard_calls_tokens_cost_and_unpriced_remote_profiles(self):
        for cap, text in (({"calls": 0}, "call limit"), ({"tokens": 1}, "token budget"),
                          ({"dollars": 0}, "API budget")):
            with self.subTest(cap=cap):
                reply = self.execute(dict(models=self.models, limits=cap))
                self.assertEqual(reply["status"], "stopped")
                self.assertIn(text, reply["error"])
                self.assertFalse(reply["calls"])
        profile = dict(PROFILE, base_url="https://example.invalid/v1")
        del profile["input_per_million"]
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([profile])
        stopped = self.execute(dict(models=self.models),allow_remote=True)
        self.assertEqual(stopped["status"], "stopped")
        self.assertIn("provider rates", stopped["error"])
        self.local.assert_not_called()
        self.remote.assert_not_called()

    def test_call_budget_stops_before_writer_and_preserves_usage(self):
        reply = self.execute(dict(models=self.models, limits=dict(calls=1)))
        self.assertEqual(reply["status"], "stopped")
        self.assertIn("call limit", reply["error"])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(reply["usage"]["total"], 14)
        self.assertEqual(self.lab.open("default", "atlas", {"action": "usage"})["calls"], 1)
        self.assertNotIn("draft", reply["outputs"])
        self.assertFalse(reply["answer"])

    def test_deadline_covers_elapsed_model_time(self):
        clock = [0.0]

        def delayed():
            clock[0] += 1.5
            return self.respond()

        self.client.getresponse.side_effect = delayed
        with patch("calder.supervisor.monotonic", side_effect=lambda: clock[0]):
            reply = self.execute(dict(models=self.models, limits=dict(seconds=1)))
        self.assertEqual(reply["status"], "stopped")
        self.assertIn("time limit", reply["error"])
        self.assertEqual(reply["usage"]["calls"], 1)

    def test_invalid_planner_output_stops_without_running_an_unauthorized_task(self):
        self.client.getresponse.side_effect = lambda: Completion(dict(method="invalid", tasks=[QUESTION]))
        reply = self.execute(dict(models=self.models))
        self.assertEqual(reply["status"], "failed")
        self.assertEqual(len(reply["calls"]), 1)
        self.assertNotIn("find", reply["outputs"])
        self.assertFalse(reply["answer"])

    def test_unavailable_provider_stale_catalog_and_permissions_prevent_calls(self):
        denied = operations.Owner("denied", self.lab.database, denied={"model"})
        for request in (dict(profile_revision="stale"), dict(owner=denied),
                        dict(spec={"models": {"writer": "missing"}})):
            request.setdefault("spec", dict(models=self.models))
            with self.assertRaises(ValueError):
                self.execute(**request)
        self.local.assert_not_called()
        self.remote.assert_not_called()


if __name__ == "__main__":
    unittest.main()
