"""Organization-scoped queue broker and stateless offline investigation workers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import hmac
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import ssl
import tempfile
from threading import Thread, Event
import time
from urllib.parse import urlsplit

from . import operations as ops, worker
from .lab import Workbench

URL="http://127.0.0.1:48921"
LIMIT=2_000_000


def _token(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",value):
        raise ValueError("Set CALDER_BROKER_TOKEN to a random URL-safe secret of at least 32 characters.")
    return value


def _scopes(org):
    accounts=os.environ.get("CALDER_ACCOUNTS")
    if not accounts:
        if org!="Local":
            raise ValueError()
        return None
    with closing(sqlite3.connect(accounts,timeout=5)) as db:
        return [row[0] for row in db.execute("SELECT scope FROM ops_accounts WHERE org=?",(org,))]


def _authorize(scope,database,org):
    owner=ops.resolve(scope,database)
    if not owner or owner.org!=org or not ops.allow(owner,"jobs"):
        raise ValueError("This grant is no longer active.")
    return owner


def _validate(value):
    if (not isinstance(value,dict) or set(value)!={"steps","status","answer","method","version","sources"}
            or not all(isinstance(value[k],str) for k in ("status","answer","method"))
            or type(value["version"]) not in (str,int)
            or not isinstance(value["steps"],list) or len(value["steps"])>256
            or not all(isinstance(s,str) for s in value["steps"])
            or not isinstance(value["sources"],list) or len(value["sources"])>100
            or len(json.dumps(value,allow_nan=False))>65536):
        raise ValueError()
    for s in value["sources"]:
        if not isinstance(s,dict) or set(s)!={"title","id"} or not all(isinstance(v,str) for v in s.values()):
            raise ValueError()


def _dispatch(lab,org,action,body):
    if not isinstance(body,dict) or not re.fullmatch("[a-f0-9]{16}",body.get("worker","")):
        raise ValueError()
    key="net:"+ops._digest(org)[:16]+":"+body["worker"]
    with closing(sqlite3.connect(lab.database,timeout=8)) as db:
        if action=="claim":
            job=worker.claim(db,key,lab.projects,owners=_scopes(org))
            if not job:
                return {"job":None}
            try:
                owner=_authorize(job["owner"],lab.database,org)
                payload={k:job["payload"][k] for k in ("question","mode")}
                with ops.bind(owner):
                    case=worker.capture(lab,owner,job["project"],job["payload"])
                # Send only the offline inputs, excluding owner IDs and connector credentials.
                snapshot=ops.redact({k:case[k] for k in ("docs","facts","checks","version") if k in case})
                snapshot["docs"]=[{k:d[k] for k in ("id","title","text","kind") if k in d}
                                  for d in snapshot["docs"]]
                out={"job":dict(id=job["id"],fence=job["fence"],snapshot=snapshot,payload=payload)}
                if len(json.dumps(out,allow_nan=False))>LIMIT:
                    raise ValueError()
                _authorize(job["owner"],lab.database,org)
                return out if worker.renew(db,job) else {"job":None}
            except Exception:
                worker.finish(db,job,{"error":"Check source access and snapshot size."},failed=True)
                return {"job":None}
        jid=worker._job_id(body.get("id"))
        fence=body.get("fence")
        if not isinstance(fence,str) or not re.fullmatch("[0-9a-f]{32}",fence):
            raise ValueError()
        row=db.execute("""SELECT owner,project FROM ops_jobs WHERE id=? AND worker=? AND fence=?
                          AND state='running' AND lease>?""",(jid,key,fence,time.time())).fetchone()
        if not row:
            return {"accepted":False}
        job=dict(id=jid,fence=fence,project=row[1])
        try:
            owner=_authorize(row[0],lab.database,org)
        except ValueError:
            worker.finish(db,job,{"error":"Account grant changed."},failed=True)
            return {"accepted":False}
        if action=="renew":
            with db:
                worker._heartbeat(db,key,lab.projects,time.time())
            return {"accepted":worker.renew(db,job)}
        if action=="finish":
            result=body.get("result")
            _validate(result)
            return {"accepted":worker.finish(db,job,result,owner=owner)}
        if action=="fail":
            return {"accepted":worker.finish(db,job,{"error":"Remote investigation failed."},
                                             failed=True,owner=owner)}
        raise ValueError()


class _Broker(BaseHTTPRequestHandler):
    timeout=12

    def handle(self):
        try:
            super().handle()
        except (ssl.SSLError,ConnectionError):
            # Failed TLS handshakes and clients that disconnect during a job are expected.
            self.close_connection=True

    def log_message(self,*_):
        pass

    def reply(self,code,value):
        raw=json.dumps(value,allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path!="/healthz":
            return self.reply(404,{})
        ready=ops.healthy(self.server.lab.database)
        return self.reply(200 if ready else 503,{"ready":ready})

    def do_POST(self):
        auth=self.headers.get_all("Authorization") or []
        if (len(auth)!=1 or not hmac.compare_digest(auth[0].encode(),self.server.secret)
                or "Origin" in self.headers):
            return self.reply(403,{})
        if self.path not in ("/claim","/renew","/finish","/fail"):
            return self.reply(404,{})
        lengths=self.headers.get_all("Content-Length") or []
        if (len(lengths)!=1 or not re.fullmatch("[0-9]{1,6}",lengths[0]) or int(lengths[0])>131072
                or self.headers.get_content_type()!="application/json" or "Transfer-Encoding" in self.headers):
            return self.reply(400,{})
        try:
            raw=self.rfile.read(int(lengths[0]))
            if len(raw)!=int(lengths[0]):
                raise ValueError()
            result=_dispatch(self.server.lab,self.server.org,self.path[1:],json.loads(raw))
        except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
            return self.reply(400,{})
        except sqlite3.Error:
            return self.reply(503,{})
        self.reply(200,result)


def broker(lab,token,*,host="127.0.0.1",port=48921,org="",cert=None,key=None):
    secret=("Bearer "+_token(token)).encode()
    accounts=os.environ.get("CALDER_ACCOUNTS")
    if host!="127.0.0.1" and not (accounts and cert and key):
        raise ValueError("Non-loopback brokers require TLS and an account directory.")
    if bool(cert)!=bool(key):
        raise ValueError("Provide both a certificate and key.")
    if accounts:
        org=ops._identity(org)
        if not ops.healthy(lab.database) or not _scopes(org):
            raise ValueError("Choose a provisioned CALDER_BROKER_ORG and valid accounts file.")
    elif org or ops._proxy_active():
        raise ValueError("An organization broker requires an account directory.")
    else:
        org="Local"
    with closing(sqlite3.connect(lab.database,timeout=8)) as db:
        worker.schema(db)
    if cert:
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert,key)
    server=ThreadingHTTPServer((host,port),_Broker)
    server.lab,server.secret,server.org=lab,secret,org
    if cert:
        # Defer the TLS handshake to the individual handler with its bounded socket timeout.
        server.socket=ctx.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
    return server


def _send(url,action,token="",**body):
    target=urlsplit(url)
    if (not target.hostname or target.port==0 or target.path not in ("","/") or re.search(r"[@#?\\\s]",url)
            or action not in ("claim","renew","finish","fail","healthz")):
        raise ValueError("Use a broker origin without a path or credentials.")
    if target.scheme=="https":
        ctx=ssl.create_default_context(cafile=os.environ.get("CALDER_CLUSTER_CA"))
        conn=HTTPSConnection(target.hostname,target.port,timeout=20,context=ctx)
    elif target.scheme=="http" and target.hostname=="127.0.0.1":
        conn=HTTPConnection(target.hostname,target.port,timeout=20)
    else:
        raise ValueError("Use a verified HTTPS broker or numeric loopback HTTP.")
    with closing(conn):
        if action=="healthz":
            conn.request("GET","/healthz")
        else:
            raw=json.dumps(body,allow_nan=False).encode()
            conn.request("POST","/"+action,body=raw,headers={"Authorization":"Bearer "+_token(token),
                                                           "Content-Type":"application/json"})
        with closing(conn.getresponse()) as r:
            if r.status in (429,502,503,504):
                raise ConnectionError("Broker temporarily unavailable.")
            if r.status!=200 or r.getheader("Content-Type")!="application/json":
                raise ValueError("Broker declined the request (HTTP "+str(r.status)+").")
            raw=r.read(LIMIT+1)
            if len(raw)>LIMIT:
                raise ValueError("Response too large.")
            if token and token.encode() in raw:
                raise ValueError("Broker response contains a credential.")
            payload=json.loads(raw)
            if not isinstance(payload,dict):
                raise ValueError("Malformed broker response.")
            return payload


def process_once(url,token,identity):
    task=_send(url,"claim",token,worker=identity)["job"]
    if not task:
        return False
    lease=dict(id=task["id"],fence=task["fence"],worker=identity)
    stop=Event()

    def keep_alive():
        while not stop.wait(worker.LEASE/3):
            try:
                if not _send(url,"renew",token,**lease)["accepted"]:
                    return
            except (OSError,ValueError,HTTPException):
                continue

    pulse=Thread(target=keep_alive,daemon=True)
    pulse.start()
    try:
        try:
            result=worker.answer(task["snapshot"],task["payload"])
            _validate(result)
        except Exception:
            _send(url,"fail",token,**lease)
        else:
            _send(url,"finish",token,**lease,result=result)
    finally:
        stop.set()
        pulse.join(1)
    return True


@contextmanager
def serving(server):
    with server:
        bg=Thread(target=server.serve_forever,kwargs={"poll_interval":0.05},daemon=True)
        bg.start()
        try:
            yield "http://127.0.0.1:"+str(server.server_port)
        finally:
            server.shutdown()
            bg.join(1)


def load(jobs=24,workers=4):
    """Run a temporary synthetic queue through a real local HTTP broker."""
    if not (1<=jobs<=500 and 1<=workers<=16):
        raise ValueError("Choose 1–500 jobs and 1–16 workers.")
    if os.environ.get("CALDER_ACCOUNTS") or ops._proxy_active():
        raise ValueError("Run this isolated benchmark in a clean shell without account or proxy settings.")
    with tempfile.TemporaryDirectory() as folder:
        db=Path(folder)/"benchmark.sqlite3"
        lab=Workbench(db)
        token=secrets.token_urlsafe(32)
        for i in range(jobs):
            ops.handle(ops.Owner("sample"+str(i//25),db),dict(action="enqueue",project="atlas",
                       key="sample-job-"+str(i),question="How many projectors are ready at Harbor Depot?"))
        with serving(broker(lab,token,port=0)) as url:
            def drain(_):
                identity=secrets.token_hex(8)
                elapsed=[]
                while True:
                    started=time.perf_counter()
                    if not process_once(url,token,identity):
                        return elapsed
                    elapsed.append((time.perf_counter()-started)*1000)
            start=time.perf_counter()
            with ThreadPoolExecutor(workers) as pool:
                timings=sorted(n for batch in pool.map(drain,range(workers)) for n in batch)
            duration=time.perf_counter()-start
        with closing(sqlite3.connect(db)) as conn:
            completed=conn.execute("SELECT count(*) FROM ops_jobs WHERE state='completed' AND attempts=1").fetchone()[0]
        if completed!=jobs or len(timings)!=jobs:
            raise ValueError("Not all jobs completed in one attempt.")
        return dict(jobs=completed,workers=workers,seconds=round(duration,3),jobs_per_second=round(jobs/duration,2),
                    p95_claim_to_report_ms=round(timings[math.ceil(.95*jobs)-1],2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest="mode",required=True)
    host=modes.add_parser("broker")
    host.add_argument("--host",default="127.0.0.1")
    host.add_argument("--port",type=int,default=48921)
    host.add_argument("--db",type=Path)
    host.add_argument("--suite",action="store_true")
    host.add_argument("--cert")
    host.add_argument("--key")
    consumer=modes.add_parser("worker")
    consumer.add_argument("--url",default=URL)
    consumer.add_argument("--once",action="store_true")
    health=modes.add_parser("check")
    health.add_argument("--url",default=URL)
    bench=modes.add_parser("load")
    bench.add_argument("--jobs",type=int,default=24)
    bench.add_argument("--workers",type=int,default=4)
    args=parser.parse_args()
    try:
        if args.mode=="load":
            print(json.dumps(load(args.jobs,args.workers),indent=2))
            return
        if args.mode=="check":
            if _send(args.url,"healthz").get("ready") is not True:
                raise ValueError("Service not ready.")
            print("Ready")
            return
        token=_token(os.environ.get("CALDER_BROKER_TOKEN",""))
        if args.mode=="broker":
            if args.suite:
                import lab_bridge
                import run
                if args.db:
                    run.DB=args.db
                lab=lab_bridge.build(run.DB,run.PRODUCTS,run.transact)
            else:
                lab=Workbench(args.db or "calder.sqlite3")
            with broker(lab,token,host=args.host,port=args.port,cert=args.cert,key=args.key,
                        org=os.environ.get("CALDER_BROKER_ORG","")) as server:
                print("Broker ready on port",server.server_port,flush=True)
                server.serve_forever()
        else:
            identity=secrets.token_hex(8)
            print("Worker",identity,flush=True)
            delay=1
            while True:
                try:
                    active=process_once(args.url,token,identity)
                    if args.once:
                        return
                    delay=1
                    if not active:
                        time.sleep(2)
                except (OSError,HTTPException):
                    if args.once:
                        raise
                    print("Broker connection interrupted. Retrying.",flush=True)
                    time.sleep(delay)
                    delay=min(delay*2,30)
    except (OSError,HTTPException,ValueError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass


if __name__=="__main__":
    main()
