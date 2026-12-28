"""All identities, records and credentials are synthetic and scoped to temporary databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from psycopg import sql

from calder import storage
from calder.testing import workspace
from calder import operations as ops, worker
from calder.__main__ import Handler
from calder.lab import Workbench
from calder.memory import Memory


class LabTest(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(workspace())
        self.accounts = self.enterContext(workspace())
        self.enterContext(patch.dict(os.environ,CALDER_ACCOUNTS="",CALDER_CONNECTOR_FILE="",
                                     CALDER_CONNECTOR_URL="",CALDER_CONNECTOR_TOKEN="",
                                     CALDER_MODEL="",CALDER_PROVIDERS_JSON="[]",CALDER_OLLAMA_MODEL=""))
        for name in ("CALDER_PROXY_ORIGIN","CALDER_PROXY_TOKEN","CALDER_MCP_URL","CALDER_MCP_TOKEN","CALDER_MCP_TOOLS"):
            os.environ.pop(name,None)
        self.password=secrets.token_urlsafe(24)
        self.owner=ops.Owner("anonymous",self.db)
        self.project="atlas"

    def account(self,name="alex",role="operator",org="agency",**policy):
        os.environ["CALDER_ACCOUNTS"]=self.accounts
        ops.provision(self.accounts,org,name,role,password=self.password,**policy)

    def identity(self,name="alex",org="agency"):
        token=ops._login(self.accounts,org,name,self.password)
        return ops._session(self.accounts,token,self.db)

    def op(self,action="status",**data):
        return ops.handle(self.owner,dict(project=self.project,action=action,**data))

    def assert_not_stored(self, database, required_table, *secrets):
        """Check every application table in the disposable test schema, including bytea values."""
        with storage.connect(database) as db:
            tables = db.execute("SELECT tablename FROM pg_tables WHERE schemaname=%s", (database,)).fetchall()
            self.assertIn((required_table,), tables)
            for table, in tables:
                query = sql.SQL("SELECT * FROM {}").format(sql.Identifier(database, table))
                rows = db.execute(query)
                if table == required_table:
                    self.assertGreater(rows.rowcount, 0)
                for row in rows:
                    for secret in secrets:
                        self.assertNotIn(secret, repr(row), table)


class AccessTests(LabTest):
    def server(self,suite):
        cls=Handler
        if suite:
            if not (Path(__file__).parent/"run.py").is_file():
                self.skipTest("Integrated suite not installed")
            import run
            if "revenueguard" not in run.PRODUCTS:
                self.skipTest("RevenueGuard not installed")
            self.enterContext(patch.object(run,"DB",self.db))
            self.project="revenueguard"
            cls=run.Workspace
        self.host=self.enterContext(ThreadingHTTPServer(("127.0.0.1",0),cls))
        self.host.lab=Workbench(self.db)
        thread=Thread(target=self.host.serve_forever,args=(.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.host.shutdown)
        self.cookie=""

    def call(self,path,data=None,*,status=200,form=False):
        headers={"Cookie":self.cookie}
        if data is not None:
            headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
            data=urlencode(data) if form else json.dumps(data)
        with closing(HTTPConnection(*self.host.server_address,timeout=6)) as client:
            client.request("GET" if data is None else "POST",path,data,headers)
            response=client.getresponse()
            raw=response.read()
            self.assertEqual(response.status,status,path)
            if response.getheader("Set-Cookie"):
                cookie=next(iter(SimpleCookie(response.getheader("Set-Cookie")).values()))
                self.assertTrue(cookie["httponly"])
                self.assertEqual(cookie["samesite"].lower(),"strict")
                self.cookie=f"{cookie.key}={cookie.value}"
            mime=response.headers.get_content_type()
            if raw and mime=="application/json":
                return json.loads(raw)
            if mime=="application/x-ndjson":
                events=[json.loads(line) for line in raw.splitlines()]
                self.assertEqual(events[-1]["type"],"result",events[-1].get("detail"))
                return events[-1]["run"]
            return raw.decode()

    def login(self,name="alex",org="agency"):
        self.call("/lab/login",dict(org=org,name=name,password=self.password),form=True,status=303)

    def flow(self,suite):
        self.server(suite)
        doc="W12" if suite else "DEPOT"
        censored="All twelve installations" if suite else "Alpine Optics supplies spare"
        question="When is the installation fee waived?" if suite else "How many projectors are ready?"
        acl={self.project:[doc]}
        self.account(docs=acl)
        self.account("reader","viewer",docs=acl)
        self.account("second","reviewer",org="remote",docs=acl)
        self.call("/lab/",status=302)
        self.assertIn("Sign in",self.call("/lab/login"))
        self.call("/lab/api/catalog",status=401)
        self.call("/lab/login",dict(org="agency",name="alex",password="wrong"),form=True,status=401)
        self.login()
        signed_in=self.cookie
        catalog=self.call("/lab/api/catalog")
        self.assertTrue(catalog["secure"])
        self.assertEqual(list(catalog["projects"]),[self.project])
        self.assertFalse(catalog["rollout"])
        self.assertIn("Calder",self.call("/lab/"))
        self.assertIn("CalderOperations",self.call("/lab/operations.js"))
        self.call("/lab/api/rollout",dict(action="state"),status=422)
        ops_path="/lab/api/operations"
        request=dict(project=self.project,action="run",question=question)
        session="/lab/api/session"
        chain="/lab/api/chain"
        first=self.call(session,request)
        self.assertEqual([d["id"] for d in first["docs"]],[doc])
        self.assertNotIn(censored,json.dumps(first))
        self.assertEqual(first["result"]["facts"],"")
        self.assertEqual([d["id"] for d in self.call(session,dict(request,stream=True))["docs"]],[doc])
        second=self.call(chain,request)
        self.assertNotIn(censored,json.dumps(second))
        self.assertEqual([d["id"] for d in second["sources"]],[doc])
        loaded=self.call(chain,dict(request,action="agents",id=second["id"]))
        self.assertEqual([d["id"] for d in loaded["docs"]],[doc])
        self.assertNotIn(censored,json.dumps(loaded))
        if suite:
            self.call("/revenueguard/api/state",status=422)
            self.call("/revenueguard/api/ask",request,status=422)
            import run
            # Single-product distributions do not register the other application routes.
            self.call("/invoiceiq/api/state",status=422 if "invoiceiq" in run.PRODUCTS else 404)
            self.call(session,dict(request,project="bidforge"),status=422)
        profile=self.call(ops_path,dict(request,action="status"))
        self.assertEqual(profile["user"]["role"],"operator")
        self.assertEqual(profile["runs"],4)
        self.call(ops_path,dict(request,action="enqueue",key="abcdefgh"))
        self.login("reader")
        self.assertEqual(self.call(ops_path,dict(request,action="status"))["jobs"],[])
        self.call(session,request,status=422)
        self.call(chain,request,status=422)
        self.call(ops_path,dict(request,action="enqueue",key="abcdefgh"),status=422)
        self.call(session,dict(request,action="remember",kind="semantic",text="hello"),status=422)
        self.login("second","remote")
        self.call(session,dict(request,action="load",parent=first["id"]),status=422)
        self.call(chain,dict(request,action="load",id=second["id"]),status=422)
        self.assertEqual(self.call(session,dict(request,action="preview"))["runs"],[])
        self.cookie=signed_in
        ops.provision(self.accounts,"agency","alex","operator",docs=acl)
        self.call("/lab/api/catalog",status=401)
        self.login()
        self.call(chain,dict(request,action="load",id=second["id"]),status=422)
        self.call(session,dict(request,action="load",parent=first["id"]),status=422)
        self.assertEqual(self.call(ops_path,dict(request,action="status"))["jobs"],[])
        self.call("/lab/logout",{},form=True,status=303)
        self.call("/lab/api/catalog",status=401)

    def test_standalone_sign_in_scope_history_and_logout(self):
        self.flow(False)

    def test_integrated_sign_in_scope_history_and_logout(self):
        self.flow(True)



class PolicyTests(LabTest):
    def test_context_is_bound_only_for_invocation(self):
        self.account(docs={"atlas":["DEPOT"]},denied=["jobs","model"])
        self.owner=self.identity()
        self.assertIsNone(ops.current_owner())
        with ops.bind(self.owner):
            self.assertEqual(ops.current_owner(),self.owner)
            with self.assertRaisesRegex(ValueError,"permission"):
                with ops.model_call(ops.current_owner(),"local"):
                    self.fail("No provider request expected")
        self.assertIsNone(ops.current_owner())
        with self.assertRaisesRegex(ValueError,"permission"):
            self.op("enqueue",question="A question",key="queued-job-1")
        self.assertEqual(self.op()["calls"],0)
        self.assertTrue(ops.allow(self.owner,"edit"))
        self.assertFalse(ops.allow(self.owner,"approve"))
        self.assertEqual(ops.case(self.owner,"atlas",dict(
            version=3,docs=[{"id":"DEPOT"},{"id":"OTHER"}],facts="hidden",checks=[{}],state={"private":1})),
            dict(version=3,docs=[{"id":"DEPOT"}],facts="",checks=[]))

    def test_password_not_saved_and_logins_rate_limited(self):
        self.account()
        self.assert_not_stored(self.accounts, "ops_accounts", self.password)
        token=ops._login(self.accounts,"agency","alex",self.password)
        self.assert_not_stored(self.accounts, "ops_sessions", token, self.password)
        with patch("calder.operations.time.time",return_value=time.time()+86400):
            self.assertIsNone(ops._session(self.accounts,token,self.db))
        for _ in range(6):
            self.assertIsNone(ops._login(self.accounts,"agency","alex","invalid credential"))
        with self.assertRaisesRegex(ValueError,"five minutes"):
            ops._login(self.accounts,"agency","alex",self.password)

    def test_shared_organization_does_not_share_personal_ids(self):
        self.account()
        self.account("review","reviewer")
        self.account("other","operator","elsewhere")
        a,b,c=self.identity(),self.identity("review"),self.identity("other","elsewhere")
        self.assertNotEqual(a,b)
        self.assertEqual(ops.team(a),ops.team(b))
        self.assertNotEqual(ops.team(a),ops.team(c))
        self.assertTrue(ops.allow(b,"approve"))
        self.assertFalse(ops.allow(b,"edit"))

    def test_daily_limits_and_failures_count_across_workers(self):
        self.account(calls=3,daily=1)
        self.owner=self.identity()
        ops.guard(self.owner,dict(action="step"))
        with self.assertRaisesRegex(ValueError,"limit"):
            ops.guard(self.owner,dict(action="run"))
        def attempt(i):
            try:
                with ops.model_call(self.owner,"mock"):
                    if i==0:
                        raise OSError("private message")
                return 1
            except OSError:
                return 1
            except ValueError:
                return 0
        self.assertEqual(attempt(0),1)
        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(sum(pool.map(attempt,range(1,8))),2)
        status=self.op()
        self.assertEqual((status["calls"],status["runs"]),(3,1))
        self.assertNotIn("private message",str(status))
        self.assertIn("model.failed",{e["event"] for e in status["events"]})

    def test_redaction_preserves_ordinary_evidence_and_numbers(self):
        value=dict(body=["agent@example.com", "Bearer exampletoken", "111-22-3333", "sk-DoesNotExist99",
                         "1234 1234 1234 1234", "api_key=topsecret"],password="private",
                   count=13,source="WO-811 at Hotel 11 costs $1,200.")
        masked=ops.redact(value)
        self.assertEqual(masked["password"],"[redacted]")
        self.assertTrue(all(i.startswith("[") for i in masked["body"]))
        self.assertEqual(masked["count"],13)
        self.assertEqual(masked["source"],value["source"])
        self.assertEqual(ops.protect(self.owner,value),value)

    def test_connector_reads_project_and_org_and_allowed_ids_only(self):
        self.account(docs={"atlas":["D1"]})
        self.owner=self.identity()
        path=self.root/"inventory.json"
        os.environ["CALDER_CONNECTOR_FILE"]=str(path)
        path.write_text(json.dumps([
            dict(org=org,project=project,id=key,title=title,text="There are eight projectors ready. Contact user@example.com.")
            for org,project,key,title in [("agency","atlas","D1","Inventory"),
                                          ("agency","atlas","D2","Restricted"),
                                          ("elsewhere","atlas","D1","Private"),
                                          ("agency","other","D1","Outside")]]))
        self.assertEqual(self.op("connector")["records"],[dict(id="D1",title="Inventory")])
        self.assertNotIn("user@example",str(ops.connector(self.owner,"atlas")))
        j=self.op("enqueue",question="How many projectors are ready?",source="connector",key="file-job")
        self.assertTrue(worker.work_once(Workbench(self.db),"file-reader"))
        item=self.op("job",id=j["id"])
        self.assertEqual(item["state"],"completed")
        self.assertEqual(item["result"]["sources"],[dict(id="D1",title="Inventory")])
        path.write_text("not JSON")
        with self.assertRaisesRegex(ValueError,"connector"):
            self.op("connector")

    def test_retention_previews_scope_and_rejects_stale_counts(self):
        lab=Workbench(self.db)
        lab.open(self.owner,"atlas",dict(action="run"))
        lab.open("elsewhere","atlas",dict(action="run"))
        with storage.connect(self.db) as db:
            db.execute("UPDATE calder_runs SET created='2020-01-01' WHERE project='atlas'")
            with patch("calder.memory._utcnow",return_value=__import__("datetime").datetime(2020,1,1)):
                Memory(db,self.owner,"atlas").remember("episodic","Old note")
        preview=self.op("retention",days=30)
        self.assertEqual(preview["counts"]["calder_runs"],1)
        self.assertEqual(preview["counts"]["episodes to retire"],1)
        with self.assertRaisesRegex(ValueError,"scope changed"):
            self.op("retention",days=29,confirm=preview["token"])
        self.assertTrue(self.op("retention",days=30,confirm=preview["token"])["applied"])
        self.assertEqual(sum(self.op("retention",days=30)["counts"].values()),0)
        with storage.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT owner FROM calder_runs").fetchall(),[("elsewhere",)])
            self.assertNotIn("Old note",[m["text"] for m in Memory(db,self.owner,"atlas").recent()])


class RemoteConnectorTests(LabTest):
    class Reply(BytesIO):
        def __init__(self,data,status=200,**headers):
            super().__init__(data)
            self.status=status
            self.getheader={"Content-Type":"application/json",**headers}.get

    def setUp(self):
        super().setUp()
        self.token=secrets.token_urlsafe(24)
        os.environ.update(CALDER_CONNECTOR_URL="https://records.invalid:8443/approved",
                          CALDER_CONNECTOR_TOKEN=self.token)
        self.transport=self.enterContext(patch("calder.operations.HTTPSConnection"))
        self.client=self.transport.return_value
        self.account(docs={"atlas":["DEPOT"]})
        self.owner=self.identity()
        self.row=dict(id="DEPOT",org="agency",project="atlas",title="Depot",text="Eight projectors are ready.")

    def read(self):
        return self.op("connector",connector_revision=ops.connector_revision())

    def test_server_only_url_scoped_get_and_worker(self):
        status=self.op()
        self.assertEqual(status["connector_kind"],"https")
        self.transport.assert_not_called()
        response=json.dumps([self.row,dict(self.row,org="other"),dict(self.row,id="OTHER"),
                             dict(self.row,project="other")]).encode()
        self.client.getresponse.side_effect=lambda:self.Reply(response)
        records=self.read()
        self.transport.assert_called_once_with("records.invalid",8443,timeout=8)
        self.client.request.assert_called_once_with("GET","/approved?org=agency&project=atlas",
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/json","Accept-Encoding":"identity"})
        self.assertEqual(records,dict(records=[dict(id="DEPOT",title="Depot")]))
        j=self.op("enqueue",key="read-remote",source="connector",question="How many projectors are ready?",
                  connector_revision=ops.connector_revision())
        self.assertEqual(self.client.request.call_count,1)
        self.assertTrue(worker.work_once(Workbench(self.db),"worker"))
        result=self.op("job",id=j["id"])
        self.assertEqual(result["state"],"completed")
        self.assertEqual(self.client.request.call_count,2)
        for sensitive in (self.token,"records.invalid"):
            self.assertNotIn(sensitive,str((self.op(),status,records,result)))
        self.assert_not_stored(self.db, "ops_jobs", self.token, "records.invalid")

    def test_fail_closed_on_missing_or_invalid_configuration(self):
        for url in ("http://records.invalid", "https://user:password@records.invalid", "https://bad.invalid/#private",
                    "https://records.invalid/?api_key="+self.token,"https://records.invalid:0/a", "https://records.invalid:wrong"):
            with patch.dict(os.environ,CALDER_CONNECTOR_URL=url),self.assertRaisesRegex(ValueError,"configuration"):
                self.read()
        for bad in ("","token\r\nInvalid: reply"):
            with patch.dict(os.environ,CALDER_CONNECTOR_TOKEN=bad),self.assertRaisesRegex(ValueError,"configuration"):
                self.read()
        with patch.dict(os.environ,CALDER_CONNECTOR_FILE="also-configured"),self.assertRaises(ValueError):
            self.read()
        with self.assertRaisesRegex(ValueError,"access"):
            ops.connector(self.owner,"revenueguard",revision=ops.connector_revision())
        with self.assertRaisesRegex(ValueError,"changed"):
            self.op("connector")
        self.transport.assert_not_called()

    def test_no_redirect_and_bounded_untrusted_response(self):
        for response in (
            self.Reply(b"[]",302,Location="https://other.invalid"),
            self.Reply(b"[]",**{"Content-Type":"text/html"}),
            self.Reply(b"[]",**{"Content-Length":"2000001"}),
            self.Reply(b"[]",**{"Content-Length":"500"}),
            self.Reply(b" "*2_000_001),
            self.Reply(json.dumps([self.row]*513).encode()),
            self.Reply(json.dumps([dict(self.row,text=self.token)]).encode()),
            self.Reply(b"{")):
            self.client.getresponse.return_value=response
            self.client.request.reset_mock()
            with self.assertRaisesRegex(ValueError,"connector") as exc:
                self.read()
            self.assertNotIn(self.token,str(exc.exception))
            self.client.request.assert_called_once()
            self.assertTrue(response.closed)
        self.client.getresponse.side_effect=TimeoutError(self.token)
        with self.assertRaises(ValueError) as exc:
            self.read()
        self.assertNotIn(self.token,str(exc.exception))
        self.assertNotIn(self.token,str(self.op()))

    def test_connector_revision_protects_queue_and_open_tab(self):
        revision=ops.connector_revision()
        job=self.op("enqueue",key="stale-job",source="connector",question="How many projectors are ready?",
                    connector_revision=revision)
        os.environ["CALDER_CONNECTOR_URL"]="https://other.invalid/v1"
        with self.assertRaisesRegex(ValueError,"changed"):
            self.op("connector",connector_revision=revision)
        self.assertTrue(worker.work_once(Workbench(self.db),"worker"))
        self.assertEqual(self.op("job",id=job["id"])["state"],"failed")
        self.transport.assert_not_called()


class WorkerTests(LabTest):
    def submit(self,key="queued-1",question="How many projectors are ready?"):
        return self.op("enqueue",key=key,question=question)

    def test_lease_fencing_and_cancellation(self):
        job=self.submit()
        with storage.connect(self.db) as db:
            old=worker.claim(db,"old",["atlas"])
            self.assertTrue(worker.renew(db,old))
            self.assertIsNone(worker.claim(db,"current",["atlas"]))
            self.assertIsNone(worker.claim(db,"other-product",["not-atlas"],now=time.time()+90))
            current=worker.claim(db,"current",["atlas"],now=time.time()+90)
            self.assertEqual(old["id"],current["id"])
            self.assertFalse(worker.finish(db,old,dict(answer="obsolete")))
            self.assertEqual(self.op("cancel",id=job["id"])["state"],"cancelled")
            self.assertFalse(worker.finish(db,current,dict(answer="late")))
            self.assertFalse(worker.renew(db,current))
        self.assertEqual(self.op("job",id=job["id"]),dict(state="cancelled",result=None))

    def test_poison_job_exhausts_retry_budget(self):
        job=self.submit()
        with storage.connect(self.db) as db:
            start=time.time()
            for i in range(worker.ATTEMPTS):
                self.assertTrue(worker.claim(db,"retry",["atlas"],now=start+100*i))
            self.assertIsNone(worker.claim(db,"retry",["atlas"],now=start+1000))
        self.assertEqual(self.op("job",id=job["id"])["state"],"failed")

    def test_duplicate_submission_and_parallel_consumers(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            submitted=list(pool.map(lambda _:self.submit(),range(5)))
        self.assertEqual(len({o["id"] for o in submitted}),1)
        self.assertEqual(sum(o["reused"] for o in submitted),4)
        with self.assertRaisesRegex(ValueError,"already"):
            self.submit(question="What about other stock?")
        with ThreadPoolExecutor(max_workers=3) as pool:
            done=list(pool.map(lambda n:worker.work_once(Workbench(self.db),"worker-"+str(n)),range(3)))
        self.assertEqual(sum(done),1)
        self.assertEqual(self.op()["counts"],{"completed":1})
        self.assertEqual(self.op()["jobs"][0]["attempts"],1)
        job=submitted[0]["id"]
        result=self.op("job",id=job)
        self.assertEqual(result["result"]["status"],"answered")
        with self.assertRaisesRegex(ValueError,"unavailable"):
            ops.handle(ops.Owner("different",self.db),dict(action="job",project="atlas",id=job))

    def test_worker_rechecks_grants_before_processing(self):
        self.account()
        self.owner=self.identity()
        job=self.submit()
        ops.provision(self.accounts,"agency","alex","viewer")
        dispatched=[]
        self.assertTrue(worker.work_once(Workbench(self.db),"worker",dispatch=lambda *a:dispatched.append(a)))
        self.assertEqual(dispatched,[])
        self.assertEqual(self.op("job",id=job["id"])["state"],"failed")
        self.owner=self.identity()
        self.assertEqual(self.op()["jobs"],[])


if __name__=="__main__":
    unittest.main()
