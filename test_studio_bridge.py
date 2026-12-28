"""Exercise standalone Atlas over HTTP, including streaming and both snapshot directions."""
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from calder.__main__ import Handler
from calder.lab import DEMO, Workbench
import research


class StandaloneStudioTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,{"CALDER_MODEL":""}))
        server=self.enterContext(ThreadingHTTPServer(("127.0.0.1",0),Handler))
        server.daemon_threads=False  # Close all request handlers before releasing the temporary database.
        server.lab=Workbench(Path(folder)/"atlas.sqlite3")
        thread=Thread(target=server.serve_forever,args=(0.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.address=server.server_address
        self.cookie=""

    def http(self,path,body=None,*,status=200,first=None,**headers):
        if self.cookie:
            headers["Cookie"]=self.cookie
        if body is not None:
            body=json.dumps(body).encode()
            headers.setdefault("Content-Type","application/json")
        with closing(HTTPConnection(*self.address,timeout=10)) as client:
            client.request("GET" if body is None else "POST",path,body,headers)
            response=client.getresponse()
            self.assertEqual(response.status,status,path)
            self.assertEqual(response.getheader("Cache-Control"),"no-store")
            if not self.cookie:
                cookie=SimpleCookie(response.getheader("Set-Cookie"))["lab_session"]
                self.assertTrue(cookie["httponly"])
                self.assertEqual(cookie["samesite"].lower(),"strict")
                self.cookie="lab_session="+cookie.value
            media=response.headers.get_content_type()
            if media=="application/x-ndjson":
                events=[]
                for line in response:
                    self.assertTrue(line.endswith(b"\n"))
                    events.append(json.loads(line))
                    if len(events)==1 and first is not None:
                        first(events[0])
                self.assertTrue(events)
                self.assertEqual([i for i,row in enumerate(events) if row["type"] in ("result","failure")],
                                 [len(events)-1])
                return events
            raw=response.read()
            if status==302:
                return response.getheader("Location")
            if media=="application/json":
                data=json.loads(raw)
                if status!=200:
                    self.assertTrue(data["detail"])
                return data
            return raw.decode()

    def chain(self,action,*,status=200,first=None,**data):
        return self.http("/lab/api/chain",dict(project="atlas",action=action,**data),status=status,first=first)

    def agent(self,action,*,status=200,**data):
        return self.http("/lab/api/session",dict(project="atlas",action=action,**data),status=status)

    def run_chain(self,question=DEMO["question"],**values):
        events=self.chain("run",question=question,**values)
        self.assertEqual(events[-1]["type"],"result",events[-1].get("detail"))
        return events[-1]["run"]

    def test_reassigned_profile_cannot_send_a_stale_request(self):
        row=dict(id="custom",provider="Example",label="Assistant",model="a",base_url="http://localhost:8080/v1")
        with patch.dict(os.environ,CALDER_PROVIDERS_JSON=json.dumps([row])):
            previous=self.http("/lab/api/catalog")["profile_revision"]
        row["base_url"]="https://remote.invalid/v1"
        with patch.dict(os.environ,CALDER_PROVIDERS_JSON=json.dumps([row])), patch("calder.providers.HTTPSConnection") as connection:
            current=self.http("/lab/api/catalog")["profile_revision"]
            self.assertNotEqual(previous,current)
            for path,action in (("session","run"),("chain","run"),("evaluate","eval_run"),("session","resume")):
                data=dict(project="atlas",action=action,profile_revision=previous)
                if action=="resume":
                    data["parent"]="saved"
                else:
                    data["config"]=dict(model=True,profile="custom")
                for key in (previous,None):
                    if key is None:
                        del data["profile_revision"]
                    reply=self.http("/lab/api/"+path,data,status=422)
                    self.assertIn("Refresh",reply["detail"])
            connection.assert_not_called()

    def test_gallery_preview_in_shared_workspace_is_read_only(self):
        self.assertEqual(self.http("/",status=302),"/lab/")
        page=self.http("/lab/?project=atlas&view=builder")
        for label in ("Calder AI Studio","Builder","Playground","Observability","Settings","Evaluate",
                      "Agents","Workflows","Tools","Prompts","Chains","Versions"):
            self.assertIn(label,page)
        for asset in ("studio.js","studio.css","communication.js","sequence.js","lab.js"):
            self.assertTrue(self.http("/lab/"+asset))
        catalog=self.http("/lab/api/catalog")
        self.assertFalse(catalog["integrated"])
        self.assertEqual(list(catalog["projects"]),["atlas"])
        self.assertEqual(catalog["chain"]["products"]["atlas"]["examples"],[DEMO["question"]])
        preview=self.chain("preview")
        self.assertFalse(preview["decisions"])
        self.assertFalse(preview["runs"])
        current=preview["current"]
        self.assertIsNone(current["id"])
        self.assertEqual(current["origin"],"Preview")
        self.assertEqual(current["question"],DEMO["question"])
        self.assertEqual(current["status"],"answered")
        self.assertIn("Eight projectors",current["answer"])
        self.assertEqual(current["config"],catalog["chain"]["defaults"])
        self.assertEqual(self.chain("history")["runs"],[])
        self.assertEqual(self.agent("preview")["runs"],[])

    def test_live_delivery_tool_pairing_and_durable_history(self):
        received=Event()
        scores=research.scores

        def wait_for_client(*args,**kwargs):
            # A buffered response would never release this search until it timed out.
            if not received.wait(4):
                raise ValueError("No event received before retrieval finished.")
            return scores(*args,**kwargs)

        with patch.object(research,"scores",wait_for_client):
            events=self.chain("run",question=DEMO["question"],first=lambda _:received.set())
        self.assertEqual(events[0]["type"],"start")
        self.assertEqual(events[-1]["type"],"result")
        run=events[-1]["run"]
        self.assertEqual(run["origin"],"Studio")
        self.assertEqual(run["status"],"answered")
        self.assertEqual(run["product"],"atlas")
        self.assertTrue(run["id"])
        spans={s["id"]:s for s in run["spans"]}
        calls={c["id"]:c for s in spans.values() for c in s["calls"]}
        self.assertTrue(calls)
        self.assertTrue(any(len(s["parents"])>1 for s in spans.values()))
        open_steps=set()
        open_calls=set()
        ended=set()
        returned=set()
        for row in events[:-1]:
            key=row["id"]
            phase=row["type"]
            if phase=="start":
                self.assertTrue(set(row["parents"])<=ended)
                self.assertNotIn(key,open_steps|ended)
                open_steps.add(key)
            elif phase=="call_start":
                self.assertIn(row["parent"],open_steps)
                self.assertNotIn(key,open_calls|returned)
                self.assertEqual(row["inputs"],calls[key]["inputs"])
                open_calls.add(key)
            elif phase=="call_end":
                self.assertIn(row["parent"],open_steps)
                self.assertEqual({k:v for k,v in row.items() if k!="type"},calls[key])
                open_calls.remove(key)
                returned.add(key)
            elif phase=="end":
                self.assertEqual(row["span"],spans[key])
                self.assertTrue(all(call["id"] in returned for call in row["span"]["calls"]))
                open_steps.remove(key)
                ended.add(key)
            else:
                self.fail("Unexpected event "+phase)
        self.assertEqual(ended,set(spans))
        self.assertEqual(returned,set(calls))
        self.assertFalse(open_calls|open_steps)
        self.assertEqual(self.chain("load",id=run["id"]),run)
        fork=self.run_chain("Who signs the handover?",fork=run["id"])
        self.assertEqual(fork["fork"],run["id"])
        self.assertEqual(fork["origin"],"Fork")
        self.assertEqual([r["id"] for r in self.chain("history")["runs"]],[fork["id"],run["id"]])

    @patch.dict(os.environ,CALDER_MODEL="local-test",CALDER_OLLAMA_MODEL="",
                CALDER_PROVIDERS_JSON="[]",CALDER_ACCOUNTS="")
    def test_evaluation_stop_is_scoped_and_preserves_only_completed_checks_and_charges(self):
        path="/lab/api/evaluate"
        text="Harbor freight leaves on Monday."
        source=dict(include=False,count=3,files=[dict(title="Freight",text=text)])
        draft=self.http(path,dict(project="atlas",action="eval_prepare",source=source))
        case=dict(question="When does harbor freight leave?",expected=["file-1-1"],reference=text)
        suite=self.http(path,dict(project="atlas",action="eval_save",source=source,
            fingerprint=draft["fingerprint"],author="Avery",cases=[case]))
        request=dict(project="atlas",action="eval_run",stream=True,suite=suite["id"],
                     modes=["hybrid","lexical"],config=dict(model=True,order=["search"],
                     models=dict(coordinator="",writer="lmstudio",reviewer="")))

        def writer(profile,messages,*,trace,**kwargs):
            entered.set()
            if not release.wait(5):
                raise ValueError("Client never consumed the started event.")
            reply=dict(profile=profile,model="local-test",cost_usd=.015,usage=dict(total_tokens=19),
                       content=json.dumps(dict(claims=[dict(text=text,citations=[1])])))
            trace["outputs"].update(reply)
            return reply

        def started(packet):
            try:
                self.assertEqual(packet["type"],"started")
                self.assertTrue(packet["handle"])
                self.assertTrue(entered.wait(5))
                stop=dict(project="atlas",action="eval_stop",handle=packet["handle"])
                with patch.object(self,"cookie",""):
                    self.assertFalse(self.http(path,stop)["stopping"])
                if cancel:
                    self.assertTrue(self.http(path,stop)["stopping"])
            finally:
                release.set()

        # A second session's request must leave both checks running. A stop
        # from the owner must finish the in-flight check and skip the second.
        for cancel in (False,True):
            entered,release=Event(),Event()
            with self.subTest(cancel=cancel),patch("calder.providers.chat",side_effect=writer) as chat:
                events=self.http(path,request,first=started)
                count=1 if cancel else 2
                self.assertEqual([e["type"] for e in events],["started"]+["progress"]*count+["result"])
                for n,event in enumerate(events[1:-1],1):
                    self.assertEqual((event["done"],event["total"],event["calls"],event["mode"]),
                                     (n,2,n,request["modes"][n-1]))
                run=events[-1]["run"]
                self.assertEqual(run["status"],"stopped" if cancel else "completed")
                self.assertEqual((run["planned"],run["execution"]["total"],chat.call_count),(2,count,count))
                self.assertEqual(run["modes"],request["modes"][:count])
                self.assertEqual(self.http(path,dict(project="atlas",action="eval_report",id=run["id"])),run)
                self.assertFalse(self.http(path,dict(project="atlas",action="eval_stop",
                                                     handle=events[0]["handle"]))["stopping"])
                bill=next(r for r in self.agent("usage")["recent"] if r["id"]==run["id"])
                for receipt in (run["usage"],bill):
                    self.assertEqual((receipt["calls"],receipt["total"]),(count,19*count))
                    self.assertAlmostEqual(receipt["cost_usd"],.015*count)

    def test_stream_failure_is_terminal_and_does_not_save_an_incomplete_run(self):
        failed=self.chain("run",question=DEMO["question"],config={"model":True})
        self.assertEqual(failed[-2]["type"],"error")
        self.assertEqual(failed[-2]["span"]["status"],"error")
        self.assertEqual(failed[-2]["span"]["kind"],"model")
        self.assertEqual(failed[-1]["type"],"failure")
        self.assertIn("disabled",failed[-1]["detail"])
        invalid=self.chain("run",question=DEMO["question"],config={"limit":0})
        self.assertEqual([e["type"] for e in invalid],["failure"])
        self.assertEqual(self.chain("history")["runs"],[])

    def test_agent_supplements_and_chain_notes_round_trip_without_changing_the_case(self):
        question="Where is the Viridian notebook?"
        supplement="Archive shelf\nThe Viridian notebook is on shelf 44."
        agent=self.agent("run",question=question,supplement=supplement)
        frozen=self.chain("preview",agent=agent["id"])["current"]
        self.assertEqual(frozen["agent_parent"],agent["id"])
        self.assertEqual(frozen["question"],question)
        self.assertIn("shelf 44",frozen["answer"])
        self.assertFalse(self.chain("history")["runs"])
        note="Saffron parcels must arrive on Thursday."
        run=self.run_chain("When must Saffron parcels arrive?",agent=agent["id"],config={"note":note})
        self.assertEqual(run["agent_parent"],agent["id"])
        self.assertEqual(run["sources"][0]["text"],note)
        self.assertEqual(run["sources"][0]["id"],"NOTE-1")
        transferred=self.chain("agents",id=run["id"])
        self.assertEqual(transferred["result"]["question"],run["question"])
        self.assertIn("Thursday",transferred["result"]["answer"])
        self.assertEqual(transferred["docs"][:-1],agent["docs"])
        self.assertEqual(transferred["docs"][-1]["text"],note)
        self.assertEqual(transferred["version"],run["version"])
        self.assertEqual(self.agent("load",parent=transferred["id"])["trace"],transferred["trace"])
        self.assertEqual(self.agent("load",parent=agent["id"])["docs"],agent["docs"])
        self.assertFalse(any(doc["id"] in ("NOTE-1","trial-1") for doc in self.agent("preview")["docs"]))
        self.assertEqual(self.run_chain(question)["status"],"abstained")
        self.chain("run",status=422,agent=agent["id"],fork=run["id"],question=question)

    def test_a_second_chain_note_has_a_distinct_id_after_agent_transfer(self):
        old="Saffron parcels must arrive on Thursday."
        new="Saffron cartons are collected every Monday."
        chain=self.run_chain("When do Saffron parcels arrive?",config={"note":old})
        source=self.chain("agents",id=chain["id"])
        second=self.run_chain("When are Saffron cartons collected?",agent=source["id"],config={"note":new})
        notes=[row for row in second["sources"] if row["text"] in (old,new)]
        self.assertEqual({r["text"] for r in notes},{old,new})
        self.assertEqual(len({r["id"] for r in notes}),2)
        back=self.chain("agents",id=second["id"])
        self.assertEqual({r["text"]:r["id"] for r in back["docs"] if r["text"] in (old,new)},
                         {r["text"]:r["id"] for r in notes})

    def test_session_cookie_is_required_for_both_snapshot_directions(self):
        run=self.run_chain()
        agent=self.chain("agents",id=run["id"])
        owner=self.cookie
        self.cookie=""
        self.assertFalse(self.chain("history")["runs"])
        self.assertNotEqual(self.cookie,owner)
        self.chain("load",status=422,id=run["id"])
        self.chain("agents",status=422,id=run["id"])
        self.chain("preview",status=422,agent=agent["id"])
        self.agent("load",status=422,parent=agent["id"])
        denied=self.chain("run",fork=run["id"],question=DEMO["question"])
        self.assertEqual([r["type"] for r in denied],["failure"])
        self.assertFalse(self.agent("preview")["runs"])
        self.assertFalse(self.chain("history")["runs"])
        self.cookie=owner
        self.assertEqual(self.chain("load",id=run["id"]),run)

    def test_invalid_project_action_origin_and_content_type_are_rejected(self):
        path="/lab/api/chain"
        body=dict(project="atlas",action="run",question=DEMO["question"])
        self.http(path,dict(body,project="not-atlas"),status=422)
        self.http(path,dict(body,action="unknown"),status=422)
        self.http(path,body,status=403,Origin="https://other.example")
        self.http(path,body,status=415,**{"Content-Type":"text/plain"})
        self.chain("run",status=422)
        self.assertFalse(self.chain("history")["runs"])


if __name__=="__main__":
    unittest.main()
