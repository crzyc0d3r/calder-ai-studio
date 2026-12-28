"""Read-only jobs with transactional PostgreSQL leases and fenced result delivery."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import re
import secrets
import psycopg
from threading import Event, Thread
import time

from . import operations as ops, storage
from .lab import Workbench, sample
from .runtime import Team


LEASE = 45
ATTEMPTS = 3


def enqueue(db,owner,project,body):
    ops.require(owner,"jobs")
    q=body.get("question")
    key=body.get("key")
    if not isinstance(key,str) or not re.fullmatch("[A-Za-z0-9_.-]{8,96}",key):
        raise ValueError("Submit a unique operation key.")
    mode=body.get("mode","auto")
    if mode not in ("auto","lexical","hybrid","dense","graph"):
        raise ValueError("Select an offline retrieval method.")
    source=body.get("source","case")
    if source not in ("case","connector"):
        raise ValueError("Select this project or the connector.")
    revision=None
    if source=="connector":
        ops.require(owner,"connector")
        revision=ops.connector_revision()
        if not revision:
            raise ValueError("Configure a connector first.")
        if (ops.connector_kind()=="https" or "connector_revision" in body) and body.get("connector_revision")!=revision:
            raise ValueError("Connector changed. Refresh Studio and choose the source again.")
    if not isinstance(q,str) or not 2<=len(q.strip())<=320:
        raise ValueError("Enter a question of 2–320 characters.")
    payload=json.dumps(dict(question=ops.redact(q.strip()),mode=mode,source=source,revision=revision))
    # Serialize the account limit and its idempotency check across projects.
    storage.lock(db,"job-submit",owner)
    old=db.execute("SELECT id,payload FROM ops_jobs WHERE owner=%s AND project=%s AND k=%s",
                   (owner,project,key)).fetchone()
    if old:
        if old[1]!=payload:
            raise ValueError("This operation key has already been used for another request.")
        return dict(id=old[0],reused=True)
    pending=db.execute("SELECT count(*) FROM ops_jobs WHERE owner=%s AND state IN ('queued','running')",
                       (owner,)).fetchone()[0]
    if pending>=25:
        raise ValueError("Up to 25 pending jobs are allowed per account.")
    ops._reserve(owner,"runs","job")
    job=secrets.token_hex(12)
    now=ops._now()
    db.execute("""INSERT INTO ops_jobs(id,owner,project,k,created,updated,state,attempts,payload)
                  VALUES(%s,%s,%s,%s,%s,%s,'queued',0,%s)""",(job,owner,project,key,now,now,payload))
    ops._event(db,owner,"job.queued",project+" · "+job[:8])
    return dict(id=job,reused=False)


def _realm():
    accounts=os.environ.get("CALDER_ACCOUNTS")
    return ops._digest(accounts) if accounts else "local"


def status(db,owner,project):
    workers=db.execute("SELECT id,seen,projects FROM ops_workers WHERE realm=%s AND seen>%s",
                       (_realm(),time.time()-90))
    active=[dict(id=key.split(":")[-1],transport="broker" if key.startswith("net:") else "local",
                 seen=datetime.fromtimestamp(seen,timezone.utc).isoformat())
            for key,seen,projects in workers if project in json.loads(projects)
            and (not key.startswith("net:") or key.startswith("net:"+ops._digest(owner.org)[:16]+":"))]
    counts=dict(db.execute("SELECT state,count(*) FROM ops_jobs WHERE owner=%s AND project=%s GROUP BY state",
                           (owner,project)))
    jobs=db.execute("""SELECT id,updated,state,attempts,payload FROM ops_jobs
                       WHERE owner=%s AND project=%s ORDER BY created DESC,seq DESC LIMIT 30""",(owner,project))
    return dict(workers=active,counts=counts,
                jobs=[dict(id=k,updated=stamp,state=s,attempts=n,**json.loads(p))
                      for k,stamp,s,n,p in jobs])


def _job_id(job):
    if not isinstance(job,str) or not re.fullmatch("[0-9a-f]{24}",job):
        raise ValueError("Select a valid job.")
    return job


def detail(db,owner,project,job):
    row=db.execute("SELECT result,state FROM ops_jobs WHERE owner=%s AND project=%s AND id=%s",
                   (owner,project,_job_id(job))).fetchone()
    if not row:
        raise ValueError("Job unavailable.")
    return dict(state=row[1],result=json.loads(row[0]) if row[0] else None)


def cancel(db,owner,project,job):
    ops.require(owner,"jobs")
    changed=db.execute("""UPDATE ops_jobs SET state='cancelled',updated=%s,fence=NULL,lease=NULL
        WHERE owner=%s AND project=%s AND id=%s AND state IN ('queued','running')""",
                       (ops._now(),owner,project,_job_id(job))).rowcount
    if changed:
        ops._event(db,owner,"job.cancelled",project+" · "+job[:8])
    return detail(db,owner,project,job)


def _heartbeat(db,worker,projects,now):
    db.execute("""INSERT INTO ops_workers VALUES(%s,%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET seen=excluded.seen, projects=excluded.projects, realm=excluded.realm""",
               (worker,now,json.dumps(sorted(projects)),_realm()))


def claim(db, worker, projects, *, now=None, owners=None):
    """Commit one claim before doing any work, skipping rows held by other workers."""
    now=time.time() if now is None else now
    projects=list(projects)
    _heartbeat(db,worker,projects,now)
    if owners is None:
        scope="left(owner,2)='u:'" if os.environ.get("CALDER_ACCOUNTS") else "left(owner,2)<>'u:'"
        params=(projects,now,ATTEMPTS)
    else:
        scope="owner=ANY(%s::text[])"
        params=(list(owners),projects,now,ATTEMPTS)
    # Avoid blocking unrelated claims on a locked final-attempt row.
    db.execute(f"""WITH exhausted AS (
            SELECT id FROM ops_jobs
            WHERE {scope} AND project=ANY(%s::text[]) AND state='running'
              AND lease<=%s AND attempts>=%s FOR UPDATE SKIP LOCKED
        ) UPDATE ops_jobs AS j SET state='failed',result=%s,updated=%s,lease=NULL,fence=NULL
          FROM exhausted WHERE j.id=exhausted.id""",
        (*params,json.dumps(dict(error="Worker lease expired repeatedly.")),ops._now()))
    fence=secrets.token_hex(16)
    row=db.execute(f"""WITH next_job AS (
            SELECT id FROM ops_jobs
            WHERE {scope} AND project=ANY(%s::text[])
              AND (state='queued' OR (state='running' AND lease<=%s)) AND attempts<%s
            ORDER BY created,seq LIMIT 1 FOR UPDATE SKIP LOCKED
        ) UPDATE ops_jobs AS j SET state='running',updated=%s,attempts=j.attempts+1,
                worker=%s,lease=%s,fence=%s
          FROM next_job WHERE j.id=next_job.id
          RETURNING j.id,j.owner,j.project,j.payload""",
        (*params,ops._now(),worker,now+LEASE,fence)).fetchone()
    db.commit()
    if row:
        job,owner,project,payload=row
        return dict(id=job,owner=owner,project=project,payload=json.loads(payload),fence=fence)


def renew(db,job):
    changed=db.execute("""UPDATE ops_jobs SET lease=extract(epoch FROM clock_timestamp())+%s
        WHERE id=%s AND state='running' AND fence=%s AND lease>extract(epoch FROM clock_timestamp())""",
        (LEASE,job["id"],job["fence"])).rowcount
    db.commit()
    return bool(changed)


def _keep_alive(database,job,worker,projects,stop):
    while not stop.wait(LEASE/3):
        try:
            with storage.connect(database) as db:
                _heartbeat(db,worker,projects,time.time())
                if not renew(db,job):
                    return
        except psycopg.OperationalError:
            continue


def finish(db,job,result,*,failed=False,owner=None):
    """A cancelled, expired or reassigned job cannot publish a late result."""
    key=job["id"]
    state="failed" if failed else "completed"
    changed=db.execute("""UPDATE ops_jobs SET state=%s,updated=%s,result=%s,lease=NULL,fence=NULL
        WHERE id=%s AND fence=%s AND state='running' AND lease>extract(epoch FROM clock_timestamp())""",
        (state,ops._now(),json.dumps(ops.redact(result),allow_nan=False),key,job["fence"])).rowcount
    if changed and owner is not None:
        ops._event(db,owner,"job."+state,job["project"]+" · "+key[:8])
    db.commit()
    return bool(changed)


def capture(lab,owner,project,payload):
    """Capture on execution. A retry can read a newer revision, but never changes business data."""
    question=payload["question"]
    if payload["source"]=="connector":
        docs=ops.connector(owner,project,revision=payload.get("revision"))
        snapshot=dict(docs=docs,facts="",checks=[],version=ops._digest(json.dumps(docs,sort_keys=True))[:12])
    else:
        snapshot=lab.capture(owner,project,question) if lab.capture else sample(project,question)
    snapshot=ops.case(owner,project,snapshot)
    if not snapshot["docs"]:
        raise ValueError("No eligible records for this project.")
    return snapshot


def answer(snapshot,payload):
    question=payload["question"]
    engine=Team(snapshot["docs"],facts=snapshot.get("facts",""),checks=snapshot.get("checks",[]))
    run=engine.run(question,config=dict(mode=payload["mode"],model=False))
    return dict(status=run["status"],version=snapshot["version"],answer=run["answer"],
                steps=[e["title"] for e in run["events"]],method=run["method"],
                sources=[{"id":d["id"],"title":d["title"]} for d in run["sources"]])


def investigate(lab,owner,project,payload):
    return answer(capture(lab,owner,project,payload),payload)


def work_once(lab, worker, *, dispatch=investigate):
    with storage.connect(lab.database) as db:
        job=claim(db,worker,lab.projects)
    if not job:
        return False
    stopped=Event()
    thread=Thread(target=_keep_alive,args=(lab.database,job,worker,lab.projects,stopped),daemon=True)
    thread.start()
    owner=None
    failed=False
    try:
        owner=ops.resolve(job["owner"],lab.database)
        if not owner:
            raise ValueError("Access has changed.")
        ops.require(owner,"jobs")
        with ops.bind(owner):
            result=dispatch(lab,owner,job["project"],job["payload"])
        if not ops.resolve(job["owner"],lab.database):
            raise ValueError("Access has changed.")
    except Exception:
        # Never serialize connector paths, credentials or third-party exception contents.
        failed=True
        result=dict(error="Check access, the configured source and project records.")
    finally:
        stopped.set()
        thread.join(timeout=1)
    with storage.connect(lab.database) as db:
        finish(db,job,result,failed=failed,owner=owner)
    return True


def main():
    parser=argparse.ArgumentParser(description="Consume read-only Calder jobs on this host.")
    parser.add_argument("--db",help="PostgreSQL workspace schema")
    parser.add_argument("--suite",action="store_true",help="Use the installed business products")
    parser.add_argument("--once",action="store_true",help="Claim at most one job, then stop")
    args=parser.parse_args()
    if args.suite:
        import lab_bridge
        import run
        if args.db:
            run.DB=args.db
        lab=lab_bridge.build(run.DB,run.PRODUCTS,run.transact)
    else:
        lab=Workbench(args.db or storage.database("calder"))
    worker=secrets.token_hex(5)
    print("Worker",worker,"watching",", ".join(lab.projects),flush=True)
    try:
        while True:
            worked=work_once(lab,worker)
            if args.once:
                break
            if not worked:
                time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        with storage.connect(lab.database) as db:
            db.execute("DELETE FROM ops_workers WHERE id=%s",(worker,))


if __name__=="__main__":
    main()
