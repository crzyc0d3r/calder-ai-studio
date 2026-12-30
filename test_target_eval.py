"""Saved target experiments through the public API with isolated storage and no provider I/O."""
import json
import os
import unittest
from unittest.mock import patch

from calder.testing import workspace
from calder import designer, operations, providers, teams
from calder.lab import DEMO, Workbench


FACT = "Order NEO-440 ships to North River on Thursday."
DIRECT = dict(question="When does order NEO-440 ship to North River?", kind="direct",
              expected=["file-1-1"], reference=FACT)


class SavedTargetTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="", CALDER_OLLAMA_MODEL="",
                                     CALDER_PROVIDERS_JSON="[]", CALDER_ACCOUNTS=""))
        self.writer = self.enterContext(patch("calder.providers._send", side_effect=AssertionError("Unexpected call")))
        database = self.enterContext(workspace())
        self.owner = operations.Owner("operator", database)
        self.lab = Workbench(database, {"atlas": DEMO, "other": DEMO})
        source = dict(include=False, files=[dict(title="Dispatch note", text=FACT)])
        draft = self.api("prepare", source=source)
        self.suite = self.api("save", source=source, fingerprint=draft["fingerprint"],
                              author="Sam", cases=[dict(DIRECT, rationale="Never send this label")])

    def api(self, action, **args):
        return self.lab.open(self.owner, "atlas", dict(action="eval_" + action, **args))

    def save(self, kind="agent", project="atlas", **spec):
        return teams.handle(self.lab, self.owner, dict(project=project, action="save", kind=kind, spec=spec))["id"]

    def graph(self, project="atlas", **spec):
        body = dict(project=project, action="save", spec=spec)
        return designer.handle(self.lab, self.owner, body)["versions"][0]["id"]

    def evaluate(self, target, **args):
        return self.api("run", suite=self.suite["id"], target=target, **args)

    def test_saved_agent_uses_frozen_documents_and_its_own_tools_and_cutoff(self):
        selected = self.save(name="Delivery analyst", limit=1)
        blocked = self.save(name="Delivery analyst", filter="unrelated")
        with patch("calder.lab.sample", side_effect=AssertionError("Live project accessed")):
            report = self.evaluate(selected)
            other = self.evaluate(blocked)
        self.assertEqual(report["target"]["id"], selected)
        self.assertEqual(report["modes"], ["agent"])
        self.assertEqual(report["methods"][0]["config"]["limit"], 1)
        row = report["methods"][0]["rows"][0]
        self.assertTrue(row["completed"], row)
        self.assertIn(FACT, row["answer"])
        self.assertEqual(row["citations"], ["file-1-1"])
        self.assertEqual(row["steps"][0]["agent"], "Delivery analyst")
        self.assertEqual(report["usage"]["calls"], 0)
        self.assertFalse(other["methods"][0]["rows"][0]["completed"])
        self.assertEqual(self.api("report", id=report["id"])["target"], report["target"])

    def test_real_delegation_subteam_and_branch(self):
        first = self.save(name="Finance", keywords="cash", filter="finance only")
        expert = self.save(name="Shipping", keywords="order, North River, ship")
        child = self.save("flow", nodes=[dict(kind="delegate", id="route", choices=[first, expert], yes="end")])
        key = self.save("flow", nodes=[dict(kind="team", id="sub", ref=child, yes="gate"),
                                      dict(kind="condition", id="gate", when="supported", yes="end", no="sub")])
        report = self.evaluate(key)
        self.assertEqual(report["modes"], ["flow"])
        row = report["methods"][0]["rows"][0]
        self.assertTrue(row["completed"], row)
        self.assertEqual([s["key"] for s in row["steps"]], ["team", "delegate", "condition"])
        self.assertEqual(row["steps"][1]["agent"], "Shipping")
        self.assertEqual(row["steps"][1]["tools"][0]["name"], "search")

    def test_scope_and_policies(self):
        key = self.save()
        foreign = self.save(project="other")
        self.assertEqual([d["id"] for d in self.api("index")["targets"]], [key])
        with self.assertRaisesRegex(ValueError, "project"):
            self.evaluate(foreign)
        self.owner.denied.add("jobs")
        with self.assertRaisesRegex(ValueError, "permission"):
            self.evaluate(key)
        self.owner = operations.Owner("elsewhere", self.lab.database)
        self.assertEqual(self.api("index")["targets"], [])

    def test_wait_review_memory_mcp_not_bypassed(self):
        key = self.save()
        for tool in ("memory", "mcp"):
            self.save(tools=[tool], mcp="clock")
        for gate in (dict(kind="wait", seconds=5), dict(kind="review", no="end")):
            self.save("flow", nodes=[dict(kind="agent", id="a", ref=key, yes="gate"),
                                     dict(gate, id="gate", yes="end")])
        disabled = [d for d in self.api("index")["targets"] if d["reason"]]
        self.assertEqual(len(disabled), 4)
        self.assertEqual(sum(bool(d["live_reason"]) for d in disabled), 1)
        with patch("calder.mcp.call") as call, patch("calder.recall.inspect") as notes:
            for target in disabled:
                with self.assertRaises(ValueError):
                    self.evaluate(target["id"])
            call.assert_not_called()
            notes.assert_not_called()

    def test_stale_profile_and_unapproved_remote_never_send(self):
        remote = dict(id="external", provider="Test", model="sample", label="Remote",
                      base_url="https://example.invalid/v1")
        with patch.dict(os.environ, CALDER_PROVIDERS_JSON=json.dumps([remote])):
            agent = self.save(model="external")
            key = self.save("flow", nodes=[dict(id="answer", kind="agent", ref=agent, yes="end")])
            self.assertEqual(self.api("index")["targets"][0]["profiles"], ["external"])
            with self.assertRaisesRegex(ValueError, "profiles"):
                self.evaluate(key, profile_revision="stale", allow_remote=True)
            with self.assertRaisesRegex(ValueError, "remote"):
                self.evaluate(key, profile_revision=providers.revision())
            self.writer.assert_not_called()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.evaluate(key)

    def test_model_usage_and_failure_counted_even_when_generation_fails(self):
        with patch.dict(os.environ, CALDER_MODEL="test-model"):
            key = self.save(model="lmstudio", personality="Shipping specialist")
            self.writer.side_effect = None
            self.writer.return_value = dict(content=json.dumps(dict(claims=[dict(text=FACT, citations=[1])])),
                                            model="test-model", profile="lmstudio", usage=dict(total_tokens=27), cost_usd=0)
            report = self.evaluate(key, profile_revision=providers.revision())
            self.assertIn("Shipping specialist", str(self.writer.call_args.args[1]))
            self.assertNotIn("Never send this label", str(self.writer.call_args.args[1]))
            self.assertEqual(report["model"], "test-model")
            self.assertEqual(report["usage"]["total"], 27)
            self.assertTrue(report["methods"][0]["rows"][0]["completed"])
            self.writer.side_effect = ValueError("private endpoint details")
            failed = self.evaluate(key, profile_revision=providers.revision())
            row = failed["methods"][0]["rows"][0]
            self.assertFalse(row["completed"])
            self.assertEqual(row["stage"], "Execution error")
            self.assertEqual(row["usage"]["errors"], 1)
            self.assertNotIn("private endpoint details", str(row))

    def test_loop_exhaustion_is_not_an_answer(self):
        key = self.save("flow", limit=1, nodes=[dict(kind="agent", id="loop", ref=self.save(), yes="loop")])
        row = self.evaluate(key)["methods"][0]["rows"][0]
        self.assertFalse(row["completed"])
        self.assertEqual(row["status"], "failed")
        self.assertIsNone(row["abstention"])
        self.assertEqual(row["answer"], "")

    def test_designer_graph_uses_only_frozen_sources_and_actual_nodes(self):
        key = self.graph(name="Dispatch workflow", limit=2, adaptive=True)
        foreign = self.graph("other")
        targets = self.api("index")["targets"]
        self.assertEqual([t["id"] for t in targets], [key])
        with self.assertRaisesRegex(ValueError, "project"):
            self.evaluate(foreign)
        with patch("calder.recall.inspect") as notes, patch("calder.designer.adaptive_routes") as routes:
            report = self.evaluate(key)
            notes.assert_not_called()
            routes.assert_not_called()
        self.assertEqual(report["modes"], ["designer"])
        self.assertEqual(report["target"]["name"], "Dispatch workflow")
        self.assertEqual(report["methods"][0]["config"]["limit"], 2)
        row = report["methods"][0]["rows"][0]
        self.assertTrue(row["completed"], row)
        self.assertEqual(row["actual"], ["file-1-1"])
        self.assertEqual(row["citations"], ["file-1-1"])
        self.assertEqual(row["steps"][-1]["key"], "verify")
        self.assertEqual(row["steps"][0]["key"], "plan")

    def test_saved_debate_preserves_model_policies_and_requires_remote_consent(self):
        remote=dict(provider="Cloud",model="critic",label="Other",id="other",base_url="https://example.invalid/v1",
                    input_per_million=1,output_per_million=2,reasoning_effort="low")
        with patch.dict(os.environ,CALDER_MODEL="local",CALDER_PROVIDERS_JSON=json.dumps([remote])):
            key=self.graph(models=dict(writer="lmstudio"),
                           reasoning=dict(strategy="debate",participants=["lmstudio","other"],critic="other"))
            revision=providers.revision()
            with self.assertRaisesRegex(ValueError,"remote"):
                self.evaluate(key,profile_revision=revision)
            self.writer.assert_not_called()
            def respond(selected,messages,*args):
                self.assertIn(selected["id"], ("lmstudio", "other"))
                self.assertEqual(selected["model"], "critic" if selected["id"] == "other" else "local")
                self.assertNotIn("Never send this label",str(messages))
                answer=dict(feedback="The two drafts agree.") if args[1]["json_schema"]["name"]=="critique" else (
                    dict(claims=[dict(text=FACT,citations=[1])]))
                return dict(content=json.dumps(answer),model=selected["model"],profile=selected["id"],
                            usage=dict(total_tokens=8),cost_usd=0)
            self.writer.side_effect=respond
            result=self.evaluate(key,profile_revision=revision,allow_remote=True)
            method=result["methods"][0]
            self.assertTrue(method["rows"][0]["completed"],method["rows"][0])
            self.assertEqual(method["config"]["reasoning"]["strategy"],"debate")
            self.assertEqual(method["usage"]["calls"],4)
            self.assertIn("critic",[r["role"] for r in method["usage"]["by_role"]])
            profiles={p["id"]:p for p in method["model_settings"]}
            self.assertEqual(profiles["other"]["policy"]["reasoning_effort"],"low")
            self.assertEqual(profiles["lmstudio"]["policy"]["reasoning_effort"],"default")

    def test_designer_writer_uses_saved_assignment_and_preserves_usage(self):
        with patch.dict(os.environ, CALDER_MODEL="test-model"):
            key = self.graph(models=dict(writer="lmstudio"), prompt="Focus on dispatch dates.")
            self.writer.side_effect = None
            self.writer.return_value = dict(content=json.dumps(dict(claims=[dict(text=FACT, citations=[1])])),
                                            model="test-model", profile="lmstudio", usage=dict(total_tokens=31), cost_usd=0)
            report = self.evaluate(key, profile_revision=providers.revision())
            self.assertIn("Focus on dispatch dates.", str(self.writer.call_args.args[1]))
            self.assertEqual(report["usage"]["total"], 31)
            self.assertEqual(report["usage"]["by_role"][0]["role"], "writer")
            self.assertTrue(report["methods"][0]["rows"][0]["completed"])
            self.writer.side_effect = ValueError("private model error")
            report = self.evaluate(key, profile_revision=providers.revision())
            self.assertEqual(report["usage"]["errors"], 1)
            self.assertEqual(report["methods"][0]["rows"][0]["status"], "failed")
            self.assertNotIn("private model error", str(report))
