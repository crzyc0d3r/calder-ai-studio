"""Per-user Studio execution metrics. Only a bounded visible output lives in memory."""
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
from secrets import token_hex
from threading import Lock
from time import monotonic

import psycopg
from psycopg.rows import dict_row

from . import storage

_live = {}
_lock = Lock()
_context = ContextVar("calder_activity", default=None)


def now():
    return datetime.now(timezone.utc).isoformat()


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
        with storage.connect(database, owner=owner) as db:
            db.execute("INSERT INTO calder_activity VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       (owner,project,run,row["created"],engine,str(row["status"])[:40],
                        elapsed,row["events"],row["first_ms"],row["reason"]))
    except psycopg.Error:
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
    """Return UTC activity and billing rollups with bounded drill-down results."""
    if type(days) is not int or days not in (1, 7, 30):
        raise ValueError("Choose a day, week or month.")
    stop = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    start = stop - timedelta(days=days)
    scope = (owner, project, start, stop)
    empty = dict(count=0, failures=0, p95=None, first=None, calls=0, tokens=0,
                 unmetered=0, known=0, unpriced=0, errors=0)
    daily = {(start + timedelta(days=i)).date(): empty.copy() for i in range(days)}
    engines = defaultdict(empty.copy)
    outcomes = {}

    # Keep range predicates on the partition column for chunk exclusion.
    # Calculate nearest-rank p95 over each complete group, never over averages.
    samples = db.execute("""
        WITH activity AS (
            SELECT time_bucket(INTERVAL '1 day', created) AT TIME ZONE 'UTC' AS bucket,
                   engine, status, ms, first_ms
            FROM calder_activity
            WHERE owner=%s AND project=%s AND created >= %s AND created < %s
        )
        SELECT CASE WHEN grouping(bucket)=0 THEN 'day'
                    WHEN grouping(engine)=0 THEN 'engine'
                    WHEN grouping(status)=0 THEN 'outcome' ELSE 'summary' END,
               bucket::date, engine, status, count(*),
               count(*) FILTER (WHERE status IN ('failed', 'limited', 'stopped')),
               percentile_disc(0.95) WITHIN GROUP (ORDER BY ms), avg(first_ms)
        FROM activity GROUP BY GROUPING SETS ((), (bucket), (engine), (status))""", scope)
    for kind, day, engine, status, count, failures, p95, first in samples:
        stats = dict(count=count, failures=failures, p95=p95,
                     first=round(first, 2) if first is not None else None)
        if kind == "day":
            daily[day].update(stats)
        elif kind == "engine":
            engines[engine].update(stats)
        elif kind == "outcome":
            outcomes[status] = count
        else:
            summary = stats

    charges = db.execute("""
        WITH calls AS (
            SELECT time_bucket(INTERVAL '1 day', created) AT TIME ZONE 'UTC' AS bucket,
                   engine, total, cost_usd, status
            FROM calder_usage
            WHERE owner=%s AND project=%s AND created >= %s AND created < %s
        )
        SELECT CASE WHEN grouping(bucket)=0 THEN 'day'
                    WHEN grouping(engine)=0 THEN 'engine' ELSE 'summary' END,
               bucket::date, engine, count(*), coalesce(sum(total),0)::bigint,
               count(*) - count(total), coalesce(sum(cost_usd::numeric),0),
               count(*) - count(cost_usd), count(*) FILTER (WHERE status='error')
        FROM calls GROUP BY GROUPING SETS ((), (bucket), (engine))""", scope)
    for kind, day, engine, calls, tokens, unmetered, known, unpriced, errors in charges:
        costs = dict(calls=calls, tokens=tokens, unmetered=unmetered,
                     known=float(round(known, 8)), unpriced=unpriced, errors=errors)
        if kind == "day":
            daily[day].update(costs)
        elif kind == "engine":
            engines[engine].update(costs)
        else:
            usage = costs

    def details(query):
        with db.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(query, scope).fetchall()
        for row in rows:
            row["created"] = row["created"].astimezone(timezone.utc).isoformat()
        return rows

    events = """SELECT id,created,engine,status,ms,events,first_ms,reason FROM calder_activity
                WHERE owner=%s AND project=%s AND created >= %s AND created < %s"""
    recent = details(events + " ORDER BY created DESC,id LIMIT 50")
    failures = details(events + " AND status IN ('failed','limited','stopped') ORDER BY created DESC,id LIMIT 30")
    errors = details("""SELECT created,engine,role,profile,model,total,cost_usd,status,ms FROM calder_usage
                        WHERE owner=%s AND project=%s AND created >= %s AND created < %s AND status='error'
                        ORDER BY created DESC,engine,run,ordinal LIMIT 30""")
    return dict(summary=summary, usage=usage, outcomes=outcomes,
                series=[dict(date=day.isoformat(), **stats) for day, stats in daily.items()],
                engines=[dict(engine=key, **engines[key]) for key in sorted(engines, key=str)],
                recent=recent, failures=failures, model_errors=errors)
