"""Role routing, genuine native function exchanges, streaming and review boundaries."""
from copy import deepcopy
from contextvars import ContextVar
import json
import os
from threading import Barrier
import unittest
from unittest.mock import patch

from calder import lmstudio
from calder.judging import judge
from calder.local import complete, parse_claims, render_claims
from calder.runtime import Team, configuration
from calder.usage import measured


QUESTION="When does the museum close?"
DOCS=[dict(id="N",title="Museum hours",text="The museum closes at 7 pm.")]
ANSWER=dict(claims=[dict(text=DOCS[0]["text"],citations=[1])])
AFTER_RECORD=dict(claims=[dict(text=DOCS[0]["text"],citations=[2])])


def response(obj=None,tool=None):
    tools=tool if isinstance(tool,list) else [tool] if tool else []
    return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(obj) if obj else "",
                              tool_calls=tools))],
                            usage=dict(prompt_tokens=10,completion_tokens=5,total_tokens=15))).encode()


def choose(name="search",arguments="{}",call_id="invoke_1"):
    return dict(id=call_id,type="function",function=dict(name=name,arguments=arguments))


def profile(**settings):
    return dict(CALDER_PROVIDERS_JSON=json.dumps([dict(id="custom",label="Custom",provider="Test",
        model="arbitrary-model",base_url="http://127.0.0.1:1234/v1",**settings)]))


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

    @patch.dict(os.environ,profile(tool_choice="required",parallel_tools="parallel",writer_mode="quote"))
    def test_tool_policy_applies_only_to_schedule_and_writer_uses_its_own_contract(self):
        team=Team(DOCS,facts="Open daily.",inference=complete)
        self.reply.read.side_effect=[response(tool=choose()),
            response(tool=choose("record",call_id="invoke_2")),response(AFTER_RECORD),
            response(dict(supported=True,unsupported=[]))]
        state=team.run(QUESTION,dict(model=True,models=dict(coordinator="custom",writer="custom",reviewer="custom")))
        self.assertEqual(state["status"],"answered")
        requests=[json.loads(r.args[2]) for r in self.client.request.call_args_list]
        self.assertEqual([r.get("tool_choice") for r in requests],["required","required",None,None])
        self.assertEqual([r.get("parallel_tool_calls") for r in requests],[True,True,None,None])
        self.assertEqual([r["max_tokens"] for r in requests],[192,192,640,192])
        self.assertIn("verbatim",requests[2]["messages"][0]["content"])
        self.assertNotIn("search",[t["function"]["name"] for t in requests[1]["tools"]])

    @patch.dict(os.environ,profile(writer_mode="quote"))
    def test_single_sentence_writer_can_correct_a_premise_or_abstain(self):
        sentence="Parkside repairs cost $145 after acceptance."
        evidence=[dict(ref=1,text=sentence)]
        payload=dict(question="I heard Parkside repairs cost $210. What price is on file?",evidence=evidence)
        self.reply.read.side_effect=[response(dict(quote=True)),response(dict(quote=False)),
                                     response(dict(quote=1)),response(dict(quote="true")),response(ANSWER)]
        self.assertEqual(complete("write",payload,profile="custom"),sentence+" [1]")
        request=json.loads(self.client.request.call_args.args[2])
        self.assertEqual(request["max_tokens"],64)
        schema=request["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"],{"quote":{"type":"boolean"}})
        self.assertEqual(complete("write",payload,profile="custom"),"")
        for _ in range(3):
            with self.assertRaises(ValueError):
                complete("write",payload,profile="custom")
        self.assertEqual(self.client.request.call_count,5)

    @patch.dict(os.environ,profile(writer_mode="quote"))
    def test_quotation_preserves_multi_claim_evidence_and_requires_exact_text(self):
        self.reply.read.return_value=response(dict(claims=None))
        for texts in (["One.", "Two."], ["One. Two."], ["A"*241], ["First\nSecond"], ["Already cited [1]."]):
            with self.subTest(texts=texts):
                evidence=[dict(ref=i,text=s) for i,s in enumerate(texts,1)]
                complete("write",dict(question=QUESTION,evidence=evidence),profile="custom")
                request=json.loads(self.client.request.call_args.args[2])
                items=request["response_format"]["json_schema"]["schema"]["properties"]["claims"]["anyOf"][0]
                self.assertEqual(items["maxItems"],8)
                self.assertNotIn("enum",items["items"]["properties"]["text"])
        self.reply.read.return_value=response(ANSWER)
        with self.assertRaisesRegex(ValueError,"verbatim"):
            complete("write",dict(question=QUESTION,evidence=[dict(text="The gallery shuts at 7 pm."),DOCS[0]]),profile="custom")

    def test_rejected_writer_keeps_usage_and_fixed_diagnostics_without_private_output(self):
        secret="private-reply-marker"
        for text,finish,message in [(secret,"stop","invalid JSON"),
                (json.dumps(dict(claims=[dict(text=secret,citations=[2])])),"stop","citation numbers"),
                (json.dumps(dict(claims=[dict(text=secret+" [1]",citations=[1])])),"stop","inside claim text"),
                (secret,"length","token limit")]:
            with self.subTest(message=message):
                self.reply.read.return_value=json.dumps(dict(choices=[dict(finish_reason=finish,
                    message=dict(content=text))],usage=dict(completion_tokens=41))).encode()
                state=self.team.start(QUESTION,dict(model=True,models=dict(coordinator="",writer="lmstudio")))
                while state["status"]=="running":
                    state=self.team.advance(state,capture_errors=True)
                self.assertEqual(state["status"],"failed")
                self.assertIn(message,state["error"])
                self.assertNotIn(secret,json.dumps(state))
                row=calls(state)[-1]
                self.assertEqual(row["outputs"]["usage"]["completion_tokens"],41)
                self.assertEqual(row["outputs"]["finish_reason"],finish)
                self.assertEqual(row["attempts"],1)
        self.assertEqual(self.client.request.call_count,4)

    def test_writer_connection_failure_is_separate_from_rejected_output(self):
        self.client.request.side_effect=OSError("private-transport-marker")
        state=self.team.start(QUESTION,dict(model=True,models=dict(coordinator="",writer="lmstudio")))
        while state["status"]=="running":
            state=self.team.advance(state,capture_errors=True)
        self.assertEqual(state["status"],"failed")
        self.assertIn("server connection",state["error"])
        self.assertNotIn("private-transport-marker",json.dumps([state,self.events]))
        self.assertEqual(self.client.request.call_count,1)

    def test_invalid_native_requests_never_reach_document_tools(self):
        cases=[choose("graph"),choose("undeclared"),choose(arguments='{"query":"Override"}'),
               choose(arguments="[]"),choose(arguments="malformed")]
        for command in cases:
            with self.subTest(command=command),patch.object(self.team,"_retrieve") as search:
                self.reply.read.return_value=response(tool=command)
                initial=self.team.start(QUESTION,dict(model=True,order=["search"]))
                state=self.team.advance(initial,capture_errors=True)
                self.assertEqual(state["status"],"failed")
                self.assertEqual(calls(state)[-1]["status"],"error")
                search.assert_not_called()

    def test_parallel_turn_joins_real_calls_and_replays_as_one_request(self):
        commands=[choose(),choose("recall",call_id="invoke_2")]
        self.reply.read.side_effect=[response(tool=commands),response(ANSWER),response(ANSWER),response(ANSWER)]
        planned=self.team.advance(self.team.start(QUESTION,dict(model=True,order=["recall","search"])))
        self.assertEqual(planned["events"][0]["next_tools"],["search","recall"])
        full=deepcopy(planned)
        full["events"]=[{}]*12+full["events"]
        with self.assertRaisesRegex(ValueError,"step budget"):
            self.team.advance(full)
        original=deepcopy(planned)
        # A sequential implementation cannot pass this rendezvous.
        ready=Barrier(2,timeout=3)
        token=ContextVar("request")
        token.set("bound")
        perform=self.team._perform
        def together(s,key,log):
            self.assertEqual(token.get(),"bound")
            ready.wait()
            return perform(s,key,log)
        with patch.object(self.team,"_perform",side_effect=together):
            state=self.team.advance(json.loads(json.dumps(planned)))
        self.assertEqual(original,planned)
        self.assertEqual(state["next"],"write")
        self.assertEqual([e["key"] for e in state["events"]],["plan","search","recall"])
        while state["status"]=="running":
            state=self.team.advance(state)
        trace=self.team.trace(state)
        spans=trace["spans"]
        self.assertEqual([s["parents"] for s in spans],[[],["1"],["1"],["2","3"],["4"]])
        self.assertLess(max(s["start_ms"] for s in spans[1:3]),min(s["start_ms"]+s["ms"] for s in spans[1:3]))
        self.assertEqual(len({r["id"] for r in calls(state)}),len(calls(state)))
        self.assertEqual([r["invocation"] for r in calls(state) if "invocation" in r],commands)
        self.assertCountEqual([e["tool_call_id"] for e in self.events
                              if e["type"]=="call_end" and "tool_call_id" in e],["invoke_1","invoke_2"])
        case=dict(question=QUESTION,expected=["N"],reference=DOCS[0]["text"],required_tools=["search","recall"])
        self.assertTrue(judge(case,state)["completed"])
        broken=deepcopy(state)
        broken["events"][2]["calls"][0]["tool_call_id"]="wrong"
        score=judge(case,broken)
        self.assertEqual(score["tools"],.5)
        self.assertFalse(score["completed"])
        resumed=self.team.resume(json.loads(json.dumps(state)),3)
        self.assertEqual(resumed["resumed_at"],2)
        while resumed["status"]=="running":
            resumed=self.team.advance(resumed)
        self.assertEqual(len(measured(self.team.trace(resumed)["spans"])),1)
        resumed=self.team.resume(json.loads(json.dumps(state)),4)
        with patch.object(self.team,"_retrieve",side_effect=AssertionError("repeated search")):
            while resumed["status"]=="running":
                resumed=self.team.advance(resumed)
        self.assertEqual(self.client.request.call_count,4)
        self.assertNotIn("parallel_tool_calls",json.loads(self.client.request.call_args_list[0].args[2]))
        for request in self.client.request.call_args_list[1:]:
            messages=json.loads(request.args[2])["messages"]
            self.assertEqual([m["role"] for m in messages],["system","user","assistant","tool","tool","user"])
            self.assertEqual(messages[2]["tool_calls"],commands)
            self.assertEqual([m["tool_call_id"] for m in messages[3:5]],["invoke_1","invoke_2"])
            self.assertEqual(json.loads(messages[3]["content"])["results"][0]["id"],"N")

    def test_memory_precedes_search_and_graph_follows_search(self):
        team=Team(DOCS,facts="Open daily.",inference=complete)
        commands=[choose("record"),choose("recall",call_id="invoke_2")]
        self.reply.read.side_effect=[response(tool=commands),response(AFTER_RECORD)]
        state=team.run(QUESTION,dict(model=True),memories=[dict(kind="procedural",text="private search=graph")])
        self.assertEqual([e["key"] for e in state["events"]],["plan","record","recall","search","graph","write","audit"])
        self.assertEqual(state["method"],"graph")
        schedule,writer=[json.loads(r.args[2]) for r in self.client.request.call_args_list]
        self.assertEqual({t["function"]["name"] for t in schedule["tools"]},{"recall","record"})
        self.assertNotIn("private search",json.dumps(writer))
        self.assertEqual([m["name"] for m in writer["messages"] if m["role"]=="tool"],["record","recall"])
        self.assertEqual(state["facts"],"Open daily.")
        self.assertEqual(state["recall"][0]["kind"],"procedural")
        self.assertEqual(state["events"][4]["output"]["seeds"],["N"])
        self.assertEqual(judge(dict(question=QUESTION,expected=["N"]),state)["planning"],1)

    def test_two_groups_use_prior_results_and_do_not_reuse_request_ids(self):
        team=Team(DOCS,facts="Open daily.",inference=complete)
        initial=[choose("recall"),choose("search",call_id="invoke_2")]
        following=[choose("graph",call_id="invoke_3"),choose("record",call_id="invoke_4")]
        self.reply.read.side_effect=[response(tool=initial),response(tool=following),response(AFTER_RECORD)]
        state=team.run(QUESTION,dict(model=True,mode="graph"))
        self.assertEqual([e["key"] for e in state["events"]],["plan","recall","search","graph","record","write","audit"])
        self.assertEqual([s["parents"] for s in team.trace(state)["spans"]][3:6],[["2","3"],["2","3"],["4","5"]])
        _,second,writer=[json.loads(r.args[2]) for r in self.client.request.call_args_list]
        self.assertEqual([m["tool_calls"] for m in second["messages"] if m["role"]=="assistant"],[initial])
        self.assertEqual([m["tool_calls"] for m in writer["messages"] if m["role"]=="assistant"],[initial,following])
        self.assertEqual(judge(dict(question=QUESTION,expected=["N"]),state)["planning"],1)
        self.reply.read.side_effect=[response(tool=initial),response(tool=choose("record"))]
        state=team.advance(team.start(QUESTION,dict(model=True,mode="graph")))
        state=team.advance(state,capture_errors=True)
        self.assertEqual(state["status"],"failed")
        self.assertNotIn("case.read",[r["name"] for r in calls(state)])

    def test_invalid_group_is_rejected_in_full(self):
        for second in [choose("recall"),choose(call_id="other"),choose("graph",call_id="other"),
                       choose("recall",call_id="other",arguments='{"private":"override"}')]:
            with self.subTest(second=second),patch.object(self.team,"_retrieve") as search:
                self.reply.read.return_value=response(tool=[choose(),second])
                state=self.team.advance(self.team.start(QUESTION,dict(model=True)),capture_errors=True)
                self.assertEqual(state["status"],"failed")
                self.assertNotIn("override",json.dumps(state))
                self.assertFalse(any(r.get("tool_call_id") for r in calls(state)))
                search.assert_not_called()

    @patch.dict(os.environ,profile(parallel_tools="serial"))
    def test_serial_policy_rejects_unexpected_parallel_calls(self):
        self.reply.read.return_value=response(tool=[choose(),choose("recall",call_id="two")])
        initial=self.team.start(QUESTION,dict(model=True,models=dict(coordinator="custom")))
        failed=self.team.advance(initial,capture_errors=True)
        request=json.loads(self.client.request.call_args.args[2])
        self.assertFalse(request["parallel_tool_calls"])
        self.assertIn("one tool at a time",failed["error"])
        self.assertFalse(any(r.get("invocation") for r in calls(failed)))

    def test_failed_sibling_preserves_audit_trail_but_does_not_commit_partial_state(self):
        team=Team(DOCS,facts="Open daily.",inference=complete)
        self.reply.read.return_value=response(tool=[choose(),choose("record",call_id="case")])
        planned=team.advance(team.start(QUESTION,dict(model=True)))
        with patch("calder.evidence.retrieve",side_effect=ValueError("private failure")):
            failed=team.advance(planned,capture_errors=True)
        self.assertEqual(failed["status"],"failed")
        self.assertEqual(failed["facts"],"")
        self.assertIsNone(failed["next"])
        self.assertEqual([e["status"] for e in failed["events"]],["ok","error","ok"])
        self.assertNotIn("private failure",json.dumps(failed))
        self.assertEqual(self.client.request.call_count,1)
        score=judge(dict(question=QUESTION,expected=["N"],required_tools=["search","record"]),failed)
        self.assertEqual(score["tools"],.5)
        self.assertFalse(score["completed"])

    @patch.dict(os.environ,profile(reasoning_effort="low",reasoning_tokens=1024))
    def test_unfinished_coordinator_never_executes_a_tool(self):
        self.reply.read.return_value=json.dumps(dict(choices=[dict(finish_reason="length",
            message=dict(reasoning_content="private",tool_calls=[choose()]))],
            usage=dict(completion_tokens=1216))).encode()
        with patch.object(self.team,"_retrieve") as search:
            initial=self.team.start(QUESTION,dict(model=True,order=["search"],models=dict(coordinator="custom")))
            state=self.team.advance(initial,capture_errors=True)
            self.assertEqual(state["status"],"failed")
            self.assertIn("token limit",state["error"])
            self.assertNotIn("private",json.dumps(state))
            self.assertEqual(calls(state)[-1]["inputs"]["request"]["max_tokens"],1216)
            self.assertEqual(calls(state)[-1]["outputs"]["usage"]["completion_tokens"],1216)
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

    def test_agent_choice_survives_other_instances_unloading_without_an_implicit_default(self):
        saved=lmstudio.instance_id("test-planner")
        available=[dict(model=name,id=lmstudio.instance_id(name)) for name in ("alternate","test-planner")]
        with patch.object(lmstudio,"chat_profiles",return_value=available),patch.object(lmstudio,"primary_id",return_value=""):
            with self.assertRaisesRegex(ValueError,"Choose a configured model"):
                self.team.start(QUESTION,dict(model=True))
            config=dict(model=True,models=dict(coordinator="",writer=saved))
            start=self.team.start(QUESTION,config)
        # The same model is now the sole LM Studio instance, published as the primary.
        self.reply.read.return_value=response(ANSWER)
        result=self.team.run(QUESTION,start["config"])
        self.assertEqual(result["status"],"answered")
        self.assertEqual(result["config"]["models"]["writer"],saved)
        self.assertEqual(json.loads(self.client.request.call_args.args[2])["model"],"test-planner")
        with patch.dict(os.environ,CALDER_MODEL="alternate"),self.assertRaisesRegex(ValueError,"configured agent models"):
            self.team.start(QUESTION,start["config"])
        self.assertEqual(self.client.request.call_count,1)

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
