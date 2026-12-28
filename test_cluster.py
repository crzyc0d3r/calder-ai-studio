"""Synthetic loopback interoperability, account mapping and distributed lease checks."""
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
from threading import Event
import time
import unittest
from unittest.mock import patch

from calder import storage
from calder import cluster, mcp, worker, operations as ops
from calder.__main__ import Handler
from calder.lab import Workbench
from test_operations import LabTest


class GatewayTests(LabTest):
    def verify(self,suite):
        cls=Handler
        if suite:
            if not (Path(__file__).parent/"run.py").is_file():
                self.skipTest("Integrated suite not installed.")
            import run
            cls=run.Workspace
            self.enterContext(patch.object(run,"DB",self.db))
            self.project=next(iter(run.PRODUCTS))
        self.account(role="viewer")
        origin="https://calder.example"
        token=secrets.token_urlsafe(32)
        server=ThreadingHTTPServer(("127.0.0.1",0),cls)
        server.lab=Workbench(self.db)
        self.enterContext(cluster.serving(server))

        def query(code,headers,path="/lab/api/operations"):
            with closing(HTTPConnection(*server.server_address,timeout=3)) as c:
                if path=="/healthz":
                    c.request("GET",path)
                else:
                    c.request("POST",path,json.dumps({"project":self.project}),headers)
                response=c.getresponse()
                self.assertEqual(response.status,code)
                self.assertIsNone(response.getheader("Set-Cookie"))
                return json.loads(response.read())

        os.environ["CALDER_PROXY_ORIGIN"]=origin
        self.assertEqual(query(503,{},"/healthz"),{"ready":False})
        query(403,{})
        os.environ["CALDER_PROXY_TOKEN"]=token
        self.assertEqual(query(200,{},"/healthz"),{"ready":True})
        self.assertTrue(cluster._send(f"http://127.0.0.1:{server.server_port}", "healthz")["ready"])
        headers={"Content-Type":"application/json","X-Calder-User":"alex","X-Calder-Org":"agency",
                 "Origin":origin,"X-Calder-Proxy-Token":token}
        for key in ("X-Calder-Proxy-Token","X-Calder-Org","X-Calder-User","Origin"):
            query(403,{k:v for k,v in headers.items() if k!=key})
            query(403,{**headers,key:"other"})
        query(403,{},"/lab/login")
        profile=query(200,headers)
        self.assertTrue(profile["user"]["proxy"])
        self.assertEqual(profile["user"]["role"],"viewer")
        self.assertFalse(profile["can"]["jobs"])
        self.assertNotIn(token,json.dumps(profile))
        os.environ.pop("CALDER_ACCOUNTS")
        query(503,headers)

    def test_proxy_enforces_mapping_and_origin_in_atlas(self):
        self.verify(False)

    def test_proxy_enforces_mapping_and_origin_in_suite(self):
        self.verify(True)


class MCPTests(LabTest):
    def setUp(self):
        super().setUp()
        self.token=secrets.token_urlsafe(32)
        os.environ.update(CALDER_MCP_TOKEN=self.token,CALDER_MCP_TOOLS="shipment_lookup,freight_quote")
        self.server=mcp.demo_server(0)
        self.url=self.enterContext(cluster.serving(self.server))+"/mcp"
        os.environ["CALDER_MCP_URL"]=self.url

    def test_discovery_input_schema_structured_result_and_session_release(self):
        status=self.op()
        self.assertIs(status["mcp"],True)
        self.assertNotIn(self.token,json.dumps(status))
        self.assertFalse(self.server.sessions)
        rev=status["mcp_revision"]
        catalog=self.op("mcp_list",mcp_revision=rev)
        self.assertEqual([t["name"] for t in catalog["tools"]],["shipment_lookup","freight_quote"])
        self.assertEqual(catalog["tools"][0]["inputSchema"]["required"],["order"])
        result=self.op("mcp_call",mcp_revision=rev,name="shipment_lookup",arguments={"order":"SO-318"})
        self.assertEqual(result["result"]["ready"],8)
        result=mcp.call(self.owner,"atlas","freight_quote",{"units":7,"express":True})
        self.assertEqual(result["total"],149)
        self.assertFalse(self.server.sessions)
        os.environ["CALDER_MCP_TOOLS"]="freight_quote"
        with self.assertRaises(ValueError):
            self.op("mcp_list",mcp_revision=rev)
        with self.assertRaises(ValueError):
            mcp.call(self.owner,"atlas","shipment_lookup",{"order":"SO-318"})

    def test_team_calls_real_loopback_tool_and_traces_the_source(self):
        from calder import teams
        lab=Workbench(self.db)
        def invoke(action,**data):
            return teams.handle(lab,self.owner,dict(project="atlas",action=action,**data))
        index=invoke("index")
        self.assertTrue(index["mcp"])
        self.assertEqual(invoke("tools")["tools"][0]["name"],"shipment_lookup")
        ref=invoke("save",kind="agent",spec=dict(tools=["mcp"],mcp="shipment_lookup",
                                                 arguments={"order":"SO-318"}))["id"]
        flow=dict(nodes=[dict(id="shipment",kind="agent",ref=ref,yes="end")],limit=2)
        key=invoke("start",spec=flow,question="How many units are ready for Atlas Museum?",
                   profile_revision=index["profile_revision"],mcp_revision=index["mcp_revision"])["id"]
        self.assertTrue(teams.tick(self.db))
        result=invoke("get",id=key)
        self.assertEqual(result["status"],"finished")
        self.assertEqual(result["history"][0]["tools"][0]["ids"],["mcp:shipment_lookup"])
        self.assertNotIn(self.token,json.dumps(result))

    def test_forbidden_tools_malformed_args_and_data(self):
        for arg in (None,[],{"units":0,"express":False},{"units":5},{"units":5,"express":1},
                    {"units":True,"express":False},{"units":1,"express":True,"extra":23}):
            with self.assertRaises(ValueError):
                mcp.call(self.owner,"atlas","freight_quote",arg)
        for value in ("x"*100,"person@example.test","secret=test"):
            with self.assertRaises(ValueError):
                mcp.call(self.owner,"atlas","shipment_lookup",{"order":value})
        with patch.dict(mcp.DEMO[0]["annotations"],readOnlyHint=False):
            self.assertEqual([t["name"] for t in mcp.tools(self.owner,"atlas")],["freight_quote"])
            with self.assertRaises(ValueError):
                mcp.call(self.owner,"atlas","shipment_lookup",{"order":"SO-318"})
        with patch.object(mcp,"_execute",return_value={"text":self.token}):
            with self.assertRaises(ValueError) as error:
                mcp.call(self.owner,"atlas","shipment_lookup",{"order":"SO-318"})
            self.assertNotIn(self.token,str(error.exception))
        self.assertFalse(self.server.sessions)

    def test_no_connection_without_grant_or_with_invalid_endpoint(self):
        with patch.object(mcp._Session,"rpc") as rpc:
            for policy in (dict(role="viewer"),dict(denied=["mcp"]),dict(docs={"atlas":["DEPOT"]})):
                self.owner=ops.Owner("private",self.db,**policy)
                self.assertFalse(self.op()["mcp"])
                with self.assertRaises(ValueError):
                    mcp.tools(self.owner,"atlas")
            rpc.assert_not_called()
        for url in ("http://remote.example/mcp","https://a:b@host","file:///tmp/data",
                    self.url+"?token=unwanted",self.url+"#section"):
            os.environ["CALDER_MCP_URL"]=url
            self.assertFalse(mcp.enabled())

    def test_mcp_unauthorized_bad_id_and_size(self):
        os.environ["CALDER_MCP_TOKEN"]=secrets.token_urlsafe(32)
        with self.assertRaises(ValueError):
            mcp.tools(self.owner,"atlas")
        os.environ["CALDER_MCP_TOKEN"]=self.token
        with patch.object(mcp,"_read",return_value={"jsonrpc":"2.0","id":2,"result":{}}):
            with self.assertRaises(ValueError):
                mcp.tools(self.owner,"atlas")
        response=BytesIO(b"x"*(mcp._LIMIT+1))
        response.getheader=lambda k,d=None: "application/json" if k=="Content-Type" else d
        with self.assertRaises(ValueError):
            mcp._read(response)
        events=BytesIO(b': hi\n\ndata: {"method":"notice"}\n\ndata: {"id":2,"result":{}}\n\n')
        events.getheader=lambda k,d=None: "text/event-stream" if k=="Content-Type" else d
        self.assertEqual(mcp._read(events)["id"],2)

    def test_mcp_operator_meter_and_journal(self):
        self.account(daily=1)
        self.owner=self.identity()
        params=dict(mcp_revision=mcp.revision(),name="shipment_lookup",arguments={"order":"SO-318"})
        self.op("mcp_call",**params)
        self.assertEqual(self.op()["runs"],1)
        self.assertIn("mcp.call",[e["event"] for e in self.op()["events"]])
        with self.assertRaisesRegex(ValueError,"Daily limit"):
            self.op("mcp_call",**params)
        ops.provision(self.accounts,"agency","alex","viewer")
        with self.assertRaisesRegex(ValueError,"grant"):
            mcp.tools(self.owner,"atlas")


class BrokerTests(LabTest):
    def start(self,org="",lab=None):
        self.secret=secrets.token_urlsafe(32)
        self.worker=secrets.token_hex(8)
        self.server=cluster.broker(lab or Workbench(self.db),self.secret,org=org,port=0)
        self.url=self.enterContext(cluster.serving(self.server))

    def send(self,action,**kw):
        return cluster._send(self.url,action,self.secret,worker=self.worker,**kw)

    def queue(self):
        return self.op("enqueue",key=secrets.token_hex(8),question="How many projectors are ready?")["id"]

    def test_real_http_lease_fencing_and_expiration(self):
        self.start()
        jid=self.queue()
        self.assertTrue(cluster._send(self.url,"healthz")["ready"])
        with self.assertRaisesRegex(ValueError,"403"):
            cluster._send(self.url,"claim",secrets.token_urlsafe(32),worker=self.worker)
        old=self.send("claim")["job"]
        self.assertEqual(old["id"],jid)
        self.assertNotIn("owner",old)
        self.assertTrue(self.send("renew",id=jid,fence=old["fence"])["accepted"])
        self.assertIsNone(self.send("claim")["job"])
        self.assertEqual(self.op()["workers"][0]["transport"],"broker")
        result=worker.answer(old["snapshot"],old["payload"])
        with patch.object(worker.time,"time",return_value=time.time()+95):
            current=self.send("claim")["job"]
        self.assertNotEqual(current["fence"],old["fence"])
        self.assertFalse(self.send("finish",id=jid,fence=old["fence"],result=result)["accepted"])
        thief=secrets.token_hex(8)
        self.assertFalse(cluster._send(self.url,"renew",self.secret,worker=thief,id=jid,
                                       fence=current["fence"])["accepted"])
        with self.assertRaisesRegex(ValueError,"400"):
            self.send("finish",id=jid,fence=current["fence"],result={"answer":"malformed"})
        self.op("cancel",id=jid)
        self.assertFalse(self.send("finish",id=jid,fence=current["fence"],result=result)["accepted"])
        self.assertEqual(self.op("job",id=jid)["state"],"cancelled")

    def test_restricted_snapshot_and_organization_revocation(self):
        self.account(docs={"atlas":["DEPOT"]})
        self.account(org="elsewhere")
        self.owner=self.identity(org="elsewhere")
        other=self.owner
        jid=self.queue()
        self.start(org="agency")
        self.assertIsNone(self.send("claim")["job"])
        self.assertFalse(self.op()["workers"])
        self.owner=self.identity()
        key=self.queue()
        item=self.send("claim")["job"]
        self.assertEqual(item["id"],key)
        self.assertEqual([s["id"] for s in item["snapshot"]["docs"]],["DEPOT"])
        self.assertEqual(item["snapshot"]["facts"],"")
        self.assertEqual(item["snapshot"]["checks"],[])
        ops.provision(self.accounts,"agency","alex","viewer")
        self.assertFalse(self.send("renew",id=key,fence=item["fence"])["accepted"])
        self.owner=other
        self.assertEqual(self.op("job",id=jid)["state"],"queued")

    def test_broker_boundaries_and_tokens(self):
        lab=Workbench(self.db)
        token=secrets.token_urlsafe(32)
        with self.assertRaises(ValueError):
            cluster.broker(lab,token,host="0.0.0.0",port=0)
        with self.assertRaises(ValueError):
            cluster.broker(lab,"too-short",port=0)
        for address in ("http://broker.example","http://127.0.0.1@host","https://remote.example/path"):
            with self.assertRaises(ValueError):
                cluster._send(address,"claim",token)
        self.account()
        with self.assertRaises(ValueError):
            cluster.broker(lab,token,org="unknown",port=0)

    def test_integrated_suite_worker_runs_without_shared_storage(self):
        if not (Path(__file__).parent/"run.py").is_file():
            self.skipTest("Integrated suite not installed.")
        import run
        import lab_bridge
        self.enterContext(patch.object(run,"DB",self.db))
        self.project=next(iter(run.PRODUCTS))
        lab=lab_bridge.build(self.db,run.PRODUCTS,run.transact)
        self.start(lab=lab)
        key=self.queue()
        self.assertTrue(cluster.process_once(self.url,self.secret,self.worker))
        value=self.op("job",id=key)
        self.assertEqual(value["state"],"completed")
        self.assertTrue(value["result"]["steps"])

    def test_heartbeat_and_failure_reporting(self):
        self.start()
        key=self.queue()
        renewal=worker.renew
        beat=Event()
        count=0
        def pulse(db,job):
            nonlocal count
            accepted=renewal(db,job)
            count+=1
            if count>=2 and accepted:
                beat.set()
            return accepted
        def fail(*args):
            beat.wait(4)
            raise ValueError("sensitive details")
        with (patch.object(worker,"LEASE",1.5),patch.object(worker,"answer",side_effect=fail),
              patch.object(worker,"renew",side_effect=pulse)):
            self.assertTrue(cluster.process_once(self.url,self.secret,self.worker))
            self.assertTrue(beat.is_set())
        result=self.op("job",id=key)
        self.assertEqual(result["state"],"failed")
        self.assertNotIn("sensitive details",json.dumps(result))

    def test_synthetic_concurrent_load(self):
        result=cluster.load(jobs=8,workers=2)
        self.assertEqual(result["jobs"],8)
        self.assertGreater(result["jobs_per_second"],0)

    def test_retention_includes_terminal_team_runs_and_activity(self):
        with storage.connect(self.db) as conn, conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO calder_team_runs(owner, project, id, created, status)
                   VALUES (%s, 'atlas', %s, '2000-01-01', %s)""",
                [(self.owner, "one", "finished"), (self.owner, "two", "waiting"),
                 ("elsewhere", "three", "limited")])
            cur.execute("""INSERT INTO calder_activity(owner, project, id, created)
                           VALUES (%s, 'atlas', 'event', '2000-01-01')""", (self.owner,))
        counts=self.op("retention",days=1)["counts"]
        self.assertEqual(counts["calder_activity"],1)
        self.assertEqual(counts["calder_team_runs"],1)


if __name__=="__main__":
    unittest.main()
