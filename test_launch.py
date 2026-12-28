"""Shared Ask agent and Studio launcher with temporary journals and stubbed providers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import os
import unittest

from calder import designer, launch, operations, providers, teams
from calder.lab import DEMO, Workbench

QUESTION = "How many Lumiere projectors does Harbor Depot have ready?"
ANSWER = "Harbor Depot has eight Lumiere projectors ready."
REPLY = dict(content=json.dumps(dict(claims=[dict(text=ANSWER, citations=[1])])),
             model="local-saved", profile="lmstudio", usage=dict(total_tokens=33), cost_usd=0.0)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.lab = Workbench(directory/"launch.sqlite3", {"atlas": DEMO, "another": DEMO})
        self.owner = operations.Owner("owner", self.lab.database)
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="local-saved", CALDER_OLLAMA_MODEL="",
                                     CALDER_ACCOUNTS="", CALDER_PROVIDERS_JSON="[]"))
        self.provider = self.enterContext(patch("calder.providers._send", return_value=REPLY))

    def call(self, action, *, owner=None, project="atlas", **body):
        response = launch.handle(self.lab, owner or self.owner, dict(action=action, project=project, **body))
        self.assertEqual(response, json.loads(json.dumps(response, allow_nan=False)))
        return response

    def save(self, kind="agent", **spec):
        body = dict(project="atlas", action="save", spec=spec)
        if kind == "designer":
            return designer.handle(self.lab, self.owner, body)["versions"][0]["id"]
        return teams.handle(self.lab, self.owner, dict(body, kind=kind))["id"]

    def start(self, target, **options):
        opts = dict(profile_revision=providers.revision(), question=QUESTION)
        return self.call("run", target=target, **(opts | options))

    def test_saved_agent_keeps_version_and_does_not_run_again_on_poll(self):
        uid = self.save(name="Saved investigator", model="lmstudio", instructions="Preserve each condition.")
        self.save(name="New version")
        index = self.call("index")
        self.assertEqual(index["profile_revision"], providers.revision())
        self.assertEqual(len(index["targets"]), 2)
        self.assertNotIn("Preserve each condition.", json.dumps(index))
        state = self.start(uid, spec=dict(model="", tools=["mcp"]), source="connector")
        self.assertEqual((state["status"], state["kind"], state["target"]), ("running", "agent", uid))
        key = state["id"]
        self.assertEqual(self.call("status", id=key, target=uid), state)
        self.assertEqual(self.call("trace", id=key)["spans"], [])
        self.provider.assert_not_called()
        self.assertTrue(teams.tick(self.lab.database))
        result = self.call("status", target=uid, id=key)
        self.assertEqual(self.call("status", id=key), result)
        self.assertEqual(self.provider.call_count, 1)
        self.assertIn("Preserve each condition.", str(self.provider.call_args))
        self.assertEqual(result["source"], "project")
        self.assertEqual(result["status"], "answered")
        self.assertIn(ANSWER, result["answer"])
        self.assertEqual(result["sources"][0]["id"], "DEPOT")
        self.assertIn("DEPOT", result["cited"])
        self.assertEqual(result["usage"]["total"], 33)
        self.assertEqual(result["steps"][0]["title"], "Saved investigator")
        self.assertNotIn("instructions", json.dumps(result))
        trace = self.call("trace", id=key, target=uid)
        self.assertTrue(trace["isWorkflow"] and trace["isAgent"])
        self.assertEqual(trace["workflowKind"], "agent")
        self.assertEqual(trace["answer"], result["answer"])
        self.assertEqual(trace["sources"], result["sources"])
        self.assertEqual(trace["duration"], result["ms"])
        self.assertNotIn("Preserve each condition.", json.dumps(trace))
        step, = trace["spans"]
        self.assertNotIn("start_ms", step)
        search, model = step["calls"]
        self.assertEqual(search["name"], "search")
        self.assertIn("DEPOT", search["outputs"]["ids"])
        self.assertEqual(model["kind"], "model")
        self.assertEqual(model["inputs"]["model"], "local-saved")
        self.assertEqual(model["outputs"]["usage"]["total_tokens"], 33)
        self.provider.assert_called_once()
        self.assertEqual(self.call("history")["runs"][0]["target"], uid)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.call("status", id=key, target="other")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.call("trace", id=key, target="other")

    def test_flow_trace_preserves_branch_visits_and_metered_calls_across_ticks(self):
        agent = self.save(model="lmstudio")
        flow = self.save("flow", nodes=[dict(id="first", kind="agent", ref=agent, yes="gate"),
                                       dict(id="gate", kind="condition", when="visits", value=2,
                                            yes="end", no="first")])
        key = self.start(flow)["id"]
        for _ in range(4):
            self.assertTrue(teams.tick(self.lab.database))
        trace = self.call("trace", id=key)
        self.assertEqual((trace["workflowKind"], trace["status"]), ("flow", "answered"))
        self.assertEqual(trace["usage"]["calls"], 2)
        self.assertEqual(trace["usage"]["total"], 66)
        spans = trace["spans"]
        self.assertEqual([s["key"] for s in spans], ["first", "gate", "first", "gate"])
        self.assertEqual([s["parents"] for s in spans], [[], ["1"], ["2"], ["3"]])
        self.assertEqual([s["outputs"]["matched"] for s in spans[1::2]], [False, True])
        self.assertEqual([s["outputs"]["target"] for s in spans[1::2]], ["first", "end"])
        self.assertEqual([s["calls"][-1]["kind"] for s in spans[::2]], ["model", "model"])
        ids = [item["id"] for s in spans for item in [s, *s["calls"]]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.provider.call_count, 2)

    def test_designer_uses_the_saved_graph_and_returns_usage_and_citations(self):
        uid = self.save("designer", name="Graph", models=dict(writer="lmstudio"))
        # The Designer offers the current case record before the stock ledger.
        self.provider.return_value = dict(REPLY, content=json.dumps(dict(claims=[dict(text=ANSWER, citations=[2])])))
        result = self.start(uid)
        self.assertEqual((result["kind"], result["target"], result["status"]), ("designer", uid, "answered"))
        self.assertEqual(result["usage"]["total"], 33)
        self.assertEqual(result["cited"], ["DEPOT"])
        self.assertEqual(self.provider.call_count, 1)
        self.assertIn(ANSWER, result["answer"])
        self.assertTrue(result["steps"])
        self.assertEqual(self.call("status", id=result["id"]), result)
        trace = self.call("trace", id=result["id"])
        self.assertEqual(trace["workflowKind"], "designer")
        nodes = {}
        for span in trace["spans"]:
            self.assertTrue(set(span["parents"]) <= nodes.keys())
            self.assertLessEqual(span["start_ms"] + span["ms"], trace["duration"] + .001)
            nodes[span["id"]] = span
        self.assertEqual(nodes["merge"]["parents"], ["find", "links", "facts"])
        model, = nodes["draft"]["calls"]
        self.assertEqual(model["parents"], ["draft"])
        self.assertEqual(model["outputs"]["usage"]["total_tokens"], 33)
        self.assertIn(ANSWER, model["outputs"]["content"])
        self.assertGreaterEqual(model["start_ms"], nodes["draft"]["start_ms"])
        for field in ("messages", "prompt", "working", "notes", "patterns"):
            self.assertNotIn(f'"{field}":', json.dumps(trace["spans"]))
        self.provider.assert_called_once()
        self.assertNotIn("outputs", result)
        self.assertNotIn("calls", result)
        self.assertEqual(self.call("history")["runs"][0]["target"], uid)

    def test_failed_designer_request_survives_missing_node_completion(self):
        self.provider.side_effect = ValueError("Request rejected.")
        uid = self.save("designer", models=dict(writer="lmstudio"))
        result = self.start(uid)
        trace = self.call("trace", id=result["id"])
        self.assertEqual(trace["status"], "failed")
        self.assertEqual(trace["usage"]["errors"], 1)
        call = trace["spans"][-1]
        self.assertEqual((call["kind"], call["status"], call["parents"]), ("model", "error", ["merge"]))
        self.assertEqual(call["ms"], trace["usage"]["ms"])
        self.provider.assert_called_once()

    def test_regular_designer_and_team_runs_share_scoped_history(self):
        opts = dict(project="atlas", profile_revision=providers.revision(), question=QUESTION)
        graph = designer.handle(self.lab, self.owner, dict(opts, action="execute", spec={}))
        spec = dict(nodes=[dict(id="one", kind="agent", ref=self.save(), yes="end")])
        team = teams.handle(self.lab, self.owner, dict(opts, action="start", spec=spec))
        teams.tick(self.lab.database)
        runs = self.call("history")["runs"]
        self.assertEqual({r["id"] for r in runs}, {graph["id"], team["id"]})
        self.assertTrue(all(r["target"] == "" and "sources" not in r for r in runs))
        self.assertEqual({r["kind"] for r in runs}, {"flow", "designer"})
        for other in (dict(owner="visitor"), dict(project="another")):
            for action, key in (("history", "runs"), ("index", "targets")):
                self.assertEqual(self.call(action, **other)[key], [])
            for row in runs:
                for action in ("status", "trace"):
                    with self.assertRaisesRegex(ValueError, "unavailable"):
                        self.call(action, id=row["id"], **other)
        self.provider.assert_not_called()

    def test_permissions_rechecked_before_queue_or_inference(self):
        uid = self.save(model="lmstudio")
        graph = self.save("designer", models=dict(writer="lmstudio"))
        for ref in (uid, graph):
            for options in (dict(owner="other"), dict(project="another"), dict(question="a"),
                            dict(profile_revision="stale"),
                            dict(owner=operations.Owner("owner", self.lab.database, role="viewer")),
                            dict(owner=operations.Owner("owner", self.lab.database, denied=["model"]))):
                with self.subTest(ref=ref, options=options), self.assertRaises(ValueError):
                    self.start(ref, **options)
        self.assertFalse(self.call("history")["runs"])
        self.provider.assert_not_called()

    def test_remote_permission_and_tool_restrictions_cover_nested_agents(self):
        profile = dict(id="remote", model="outside", provider="Example", label="Test",
                       base_url="https://example.invalid/v1")
        with patch.dict(os.environ, CALDER_PROVIDERS_JSON=json.dumps([profile])):
            remote = self.save(model="remote")
            one = dict(id="one", kind="agent", ref=remote, yes="end")
            for uid in (remote, self.save("flow", nodes=[one]),
                        self.save("designer", models=dict(writer="remote"))):
                with self.assertRaisesRegex(ValueError, "remote"):
                    self.start(uid)
            mcp = self.save(tools=["mcp"], mcp="orders")
            with self.assertRaisesRegex(ValueError, "MCP"), patch("calder.mcp.call") as call:
                self.start(self.save("flow", nodes=[dict(one, ref=mcp)]), allow_remote=True)
            call.assert_not_called()
        self.provider.assert_not_called()
        self.assertEqual(self.call("history")["runs"], [])

    def test_live_flows_pause_at_review_and_wait_without_auto_approval(self):
        agent = self.save()
        for node, status in ((dict(kind="review", no="end"), "review"), (dict(kind="wait", seconds=900), "sleeping")):
            uid = self.save("flow", nodes=[dict(node, id="pause", yes="answer"),
                                           dict(id="answer", kind="agent", ref=agent, yes="end")])
            start = self.start(uid)
            self.assertTrue(teams.tick(self.lab.database))
            paused = self.call("status", id=start["id"])
            self.assertEqual(paused["status"], status)
            self.assertEqual(paused["answer"], "")
            self.assertIn("Team workflows", paused["message"])
            self.assertEqual(self.call("status", id=start["id"]), paused)
        self.provider.assert_not_called()
