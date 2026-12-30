"""Isolated team execution and activity checks, with no external model requests."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import unittest
from unittest.mock import patch

from calder import storage
from calder.testing import workspace
from calder import teams, telemetry, providers, operations
from calder.lab import Workbench, sample

QUESTION = "How many projectors are ready at Harbor Depot?"


class TeamCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_ACCOUNTS="",CALDER_MODEL="",CALDER_OLLAMA_MODEL="",
                                     CALDER_PROVIDERS_JSON="[]",CALDER_MCP_URL="",CALDER_MCP_TOOLS=""))
        self.database=self.enterContext(workspace())
        self.lab=Workbench(self.database)
        self.owner=operations.Owner("sample",self.database)
        self.uid=self.agent()
        self.first=dict(id="first",kind="agent",ref=self.uid,yes="end")

    def do(self,action,**data):
        return teams.handle(self.lab,self.owner,dict(action=action,project="atlas",**data))

    def agent(self,**options):
        return self.do("save",kind="agent",spec=options)["id"]

    def start(self,*nodes,limit=20,question=QUESTION,**options):
        return self.do("start",spec=dict(nodes=list(nodes),limit=limit),question=question,
                       profile_revision=providers.revision(),**options)["id"]

    def finish(self,key):
        for _ in range(65):
            if not teams.tick(self.database):
                break
        else:
            self.fail("Unbounded loop")
        return self.do("get",id=key)

    def test_mismatched_order_from_a_tool_cannot_answer(self):
        ref=self.agent(tools=["mcp"],mcp="stock",arguments={"order":"SO-318"})
        with patch("calder.mcp.enabled",return_value=True),patch("calder.mcp.revision",return_value="a"),patch(
                "calder.mcp.call",return_value={"order":"SO-318","count":8}):
            result=self.finish(self.start(dict(self.first,ref=ref),question="Where is SO-103?",mcp_revision="a"))
            self.assertFalse(result["result"]["supported"])
            self.assertFalse(result["result"]["cited"])

    def test_connector_revision_is_required_for_an_https_source(self):
        with patch.dict(os.environ,CALDER_CONNECTOR_URL="https://example.invalid/v1",CALDER_CONNECTOR_FILE="",
                        CALDER_CONNECTOR_TOKEN="local-testing"):
            with patch("calder.operations._download",return_value=b"[]") as fetch:
                with self.assertRaisesRegex(ValueError,"Connector changed"):
                    self.start(self.first,source="connector",connector_revision="stale")
                fetch.assert_not_called()

    def test_version_is_frozen(self):
        key=self.start(self.first)
        self.agent(name="Edited researcher",filter="absent")
        run=self.finish(key)
        self.assertEqual(run["status"],"finished")
        self.assertIn("DEPOT",run["result"]["cited"])
        self.assertEqual(run["history"][0]["agent"],"Research analyst")
        self.assertNotIn("case",run)
        self.assertNotIn("mcp",run)

    def test_denied_and_missing_evidence(self):
        key=self.start(self.first,question="Who approved order SO-7717?")
        self.assertFalse(self.finish(key)["result"]["supported"])
        self.owner.role="viewer"
        with self.assertRaisesRegex(ValueError,"permission"):
            self.agent()
        with self.assertRaisesRegex(ValueError,"permission"):
            self.start(self.first)

    def test_invalid_capabilities_and_target(self):
        for settings in [dict(tools=["exec"]),dict(tools=[]),dict(limit=True),dict(model="unknown"),
                         dict(tools=["mcp"],mcp="call",arguments=[])]:
            with self.assertRaises(ValueError):
                self.agent(**settings)
        for nodes in [[dict(self.first,yes="nowhere")],[self.first,dict(self.first,id="unreachable")],
                      [self.first,self.first],[dict(self.first,kind="unknown")],
                      [dict(self.first,ref="unavailable")]]:
            with self.assertRaises(ValueError):
                self.start(*nodes)

    def test_dynamic_delegation_and_nested_return(self):
        expert=self.agent(name="Stock analyst",keywords="projectors, Harbor, Depot")
        child=dict(name="Stock lookup",nodes=[dict(id="route",kind="delegate",choices=[self.uid,expert],yes="end")])
        ref=self.do("save",kind="flow",spec=child)["id"]
        key=self.start(dict(id="sub",kind="team",ref=ref,yes="check"),
                       dict(id="check",kind="condition",when="citations",value=1,yes="end",no="sub"))
        trace=self.finish(key)["history"]
        self.assertEqual([r["node"] for r in trace],["sub","route","check"])
        self.assertEqual(trace[1]["agent"],"Stock analyst")
        self.assertEqual(trace[1]["depth"],1)
        self.assertTrue(trace[2]["matched"])

    def test_conditional_loop_and_hard_stop(self):
        result=self.finish(self.start(dict(self.first,yes="gate"),
            dict(id="gate",kind="condition",when="visits",value=2,yes="end",no="first")))
        self.assertEqual(result["status"],"finished")
        self.assertEqual([s["visit"] for s in result["history"]],[1,1,2,2])
        result=self.finish(self.start(dict(self.first,yes="first"),limit=2))
        self.assertEqual(result["status"],"limited")
        self.assertEqual(len(result["history"]),3)
        self.assertEqual(self.do("monitor")["summary"]["failures"],1)

    def test_review_survives_reopen_reject_and_retry(self):
        key=self.start(dict(self.first,yes="gate"),dict(id="gate",kind="review",yes="end",no="first"))
        self.assertEqual(self.finish(key)["status"],"review")
        self.lab=Workbench(self.database)
        self.do("continue",id=key,step=2,accept=False,guidance="Look again.")
        self.assertEqual(self.finish(key)["status"],"review")
        with self.assertRaises(ValueError):
            self.do("continue",id=key,step=2,accept=True)
        self.do("continue",id=key,step=4,accept=True)
        result=self.do("get",id=key)
        self.assertEqual(result["status"],"finished")
        self.assertEqual(result["history"][1]["guidance"],"Look again.")

    def test_scheduled_resume_rechecks_owner(self):
        key=self.start(dict(id="pause",kind="wait",seconds=1,yes="first"),self.first)
        self.assertEqual(self.finish(key)["status"],"sleeping")
        with patch("calder.teams.time",return_value=9000000000),patch("calder.operations.resolve",return_value=None):
            result=self.finish(key)
        self.assertEqual(result["status"],"failed")
        self.assertFalse(result["result"])

    def test_delayed_resume_exactly_once(self):
        key=self.start(dict(id="pause",kind="wait",seconds=1,yes="first"),self.first)
        self.assertEqual(self.finish(key)["status"],"sleeping")
        with patch("calder.teams.time",return_value=9000000000):
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sum(pool.map(teams.tick,[self.database]*2)),1)
        result=self.finish(key)
        self.assertEqual([s["kind"] for s in result["history"]],["wait","agent"])

    def test_cancel_and_scope(self):
        key=self.start(self.first)
        self.owner=operations.Owner("stranger",self.database)
        for action in ("cancel","get"):
            with self.assertRaises(ValueError):
                self.do(action,id=key)
        self.assertFalse(self.do("index")["runs"])
        with self.assertRaises(ValueError):
            self.start(self.first)
        self.owner=operations.Owner("sample",self.database)
        self.do("cancel",id=key)
        self.assertEqual(self.finish(key)["status"],"cancelled")

    def test_interrupted_model_step_will_not_be_replayed(self):
        key=self.start(self.first)
        with storage.connect(self.database) as db:
            self.assertIsNotNone(teams.claim(db))
        with patch("calder.teams.time",return_value=9000000000):
            result=self.finish(key)
        self.assertEqual(result["status"],"failed")
        self.assertIn("interrupted",result["history"][0]["error"])

    def test_remote_requires_consent_before_start(self):
        profile=dict(id="mock",provider="Test",model="example",label="Demo",base_url="https://example.invalid/v1")
        with patch.dict(os.environ,CALDER_PROVIDERS_JSON=json.dumps([profile])):
            ref=self.agent(model="mock")
            with self.assertRaisesRegex(ValueError,"remote"):
                self.start(dict(self.first,ref=ref))

    def test_declined_answer_retains_sources_without_citations(self):
        model_output=dict(content='{"claims":null}',model="local",profile="lmstudio",usage={},cost_usd=0)
        with patch.dict(os.environ,CALDER_MODEL="local"),patch("calder.providers._send",return_value=model_output):
            ref=self.agent(model="lmstudio")
            result=self.finish(self.start(dict(self.first,ref=ref)))["result"]
            self.assertFalse(result["supported"])
            self.assertTrue(result["sources"])
            self.assertEqual(result["cited"],[])
            self.assertIn("do not answer",result["answer"])

    def test_team_quote_policy_preserves_guidance_and_requires_original_text(self):
        agent=dict(teams.DEFAULT_AGENT, model="writer", personality="Careful analyst",
                   filter="Depot stock ledger", limit=1)
        state=dict(question=QUESTION, case=sample("atlas",QUESTION), result={}, tips="Verify the stock.",
                   used=0, calls=0, spent=0)
        def run():
            return teams.run_agent(None,self.owner,"atlas",state,agent,dict(tools=[]),[])
        profile=dict(id="writer", provider="Test", model="example", label="Quote",
                     base_url="http://127.0.0.1:1234/v1", writer_mode="quote",
                     reasoning_default=True, reasoning_tokens=512)
        with patch.dict(os.environ,CALDER_PROVIDERS_JSON=json.dumps([profile])), patch.object(providers,"chat") as chat:
            chat.return_value=dict(content='{"quote":true}')
            result=run()
            self.assertEqual(chat.call_args.args[0], "writer")
            self.assertEqual(chat.call_args.kwargs["max_tokens"], 64+512)
            self.assertTrue(result["supported"])
            self.assertEqual(result["answer"],"Harbor Depot has eight Lumiere projectors ready. [1]")
            self.assertIn("Careful analyst",str(chat.call_args.args[1]))
            self.assertIn(state["tips"],str(chat.call_args.args[1]))
            self.assertEqual(chat.call_args.kwargs["response_format"]["json_schema"]["name"],"quotation")
            chat.return_value=dict(content='{"quote":false}')
            self.assertFalse(run()["supported"])
            agent.update(filter="",limit=3)
            chat.return_value=dict(content=json.dumps(dict(claims=[dict(
                text="Harbor Depot has 8 Lumiere projectors ready.", citations=[1])])))
            with self.assertRaisesRegex(ValueError,"verbatim"):
                run()
            self.assertEqual(chat.call_args.kwargs["response_format"]["json_schema"]["name"],"cited_answer")
            chat.return_value=dict(content=json.dumps(dict(claims=[dict(
                text="Harbor Depot has eight Lumiere projectors ready.", citations=[1])])))
            self.assertTrue(run()["supported"])

    def test_role_and_guidance_reach_writer_and_unsupported_amount_is_withheld(self):
        model_output=dict(content=json.dumps(dict(claims=[dict(text="There are 999 projectors.",citations=[1])])),
                          model="local",profile="lmstudio",usage=dict(total_tokens=92),cost_usd=0)
        with patch.dict(os.environ,CALDER_MODEL="local"),patch("calder.providers._send",return_value=model_output) as writer:
            ref=self.agent(model="lmstudio",personality="Patient specialist",instructions="Cite the count.")
            key=self.start(dict(self.first,ref=ref))
            result=self.finish(key)
            self.assertIn("Patient specialist",str(writer.call_args.args[1]))
            self.assertNotIn("999",result["result"]["answer"])
            self.assertFalse(result["result"]["supported"])
            self.assertEqual(self.do("monitor")["usage"]["tokens"],92)

    def test_token_measurement_is_private_ephemeral_and_scoped(self):
        with telemetry.measure(self.database,self.owner,"atlas","team"):
            telemetry.event(dict(type="delta",text="Visible output"))
            mine=telemetry.active(self.database,self.owner,"atlas")
            self.assertEqual(mine[0]["output"],"Visible output")
            self.assertIsNotNone(mine[0]["first_ms"])
            self.assertFalse(telemetry.active(self.database,self.owner,"other"))
            self.assertFalse(telemetry.active(self.database,"other","atlas"))
            user=operations.Owner("sample",self.database,accounts=self.enterContext(workspace()))
            self.assertFalse(telemetry.active(self.database,user,"atlas")[0]["output"])
        result=self.do("monitor",days=1)
        self.assertEqual(result["summary"]["count"],1)
        self.assertNotIn("Visible output",str(result))

    def test_mcp_revocation_and_policy_prevent_execution(self):
        ref=self.agent(tools=["mcp"],mcp="stock",arguments={"order":"SO-318"})
        with patch("calder.mcp.enabled",return_value=True),patch("calder.mcp.revision",return_value="a"),patch("calder.mcp.call") as call:
            key=self.start(dict(self.first,ref=ref),mcp_revision="a")
            with patch("calder.mcp.revision",return_value="b"):
                self.assertEqual(self.finish(key)["status"],"failed")
            call.assert_not_called()

    def test_filter_only_affects_assigned_documents(self):
        ref=self.agent(filter="Harbor Depot stock ledger")
        result=self.finish(self.start(dict(self.first,ref=ref)))
        self.assertEqual(result["result"]["cited"],["DEPOT"])
