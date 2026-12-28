"""Observe real tools, reproducible checkpoints and opt-in inference without a server."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from calder.lab import DEMO, Workbench, sample
from calder.runtime import Team


def by_key(trace,key):
    return next(span for span in trace["spans"] if span["key"]==key)


class TeamCallTests(unittest.TestCase):
    def setUp(self):
        case=sample("atlas",None)
        self.team=Team(case["docs"],facts=case["facts"],checks=case["checks"])

    def test_calls_follow_observed_evidence_and_handoffs(self):
        state=self.team.run(DEMO["question"])
        trace=json.loads(json.dumps(self.team.trace(state),allow_nan=False))
        ids=set()
        for index,span in enumerate(trace["spans"]):
            self.assertEqual(span["kind"],"agent")
            self.assertEqual(span["inputs"]["assigned"],span["agent"])
            self.assertTrue(span["resumable"])
            self.assertFalse(span["reused"])
            if span["next"]:
                child=trace["spans"][index+1]
                self.assertEqual(span["handoff"],{"from":span["agent"],"to":child["agent"],"step":child["key"]})
                self.assertEqual(child["inputs"]["from"],span["agent"])
            else:
                self.assertIsNone(span["handoff"])
            end=span["start_ms"]
            for call in span["calls"]:
                self.assertNotIn(call["id"],ids)
                ids.add(call["id"])
                self.assertEqual(call["parents"],[span["id"]])
                self.assertEqual(call["status"],"ok")
                self.assertGreaterEqual(call["ms"],0)
                self.assertGreaterEqual(call["start_ms"]+.0001,end)
                end=call["start_ms"]+call["ms"]
                self.assertLessEqual(end,span["start_ms"]+span["ms"]+.0001)
                self.assertNotEqual(call["kind"],"model")
        search,ranking=by_key(trace,"search")["calls"]
        self.assertEqual(search["inputs"]["mode"],"hybrid")
        self.assertEqual(search["outputs"]["results"],self.team.search(DEMO["question"]))
        walk=by_key(trace,"graph")["calls"][0]
        self.assertEqual(walk["inputs"]["seeds"],ranking["outputs"]["accepted"][:2])
        self.assertEqual(walk["outputs"]["accepted"],[d["id"] for d in state["hits"]])
        self.assertEqual(by_key(trace,"write")["calls"][0]["outputs"]["answer"],state["answer"])
        self.assertEqual(by_key(trace,"audit")["calls"][0]["outputs"],state["audit"])

    def test_missing_sources_record_a_real_alternate_search(self):
        trace=self.team.trace(self.team.run("quasarxy"))
        self.assertEqual(trace["status"],"abstained")
        retry=by_key(trace,"retry")
        self.assertEqual(retry["retry_of"],by_key(trace,"search")["id"])
        self.assertEqual(retry["calls"][0]["inputs"]["mode"],"lexical")
        self.assertFalse(retry["calls"][0]["outputs"]["results"])
        self.assertEqual(retry["next"],"stop")
        self.assertFalse(any(s["key"]=="write" for s in trace["spans"]))

    def test_review_repairs_then_reruns_without_repeating_the_model_request(self):
        requests=[]
        def write(task,payload):
            requests.append(task)
            return "A courier upgrade costs $9999. [1]"
        team=Team(self.team.docs,inference=write)
        state=team.run("How much does a courier upgrade cost?",{"model":True,"order":["search"]})
        trace=team.trace(state)
        first,repair,last=trace["spans"][-3:]
        self.assertFalse(first["outputs"]["passed"])
        self.assertEqual(last["retry_of"],first["id"])
        self.assertEqual(repair["retry_of"],by_key(trace,"write")["id"])
        self.assertEqual(repair["calls"][0]["name"],"evidence.excerpts")
        self.assertTrue(last["outputs"]["passed"])
        restored=team.resume(json.loads(json.dumps(state)),int(repair["id"]))
        self.assertEqual(restored["next"],"repair")
        self.assertIn("$9999",restored["answer"])
        result=team.advance(team.advance(restored))
        self.assertEqual(result["answer"],state["answer"])
        self.assertEqual(requests,["write"])

    def test_older_durations_do_not_turn_into_invented_tool_calls(self):
        state=self.team.run(DEMO["question"])
        del state["_checkpoints"]
        for event in state["events"]:
            for field in ("inputs","calls","status","method"):
                del event[field]
        trace=self.team.trace(state)
        self.assertTrue(all(not s["calls"] for s in trace["spans"]))
        self.assertFalse(trace["spans"][1]["resumable"])
        with self.assertRaises(ValueError):
            self.team.resume(state,2)
        self.assertEqual(self.team.resume(state,1)["next"],"plan")


class WorkbenchCallTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{"CALDER_MODEL":""}))
        self.db=Path(folder)/"test.sqlite3"
        self.lab=Workbench(self.db)

    def call(self,action,**args):
        return self.lab.open("me","atlas",dict(action=action,**args))

    def test_owner_scoped_snapshot_and_rerun_from_frozen_sources(self):
        saved=self.call("run",supplement="Memo\nThe Skybridge entrance opens at 9 AM.",
                        question="When does Skybridge open?",config={"mode":"lexical"})
        key=saved["id"]
        self.lab=Workbench(self.db)
        snapshot=self.lab.snapshot("me","atlas",key)
        self.assertEqual(snapshot["docs"],saved["docs"])
        self.assertEqual(snapshot["question"],saved["result"]["question"])
        self.assertEqual(snapshot["agent_parent"],key)
        self.assertNotIn("memories",snapshot)
        self.assertNotIn("_checkpoints",saved["result"])
        for owner,project in (("other","atlas"),("me","another")):
            with self.assertRaises(ValueError):
                self.lab.snapshot(owner,project,key)
            with self.assertRaises(ValueError):
                self.lab.open(owner,project,dict(action="resume",parent=key,step=1))
        step=int(by_key(saved["trace"],"write")["id"])
        with patch.object(Team,"search",side_effect=AssertionError("upstream step reran")):
            rerun=self.call("resume",parent=key,step=step)
        self.assertNotEqual(rerun["id"],key)
        self.assertEqual(rerun["result"]["answer"],saved["result"]["answer"])
        self.assertEqual(rerun["runs"][0]["parent"],key)
        self.assertEqual(rerun["counts"],saved["counts"])
        self.assertEqual(rerun["result"]["events"][:step-1],saved["result"]["events"][:step-1])
        self.assertEqual([s["reused"] for s in rerun["trace"]["spans"]],
                         [i<step for i in range(1,len(saved["trace"]["spans"])+1)])
        self.assertEqual(self.call("load",parent=key)["trace"],saved["trace"])
        for bad in (False,0,None,999,1.3,"2"):
            with self.assertRaises(ValueError):
                self.call("resume",parent=key,step=bad)
        with self.assertRaises(ValueError):
            self.call("resume",step=1)

    @patch.dict(os.environ,{"CALDER_MODEL":"test-local"})
    @patch("calder.providers.HTTPConnection")
    def test_actual_request_messages_and_numeric_usage_without_provider_private_fields(self,mock):
        connection=mock.return_value
        response=connection.getresponse.return_value
        response.status=200
        response.getheader.return_value="application/json"
        def chat(content,tools=None):
            return json.dumps({"choices":[{"finish_reason":"stop","message":{
                                   "content":content,"tool_calls":tools,"reasoning_content":"private rationale"}}],
                               "usage":{"prompt_tokens":123,"completion_tokens":5,"other":"hidden",
                                        "total_tokens":128},"headers":{"Authorization":"never include"}}).encode()
        tools=[dict(id="call_1",type="function",function=dict(name="search",arguments="{}"))]
        answer={"claims":[{"text":"A courier upgrade costs $240.","citations":[1]}]}
        response.read.side_effect=[chat(None,tools),chat("<think>internal</think>"+json.dumps(answer))]
        result=self.call("run",question="How much does a courier upgrade cost?",
                         config={"model":True,"order":["search","recall"]})
        trace=result["trace"]
        model=[c for s in trace["spans"] for c in s["calls"] if c["kind"]=="model"]
        self.assertEqual([c["name"] for c in model],["model.schedule","model.write"])
        self.assertEqual(model[0]["outputs"]["tool"],"search")
        self.assertEqual(model[1]["outputs"]["answer"],"A courier upgrade costs $240. [1]")
        for row,request in zip(model,connection.request.call_args_list,strict=True):
            self.assertEqual(row["inputs"]["request"],json.loads(request.args[2]))
            self.assertEqual(row["outputs"]["finish_reason"],"stop")
            self.assertEqual(row["outputs"]["usage"],{"prompt_tokens":123,"completion_tokens":5,"total_tokens":128})
        for sensitive in ("private rationale","internal","hidden","never include"):
            self.assertNotIn(sensitive,json.dumps(result))
        self.assertEqual(self.call("load",parent=result["id"])["trace"],trace)

    @patch.dict(os.environ,{"CALDER_MODEL":"test-local"})
    @patch("calder.providers.HTTPConnection")
    def test_failure_is_inspectable_and_can_be_retried_without_an_episode(self,mock):
        connection=mock.return_value
        connection.request.side_effect=OSError("private transport info")
        result=self.call("run",config={"model":True,"models":{"coordinator":""},"order":["search"]})
        self.assertEqual(result["result"]["status"],"failed")
        self.assertEqual(result["counts"]["episodic"],0)
        failed=result["trace"]["spans"][-1]
        self.assertEqual(failed["status"],"error")
        self.assertEqual(failed["error"],failed["calls"][0]["error"])
        self.assertNotIn("private transport info",json.dumps(result))
        connection.request.side_effect=None
        response=connection.getresponse.return_value
        response.status=200
        response.getheader.return_value="application/json"
        answer={"claims":[{"text":"Eight projectors are ready.","citations":[1]}]}
        response.read.return_value=json.dumps({"choices":[{"message":{"content":json.dumps(answer)}}]}).encode()
        resumed=self.call("resume",parent=result["id"],step=int(failed["id"]))
        self.assertEqual(resumed["trace"]["status"],"answered")
        self.assertEqual(resumed["counts"]["episodic"],0)
        self.assertEqual(connection.request.call_count,2)
        self.assertEqual(self.call("load",parent=result["id"])["trace"],result["trace"])


if __name__=="__main__":
    unittest.main()
