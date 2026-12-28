"""Per-user Studio execution metrics. Only a bounded visible output lives in memory."""
from collections import defaultdict, Counter
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
from math import ceil
from secrets import token_hex
import sqlite3
from threading import Lock
from time import monotonic

from . import usage

_live = {}
_lock = Lock()
_context = ContextVar("calder_activity", default=None)


def now():
    return datetime.now(timezone.utc).isoformat()


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS calder_activity (
        owner TEXT,project TEXT,id TEXT PRIMARY KEY,created TEXT,engine TEXT,
        status TEXT,ms REAL,events INTEGER,first_ms REAL,reason TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS activity_owner ON calder_activity(owner,project,created)")


def event(packet):
    row = _context.get()
    if not row or not isinstance(packet, dict):
        return
    kind = packet.get("type")
    with _lock:
        row["events"] += 1
        if kind == "failure":
            row.update(status="failed", reason="Execution error")
        if kind == "result":
            outcome = packet.get("run", {})
            if isinstance(outcome, dict):
                nested=outcome.get("result")
                status=nested.get("status") if isinstance(nested,dict) else None
                row["status"] = status or outcome.get("status") or "finished"
                if outcome.get("error"):
                    row["reason"]=str(outcome["error"])[:100]
        if kind in ("delta","tool_delta"):
            if row["first_ms"] is None:
                row["first_ms"] = round(1000*(monotonic()-row["start"]), 2)
            text = packet.get("text") or packet.get("arguments") or ""
            if isinstance(text, str):
                row["output"] = (row["output"] + text)[-1800:]
        if isinstance(kind, str):
            row["stage"] = kind[:35]


@contextmanager
def measure(database, owner, project, engine, key=None):
    run = token_hex(12)
    row = dict(id=run, owner=str(owner), project=project, database=str(database),
               engine=engine, created=now(), start=monotonic(), events=0,
               first_ms=None, output="", stage="starting", status="finished", reason="", key=key)
    token = _context.set(row)
    with _lock:
        _live[run] = row
    try:
        yield row
    except Exception as error:
        row.update(status="failed", reason=type(error).__name__)
        raise
    finally:
        _context.reset(token)
        finish(row)


def reply(handler, result):
    """Persist observations before a non-streaming client receives the final bytes."""
    row=_context.get()
    if row is not None:
        event(dict(type="result",run=result))
        finish(row)
    return handler.send(result)


def finish(row):
    run,owner,project,engine,database=(row[k] for k in ("id","owner","project","engine","database"))
    with _lock:
        if _live.pop(run,None) is None:
            return
    elapsed = round(1000*(monotonic()-row["start"]), 3)
    try:
        with closing(sqlite3.connect(database,timeout=3)) as db,db:
            setup(db)
            db.execute("INSERT INTO calder_activity VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (owner,project,run,row["created"],engine,str(row["status"])[:40],
                        elapsed,row["events"],row["first_ms"],row["reason"]))
    except sqlite3.Error:
        # Finalization must never turn a committed action into a client retry.
        import logging
        logging.getLogger(__name__).warning("Could not record an activity sample.")


def active(database, owner, project):
    with _lock:
        return [dict(id=r["id"],key=r["key"],engine=r["engine"],stage=r["stage"],
                     events=r["events"],first_ms=r["first_ms"],elapsed=round(1000*(monotonic()-r["start"])),
                     output="" if getattr(owner,"accounts",None) else r["output"])
                for r in _live.values() if (r["database"],r["owner"],r["project"]) ==
                (str(database),str(owner),project)]


def report(db, owner, project, days):
    if days not in (1,7,30):
        raise ValueError("Choose a day, week or month.")
    setup(db)
    usage._schema(db)
    end = datetime.now(timezone.utc).date()
    dates = [str(end-timedelta(i)) for i in reversed(range(days))]
    scope = (owner,project,dates[0])
    rows = [dict(id=k,created=t,engine=e,status=s,ms=ms,events=n,first_ms=first,reason=reason)
            for k,t,e,s,ms,n,first,reason in db.execute("""SELECT id,created,engine,status,ms,events,first_ms,reason
                FROM calder_activity WHERE owner=? AND project=? AND created>=? ORDER BY created DESC""",scope)]
    calls = [dict(created=t,engine=e,role=role,profile=p,model=m,total=total,cost_usd=cost,status=s,ms=ms)
             for t,e,role,p,m,total,cost,s,ms in db.execute("""SELECT created,engine,role,profile,model,total,cost_usd,status,ms
              FROM calder_usage WHERE owner=? AND project=? AND created>=? ORDER BY created DESC""",scope)]

    def stats(records):
        times = sorted(r["ms"] for r in records)
        first = [r["first_ms"] for r in records if r["first_ms"] is not None]
        return dict(count=len(records),failures=sum(r["status"] in ("failed","limited","stopped") for r in records),
                    p95=times[ceil(.95*len(times))-1] if times else None,
                    first=round(sum(first)/len(first),2) if first else None)

    def costs(items):
        missing = sum(i["cost_usd"] is None for i in items)
        return dict(calls=len(items),tokens=sum(i["total"] or 0 for i in items),
                    unmetered=sum(i["total"] is None for i in items),
                    known=round(sum(i["cost_usd"] or 0 for i in items),8),unpriced=missing,
                    errors=sum(i["status"]=="error" for i in items))

    groups = defaultdict(list)
    for r in rows:
        groups[r["engine"]].append(r)
    engines = [dict(engine=k,**stats(v),**costs([c for c in calls if c["engine"]==k]))
               for k,v in sorted(groups.items())]
    series = [dict(date=d,**stats([r for r in rows if r["created"][:10]==d]),
                   **costs([r for r in calls if r["created"][:10]==d])) for d in dates]
    return dict(summary=stats(rows),usage=costs(calls),series=series,engines=engines,
                outcomes=dict(Counter(r["status"] for r in rows)),recent=rows[:50],
                failures=[r for r in rows if r["status"] in ("failed","limited","stopped")][:30],
                model_errors=[c for c in calls if c["status"]=="error"][:30])
