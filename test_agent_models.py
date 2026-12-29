"""Role routing, genuine native function exchanges, streaming and review boundaries."""
from copy import deepcopy
import json
import os
import unittest
from unittest.mock import patch

from calder.local import complete, parse_claims, render_claims
from calder.runtime import Team, configuration


QUESTION="When does the museum close?"
DOCS=[dict(id="N",title="Museum hours",text="The museum closes at 7 pm.")]
ANSWER=dict(claims=[dict(text=DOCS[0]["text"],citations=[1])])


def response(obj=None,tool=None):
    return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(obj) if obj else "",
                              tool_calls=[tool] if tool else []))],
                            usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15))).encode()


def choose(name="search",arguments="{}",call_id="invoke_1"):
    return dict(id=call_id,type="function",function=dict(name=name,arguments=arguments))


def calls(state):
    return [c for step in state["events"] for c in step["calls"]]


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,dict(CALDER_MODEL="test-planner",
            CALDER_OLLAMA_MODEL="test-writer",CALDER_PROVIDERS_JSON="")))
        self.client=self.enterContext(patch("calder.providers.HTTPConnection")).return_value
        self.reply=self.client.getresponse.return_value
        self.reply.status=200
        self.reply.getheader.return_value="application/json"
        self.events=[]
        self.team=Team(DOCS,inference=complete,on_event=self.events.append)

    def test_native_request_and_response_are_paired_through_a_checkpoint(self):
        self.reply.read.side_effect=[response(tool=choose()),response(ANSWER),
                                     response(dict(supported=True,unsupported=[]))]
        config=dict(model=True,order=["search","recall"],
                    models=dict(coordinator="lmstudio",writer="ollama",reviewer="lmstudio"))
        initial=self.team.start(QUESTION,config)
        planned=self.team.advance(initial)
        state=json.loads(json.dumps(planned))
        while state["status"]=="running":
            state=self.team.advance(state)
        models=[c for c in calls(state) if c["kind"]=="model"]
        self.assertEqual([m["outputs"]["profile"] for m in models],["lmstudio","ollama","lmstudio"])
        self.assertEqual([m["role"] for m in models],["coordinator","writer","reviewer"])
        self.assertTrue(all(m["outputs"]["usage"]["total_tokens"]==15 for m in models))
        invocation=next(c for c in calls(state) if c["name"]=="documents.search")
        self.assertEqual(invocation["tool_call_id"],"invoke_1")
        self.assertEqual(invocation["invocation"],choose())
        self.assertEqual(invocation["outputs"]["results"],self.team.search(QUESTION))
        schedule,writer,reviewer=[json.loads(r.args[2]) for r in self.client.request.call_args_list]
        self.assertEqual({t["function"]["name"] for t in schedule["tools"]},{"search","recall"})
        self.assertTrue(all(not t["function"]["parameters"]["additionalProperties"] for t in schedule["tools"]))
        self.assertEqual(writer["response_format"]["json_schema"]["name"],"cited_answer")
        self.assertEqual(reviewer["response_format"]["json_schema"]["name"],"claim_review")
        request=next(m for m in writer["messages"] if m["role"]=="assistant")
        result=next(m for m in writer["messages"] if m["role"]=="tool")
        self.assertEqual(request["tool_calls"],[choose()])
        self.assertEqual(result["tool_call_id"],"invoke_1")
        self.assertEqual(json.loads(result["content"]),invocation["tool_result"])
        self.assertEqual(state["status"],"answered")
        self.assertEqual(state["answer"],"The museum closes at 7 pm. [1]")
        streamed=[e for e in self.events if e["type"]=="delta"]
        self.assertEqual(streamed[0]["text"],json.dumps(ANSWER))
        self.assertEqual(streamed[0]["role"],"writer")
        tool_delta=next(e for e in self.events if e["type"]=="tool_delta")
        self.assertEqual(tool_delta["tool_call_id"],"invoke_1")
        self.assertEqual(tool_delta["id"],models[0]["id"])
        self.assertEqual(len([e for e in self.events if e["type"]=="step_end"]),len(state["events"]))
        ends=[e for e in self.events if e["type"]=="call_end"]
        self.assertEqual(len(ends),len(calls(state)))
        self.assertEqual(next(e["tool_call_id"] for e in ends if e["name"]=="documents.search"),"invoke_1")
        # Resuming at the tool should reuse the saved coordinator invocation.
        self.reply.read.side_effect=[response(ANSWER),response(dict(supported=True,unsupported=[]))]
        resumed=self.team.resume(state,2)
        while resumed["status"]=="running":
            resumed=self.team.advance(resumed)
        self.assertEqual(resumed["answer"],state["answer"])
        self.assertEqual(self.client.request.call_count,5)

    def test_scheduling_observes_real_tool_outputs_and_omits_memory_text(self):
        self.team=Team(DOCS,facts="Open daily.",inference=complete)
        self.reply.read.side_effect=[response(tool=choose("recall")),
            response(tool=choose("record",call_id="invoke_2")),response(ANSWER)]
        state=self.team.run(QUESTION,dict(model=True),memories=[dict(text="private sample",kind="procedural")])
        self.assertEqual([e["key"] for e in state["events"][:4]],["plan","recall","record","search"])
        second=json.loads(self.client.request.call_args_list[1].args[2])
        tool=next(m for m in second["messages"] if m["role"]=="tool")
        self.assertEqual(json.loads(tool["content"])["recalled"],1)
        self.assertNotIn("private sample",json.dumps(second))
        self.assertNotIn("graph",[t["function"]["name"] for t in second["tools"]])

    def test_invalid_native_requests_never_reach_document_tools(self):
        cases=[choose("graph"),choose("undeclared"),choose(arguments='{"query":"Override"}'),
               choose(arguments="[]"),choose(arguments="malformed")]
        for command in cases:
            with self.subTest(command=command),patch.object(self.team,"search") as search:
                self.reply.read.return_value=response(tool=command)
                initial=self.team.start(QUESTION,dict(model=True,order=["search"]))
                state=self.team.advance(initial,capture_errors=True)
                self.assertEqual(state["status"],"failed")
                self.assertEqual(calls(state)[-1]["status"],"error")
                search.assert_not_called()

    def test_coordinator_does_not_dispatch_grouped_tool_requests(self):
        tools=[choose(),choose("recall",call_id="invoke_2")]
        self.reply.read.return_value=json.dumps(dict(choices=[dict(message=dict(tool_calls=tools))])).encode()
        with patch.object(self.team,"search") as search:
            initial=self.team.start(QUESTION,dict(model=True,order=["search","recall"]))
            state=self.team.advance(initial,capture_errors=True)
            self.assertEqual(state["status"],"failed")
            self.assertEqual(calls(state)[-1]["status"],"error")
            search.assert_not_called()

    @patch("calder.lmstudio.reasoning_enabled",return_value=True)
    def test_unfinished_coordinator_never_executes_a_tool(self, _):
        self.reply.read.return_value=json.dumps(dict(choices=[dict(finish_reason="length",
            message=dict(reasoning_content="private",tool_calls=[choose()]))],
            usage=dict(completion_tokens=2240))).encode()
        with patch.object(self.team,"search") as search:
            initial=self.team.start(QUESTION,dict(model=True,order=["search"],models=dict(coordinator="lmstudio")))
            state=self.team.advance(initial,capture_errors=True)
            self.assertEqual(state["status"],"failed")
            self.assertIn("token limit",state["error"])
            self.assertNotIn("private",json.dumps(state))
            self.assertEqual(calls(state)[-1]["inputs"]["request"]["max_tokens"],2240)
            self.assertEqual(calls(state)[-1]["outputs"]["usage"]["completion_tokens"],2240)
            search.assert_not_called()

    def test_explicit_abstention_skips_reviewer_and_verbatim_repair(self):
        self.reply.read.side_effect=[response(dict(claims=None))]
        state=self.team.run(QUESTION,dict(model=True,models=dict(coordinator="",reviewer="lmstudio")))
        self.assertEqual(state["status"],"abstained")
        self.assertEqual([e["key"] for e in state["events"]][-2:],["write","stop"])
        self.assertEqual(self.client.request.call_count,1)
        self.assertEqual(state["evidence"]["cited"],[])
        self.assertNotIn("7 pm",state["answer"])

    def test_reviewer_can_veto_a_passing_claim_and_then_abstain(self):
        rejected=response(dict(supported=False,unsupported=[1]))
        self.reply.read.side_effect=[rejected,rejected]
        state=self.team.run(QUESTION,dict(model=True,models=dict(coordinator="",writer="",reviewer="ollama")))
        self.assertEqual(state["status"],"abstained")
        self.assertEqual([e["key"] for e in state["events"]].count("repair"),1)
        self.assertFalse(state["audit"]["claims"][0]["supported"])
        self.assertTrue(all(c["outputs"]["passed"] for c in calls(state) if c["name"]=="citations.audit"))

    def test_invented_quantity_cannot_be_approved_by_a_model(self):
        wrong=deepcopy(ANSWER)
        wrong["claims"][0]["text"]="The museum closes at 9 pm."
        self.reply.read.side_effect=[response(wrong),response(dict(supported=True,unsupported=[]))]
        state=self.team.run(QUESTION,dict(model=True,models=dict(coordinator="",reviewer="lmstudio")))
        self.assertEqual(state["answer"],render_claims(ANSWER))
        self.assertEqual(state["status"],"answered")
        self.assertEqual([c["name"] for c in calls(state) if c["kind"]=="model"],["model.write","model.review"])
        self.assertEqual(sum(e["key"]=="repair" for e in state["events"]),1)

    def test_profile_validation_and_offline_mode(self):
        for models in (None,[],{"unknown":"x"},{"writer":False},{"reviewer":2}):
            with self.subTest(models=models),self.assertRaises(ValueError):
                configuration(dict(models=models))
        for models in ({"writer":"missing"},{"coordinator":"","writer":"","reviewer":""}):
            with self.assertRaises(ValueError):
                self.team.run(QUESTION,dict(model=True,models=models))
        self.assertEqual(self.team.run(QUESTION,dict(models={"writer":"ollama"}))["status"],"answered")
        with patch.dict(os.environ,dict(CALDER_MODEL="",CALDER_OLLAMA_MODEL="",
            CALDER_PROVIDERS_JSON=json.dumps([dict(id="remote",provider="Mock",label="Hosted",model="a",
                                                  base_url="https://example.invalid/v1")]))):
            with self.assertRaises(ValueError):
                self.team.run(QUESTION,dict(model=True))
        self.client.request.assert_not_called()

    def test_ambiguous_or_invalid_claims_do_not_pass_validation(self):
        self.assertEqual(parse_claims(json.dumps(ANSWER),1),ANSWER)
        for claim in (dict(text="OK",citations=[True]),dict(text="OK",citations=[]),
                      dict(text="OK",citations=[2]),dict(text="OK",citations=[1,1]),
                      dict(text="OK [1]",citations=[1]),dict(text="OK\nNO",citations=[1]),
                      dict(text="OK",citations=[1],extra="unknown")):
            with self.subTest(claim=claim),self.assertRaises(ValueError):
                parse_claims(json.dumps(dict(claims=[claim])),1)
        with self.assertRaises(ValueError):
            parse_claims('{"claims":[],"claims":[]}',1)
