"""Reconcile model usage with actual provider invocations across the Studio."""
from contextlib import closing
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import build_opener, HTTPCookieProcessor, Request

from calder import usage
from calder.__main__ import Handler
from calder.lab import Workbench


QUESTION = "How many Lumiere projectors does Harbor Depot have ready?"
SOURCE = "Harbor Depot has eight Lumiere projectors ready."
PROFILE = dict(id="metered", label="Test", provider="Fixture", model="model-a",
               base_url="http://127.0.0.1:1234/v1", input_per_million=2, output_per_million=4)
CONFIG = dict(model=True, order=["search"],
              models=dict(coordinator="lmstudio", writer="metered", reviewer="metered"))
PRICE = .000032  # 10 input and 3 output tokens at the fixture's configured prices.


class MeterTests(unittest.TestCase):
    def test_mixed_rates_partial_usage_and_checkpoint_exclusions(self):
        def model(role, profile, cost, **tokens):
            return dict(name="model."+role, kind="model", ms=1.5, outputs=dict(
                profile=profile, model="same-name", cost_usd=cost, usage=tokens))
        first = model("write","a",.01,prompt_tokens=5,completion_tokens=8)
        last = model("write","b",None,total_tokens=6)
        last["status"]="error"
        spans = [dict(reused=True,calls=[first]),
                 dict(calls=[first, dict(kind="tool",name="search"), last])]
        summary = usage.report(usage.measured(spans))
        self.assertEqual(summary["calls"],2)
        self.assertEqual(summary["errors"],1)
        self.assertEqual(summary["ms"],3)
        self.assertEqual(summary["total"],19)
        self.assertIsNone(summary["prompt"])
        self.assertIsNone(summary["completion"])
        self.assertIsNone(summary["cost_usd"])
        self.assertEqual(summary["known_usd"],.01)
        self.assertEqual(summary["unpriced"],1)
        self.assertEqual([(r["profile"],r["role"]) for r in summary["by_role"]],
                         [("a","writer"),("b","writer")])
        self.assertEqual(usage.report([])["calls"],0)

    def test_recent_limit_keeps_lifetime_totals_and_owner_project_boundaries(self):
        rows=usage.measured([dict(calls=[dict(kind="model",inputs={"profile":"m"},
                       outputs={"usage":{"total_tokens":13},"cost_usd":PRICE})])])
        with closing(sqlite3.connect(":memory:")) as db:
            for i in range(27):
                usage.save(db,"a","project","chain",str(i),f"{i:02d}",rows)
            usage.save(db,"b","project","chain","1","99",rows)
            usage.save(db,"a","other","agents","1","99",rows)
            ledger=usage.history(db,"a","project")
            self.assertEqual((ledger["calls"],ledger["runs"],ledger["total"]),(27,27,351))
            self.assertEqual(len(ledger["recent"]),25)
            self.assertEqual(ledger["recent"][0]["id"],"26")
            self.assertEqual(ledger["by_role"][0]["role"],"chain")
            self.assertEqual(usage.history(db,"b","other")["calls"],0)


class Stream(BytesIO):
    status=200

    def getheader(self, name, default):
        return "text/event-stream" if name=="Content-Type" else default


class StudioUsageTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="coordinator", CALDER_OLLAMA_MODEL="",
                                     CALDER_PROVIDERS_JSON=json.dumps([PROFILE])))
        self.lab=Workbench(Path(folder)/"usage.sqlite3")
        self.provider=self.enterContext(patch("calder.providers.HTTPConnection")).return_value
        self.provider.getresponse.side_effect=self.response

    def response(self):
        body=json.loads(self.provider.request.call_args.args[2])
        if "tools" in body:
            delta={"tool_calls":[dict(index=0,id="invoke-1",type="function",
                       function=dict(name="search",arguments="{}"))]}
        else:
            reviewing=body["response_format"]["json_schema"]["name"]=="claim_review"
            output=(dict(supported=True,unsupported=[]) if reviewing else
                    dict(claims=[dict(text=SOURCE,citations=[1])]))
            delta={"content":json.dumps(output)}
        frames=[dict(choices=[dict(delta=delta)]),
                dict(choices=[], usage=dict(prompt_tokens=10, completion_tokens=3))]
        return Stream(("".join("data: "+json.dumps(row)+"\n\n" for row in frames)
                       +"data: [DONE]\n\n").encode())

    def call(self,action,**args):
        return self.lab.open("visitor","atlas",dict(action=action,**args))

    def test_step_continue_load_resume_and_offline_runs_never_rebill_prior_steps(self):
        self.call("preview")
        self.call("run",question=QUESTION)
        self.assertEqual(self.call("usage")["runs"],0)
        start=self.call("step",question=QUESTION,config=CONFIG)
        self.assertEqual(start["result"]["next"],"search")
        self.assertEqual(self.call("usage")["calls"],1)
        finished=self.call("run",parent=start["id"])
        self.assertEqual(finished["result"]["status"],"answered")
        self.assertEqual(finished["trace"]["usage"]["calls"],3)
        self.call("load",parent=finished["id"])
        writer=next(s for s in finished["trace"]["spans"] if s["key"]=="write")
        replay=self.call("resume",parent=finished["id"],step=int(writer["id"]))
        self.assertEqual(replay["trace"]["usage"]["calls"],2)
        ledger=self.call("usage")
        self.assertEqual(self.provider.request.call_count,5)
        self.assertEqual((ledger["calls"],ledger["total"]),(5,65))
        self.assertAlmostEqual(ledger["cost_usd"],4*PRICE)
        self.assertEqual({r["id"]:r["calls"] for r in ledger["recent"]},
                         {start["id"]:1,finished["id"]:2,replay["id"]:2})
        self.assertEqual({r["role"]:r["calls"] for r in ledger["by_role"]},
                         {"coordinator":1,"writer":2,"reviewer":2})
        other=self.lab.open("visitor-2","atlas",dict(action="usage"))
        self.assertEqual(other["calls"],0)
        self.assertNotIn(QUESTION,json.dumps(ledger))

    def test_provider_unavailable_is_an_error_with_unknown_price(self):
        self.provider.getresponse.side_effect=OSError("not available")
        result=self.call("run",question=QUESTION,config=CONFIG)
        self.assertEqual(result["result"]["status"],"failed")
        ledger=self.call("usage")
        self.assertEqual((ledger["calls"],ledger["errors"],ledger["unpriced"]),(1,1,1))
        self.assertIsNone(ledger["cost_usd"])
        self.assertIsNone(ledger["total"])

    def test_model_evaluations_are_metered_per_question_and_method(self):
        draft=self.call("eval_prepare",source={})
        suite=self.call("eval_save",fingerprint=draft["fingerprint"],source={},author="Tutor",
                        cases=[dict(question=QUESTION,expected=["DEPOT"],reference=SOURCE)])
        result=self.call("eval_run",suite=suite["id"],modes=["hybrid","lexical"],config=CONFIG)
        self.assertEqual(result["usage"]["calls"],6)
        self.assertNotIn("usage_rows",result)
        for method in result["methods"]:
            self.assertEqual(method["rows"][0]["usage"]["calls"],3)
        self.call("eval_report",id=result["id"])
        ledger=self.call("usage")
        self.assertEqual(self.provider.request.call_count,6)
        self.assertAlmostEqual(ledger["cost_usd"],PRICE*4)
        self.assertEqual(ledger["runs"],1)
        self.assertEqual(ledger["recent"][0]["engine"],"evaluation")
        self.assertEqual(ledger["recent"][0]["id"],result["id"])

    def test_streamed_chain_then_agent_snapshot_share_one_usage_history(self):
        server=self.enterContext(ThreadingHTTPServer(("127.0.0.1",0),Handler))
        server.lab=self.lab
        thread=Thread(target=server.serve_forever,args=(.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        client=build_opener(HTTPCookieProcessor())

        def post(endpoint,action,**options):
            body=dict(action=action,project="atlas",**options)
            req=Request(f"http://127.0.0.1:{server.server_port}/lab/api/{endpoint}",
                        json.dumps(body).encode(),{"Content-Type":"application/json"})
            with client.open(req,timeout=5) as reply:
                if reply.headers.get_content_type()=="application/x-ndjson":
                    events=[json.loads(line) for line in reply]
                    self.assertEqual(events[-1]["type"],"result",events[-1].get("detail"))
                    self.assertIn("delta",{e["type"] for e in events[:-1]})
                    return events[-1]["run"]
                return json.load(reply)

        chain=post("chain","run",question=QUESTION,config=dict(model=True,profile="metered"))
        self.assertEqual(chain["usage"]["calls"],1)
        self.assertEqual(chain["usage"]["cost_usd"],PRICE)
        agents=post("chain","agents",id=chain["id"],stream=True,config=CONFIG)
        self.assertEqual(agents["trace"]["usage"]["calls"],3)
        direct=post("session","run",question=QUESTION,config=CONFIG,stream=True)
        post("session","load",parent=direct["id"])
        ledger=post("session","usage")
        self.assertEqual(ledger["calls"],self.provider.request.call_count)
        self.assertEqual(ledger["calls"],7)
        self.assertAlmostEqual(ledger["cost_usd"],5*PRICE)
        self.assertEqual({r["engine"] for r in ledger["recent"]},{"chain","agents"})
        self.assertEqual(self.call("usage")["calls"],0)


if __name__ == "__main__":
    unittest.main()
