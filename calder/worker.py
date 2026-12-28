"""Read-only jobs with transactional SQLite leases and fenced result delivery."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Event, Thread
import time

from . import operations as ops
from .lab import Workbench, sample
from .runtime import Team


LEASE = 45
ATTEMPTS = 3


def schema(db):
    ops._journal(db)
    db.execute("""CREATE TABLE IF NOT EXISTS ops_jobs (
        id TEXT PRIMARY KEY,owner TEXT NOT NULL,project TEXT NOT NULL,k TEXT NOT NULL,
        created TEXT NOT NULL,updated TEXT NOT NULL,state TEXT NOT NULL,attempts INTEGER NOT NULL,
        payload TEXT NOT NULL,worker TEXT,lease REAL,fence TEXT,result TEXT,
        UNIQUE(owner,project,k))""")
    db.execute("CREATE INDEX IF NOT EXISTS ops_jobs_claim ON ops_jobs(state, lease, created)")
    db.execute("CREATE TABLE IF NOT EXISTS ops_workers (id TEXT PRIMARY KEY, seen REAL, projects TEXT, realm TEXT)")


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
    db.execute("BEGIN IMMEDIATE")
    old=db.execute("SELECT id,payload FROM ops_jobs WHERE owner=? AND project=? AND k=?",
                   (owner,project,key)).fetchone()
    if old:
        if old[1]!=payload:
            raise ValueError("This operation key has already been used for another request.")
        return dict(id=old[0],reused=True)
    pending=db.execute("SELECT count(*) FROM ops_jobs WHERE owner=? AND state IN ('queued','running')",
                       (owner,)).fetchone()[0]
    if pending>=25:
        raise ValueError("Up to 25 pending jobs are allowed per account.")
    ops._reserve(owner,"runs","job")
    job=secrets.token_hex(12)
    now=ops._now()
    db.execute("""INSERT INTO ops_jobs(id,owner,project,k,created,updated,state,attempts,payload)
                  VALUES(?,?,?,?,?,?,'queued',0,?)""",(job,owner,project,key,now,now,payload))
    ops._event(db,owner,"job.queued",project+" · "+job[:8])
    return dict(id=job,reused=False)


def _realm():
    path=os.environ.get("CALDER_ACCOUNTS")
    return ops._digest(str(Path(path).resolve())) if path else "local"


def status(db,owner,project):
    workers=db.execute("SELECT id,seen,projects FROM ops_workers WHERE realm=? AND seen>?",
                       (_realm(),time.time()-90))
    active=[dict(id=key.split(":")[-1],transport="broker" if key.startswith("net:") else "local",
                 seen=datetime.fromtimestamp(seen,timezone.utc).isoformat())
            for key,seen,projects in workers if project in json.loads(projects)
            and (not key.startswith("net:") or key.startswith("net:"+ops._digest(owner.org)[:16]+":"))]
    counts=dict(db.execute("SELECT state,count(*) FROM ops_jobs WHERE owner=? AND project=? GROUP BY state",
                           (owner,project)))
    jobs=db.execute("""SELECT id,updated,state,attempts,payload FROM ops_jobs
                       WHERE owner=? AND project=? ORDER BY created DESC,rowid DESC LIMIT 30""",(owner,project))
    return dict(workers=active,counts=counts,
                jobs=[dict(id=k,updated=stamp,state=s,attempts=n,**json.loads(p))
                      for k,stamp,s,n,p in jobs])


def _job_id(job):
    if not isinstance(job,str) or not re.fullmatch("[0-9a-f]{24}",job):
        raise ValueError("Select a valid job.")
    return job


def detail(db,owner,project,job):
    row=db.execute("SELECT result,state FROM ops_jobs WHERE owner=? AND project=? AND id=?",
                   (owner,project,_job_id(job))).fetchone()
    if not row:
        raise ValueError("Job unavailable.")
    return dict(state=row[1],result=json.loads(row[0]) if row[0] else None)


def cancel(db,owner,project,job):
    ops.require(owner,"jobs")
    changed=db.execute("""UPDATE ops_jobs SET state='cancelled',updated=?,fence=NULL,lease=NULL
        WHERE owner=? AND project=? AND id=? AND state IN ('queued','running')""",
                       (ops._now(),owner,project,_job_id(job))).rowcount
    if changed:
        ops._event(db,owner,"job.cancelled",project+" · "+job[:8])
    return detail(db,owner,project,job)


def _heartbeat(db,worker,projects,now):
    db.execute("""INSERT INTO ops_workers VALUES(?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET seen=excluded.seen""",
               (worker,now,json.dumps(sorted(projects)),_realm()))


def claim(db, worker, projects, *, now=None, owners=None):
    """Recover expired jobs atomically. A new nonce revokes the previous worker's lease."""
    with db:
        now=time.time() if now is None else now
        db.execute("BEGIN IMMEDIATE")
        _heartbeat(db,worker,projects,now)
        slots=",".join("?" for _ in projects)
        scope="owner LIKE 'u:%'" if os.environ.get("CALDER_ACCOUNTS") else "owner NOT LIKE 'u:%'"
        if owners is not None:
            if not owners:
                return None
            scope="owner IN ("+",".join("?" for _ in owners)+")"
        params=(*(owners or []),*projects,now,ATTEMPTS)
        db.execute(f"""UPDATE ops_jobs SET state='failed',result=?,updated=?,lease=NULL,fence=NULL
            WHERE {scope} AND project IN ({slots}) AND state='running'
            AND lease<=? AND attempts>=?""",
            (json.dumps(dict(error="Worker lease expired repeatedly.")),ops._now(),*params))
        row=db.execute(f"""SELECT id,owner,project,payload FROM ops_jobs
            WHERE {scope} AND project IN ({slots}) AND (state='queued' OR (state='running' AND lease<=?))
            AND attempts<? ORDER BY created,rowid LIMIT 1""",params).fetchone()
        if row:
            job,owner,project,payload=row
            fence=secrets.token_hex(16)
            db.execute("""UPDATE ops_jobs SET state='running',updated=?,attempts=attempts+1,
                          worker=?,lease=?,fence=? WHERE id=?""",(ops._now(),worker,now+LEASE,fence,job))
            return dict(id=job,owner=owner,project=project,payload=json.loads(payload),fence=fence)


def renew(db,job):
    with db:
        now=time.time()
        return bool(db.execute("""UPDATE ops_jobs SET lease=? WHERE id=? AND state='running'
            AND fence=? AND lease>?""",(now+LEASE,job["id"],job["fence"],now)).rowcount)


def _keep_alive(database,job,worker,projects,stop):
    with closing(sqlite3.connect(database,timeout=5)) as db:
        while not stop.wait(LEASE/3):
            try:
                if not renew(db,job):
                    return
                with db:
                    _heartbeat(db,worker,projects,time.time())
            except sqlite3.OperationalError:
                continue


def finish(db,job,result,*,failed=False,owner=None):
    """A cancelled, expired or reassigned job cannot publish a late result."""
    with db:
        key=job["id"]
        state="failed" if failed else "completed"
        changed=db.execute("""UPDATE ops_jobs SET state=?,updated=?,result=?,lease=NULL,fence=NULL
            WHERE id=? AND fence=? AND state='running' AND lease>?""",
            (state,ops._now(),json.dumps(ops.redact(result),allow_nan=False),
             key,job["fence"],time.time())).rowcount
        if changed and owner is not None:
            ops._event(db,owner,"job."+state,job["project"]+" · "+key[:8])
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
    with closing(sqlite3.connect(lab.database,timeout=8)) as db:
        schema(db)
        job=claim(db,worker,lab.projects)
        if not job:
            return False
        stopped=Event()
        thread=Thread(target=_keep_alive,args=(lab.database,job,worker,lab.projects,stopped),daemon=True)
        thread.start()
        owner=None
        try:
            owner=ops.resolve(job["owner"],lab.database)
            if not owner:
                raise ValueError("Access has changed.")
            ops.require(owner,"jobs")
            with ops.bind(owner):
                result=dispatch(lab,owner,job["project"],job["payload"])
            if not ops.resolve(job["owner"],lab.database):
                raise ValueError("Access has changed.")
            finish(db,job,result,owner=owner)
        except Exception:
            # Never serialize connector paths, credentials or third-party exception contents.
            finish(db,job,dict(error="Check access, the configured source and project records."),
                   failed=True,owner=owner)
        finally:
            stopped.set()
            thread.join(timeout=1)
        return True


def main():
    parser=argparse.ArgumentParser(description="Consume read-only Calder jobs on this host.")
    parser.add_argument("--db",type=Path)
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
        lab=Workbench(args.db or "calder.sqlite3")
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
        with closing(sqlite3.connect(lab.database,timeout=5)) as db,db:
            db.execute("DELETE FROM ops_workers WHERE id=?",(worker,))


if __name__=="__main__":
    main()
