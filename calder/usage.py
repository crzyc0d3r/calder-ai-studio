"""Meter recorded model calls once, even when a user continues or replays a run."""
from collections import defaultdict
from datetime import timezone
from decimal import Decimal


_ROLES={"model.hyde":"hyde","model.schedule":"coordinator","model.write":"writer",
        "model.review":"reviewer","model.critique":"critic"}


def measured(spans, *, default_role="chain"):
    rows=[]
    for span in spans:
        if span.get("reused"):
            continue
        for call in span.get("calls",[]):
            if call.get("kind")!="model":
                continue
            out=call.get("outputs") or {}
            inputs=call.get("inputs") or {}
            usage=out.get("usage") or {}
            prompt,completion=usage.get("prompt_tokens"),usage.get("completion_tokens")
            total=usage.get("total_tokens")
            if total is None and prompt is not None and completion is not None:
                total=prompt+completion
            rows.append(dict(
                role=_ROLES.get(call.get("name"),default_role),
                profile=out.get("profile") or inputs.get("profile") or "",
                model=out.get("model") or inputs.get("request",{}).get("model") or inputs.get("model") or "Unreported",
                prompt=prompt,completion=completion,total=total,cost_usd=out.get("cost_usd"),
                status=call.get("status","ok"),ms=call.get("ms",0)))
    return rows


def summarize(rows):
    """Never turn missing usage or prices into zero bills."""
    def total(field):
        return sum(row[field] for row in rows) if all(row[field] is not None for row in rows) else None
    unknown=sum(row["cost_usd"] is None for row in rows)
    cost=sum(Decimal(str(row["cost_usd"])) for row in rows if row["cost_usd"] is not None)
    return dict(calls=len(rows),prompt=total("prompt"),completion=total("completion"),total=total("total"),
                cost_usd=None if unknown else float(cost),known_usd=float(cost),unpriced=unknown,
                errors=sum(r["status"]=="error" for r in rows),
                ms=round(sum(r["ms"] for r in rows),3))


def report(rows):
    grouped=defaultdict(list)
    for row in rows:
        grouped[row["role"],row["profile"],row["model"]].append(row)
    return dict(summarize(rows),by_role=[
        dict(role=role,profile=profile,model=model,**summarize(group))
        for (role,profile,model),group in grouped.items()])


def save(db,owner,project,engine,key,created,rows,*,first=0):
    if not rows:
        return
    with db.cursor() as cursor:
        cursor.executemany("""INSERT INTO calder_usage
            (owner,project,engine,run,created,ordinal,role,profile,model,prompt,completion,total,cost_usd,status,ms)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",[
            (owner,project,engine,key,created,i,r["role"],r["profile"],r["model"],r["prompt"],
             r["completion"],r["total"],r["cost_usd"],r["status"],r["ms"]) for i,r in enumerate(rows,first)])


def route_latency(db,owner,project,spec):
    """Use successful, matching model calls from this project only."""
    from . import providers
    mode=spec["reasoning"]
    if mode["strategy"]!="route" or mode["route"]!="latency":
        return {}
    measured=db.execute("""SELECT profile,model,AVG(ms) FROM calder_usage
        WHERE owner=%s AND project=%s AND status='ok' AND ms>0 GROUP BY profile,model""",(owner,project))
    return {key:float(ms) for key,model,ms in measured if (providers.resolve(key) or {}).get("model")==model}


def history(db, owner, project):
    """Aggregate all billed calls once. A resumed team has one run and several timestamps."""
    groups = db.execute("""
        WITH ledger AS (
            SELECT CASE WHEN grouping(run)=0 THEN 'run'
                        WHEN grouping(role)=0 THEN 'role' ELSE 'all' END AS kind,
                   engine, run, role, profile, model, max(created) AS latest,
                   count(*) AS calls,
                   CASE WHEN count(prompt)=count(*) THEN coalesce(sum(prompt),0)::bigint END AS prompt,
                   CASE WHEN count(completion)=count(*) THEN coalesce(sum(completion),0)::bigint END AS completion,
                   CASE WHEN count(total)=count(*) THEN coalesce(sum(total),0)::bigint END AS total,
                   coalesce(sum(cost_usd::numeric),0)::float8 AS known,
                   count(*) - count(cost_usd) AS unpriced,
                   count(*) FILTER (WHERE status='error') AS errors,
                   coalesce(sum(ms),0) AS ms
            FROM calder_usage WHERE owner=%s AND project=%s
            GROUP BY GROUPING SETS ((), (role, profile, model), (engine, run))
        ), ranked AS (
            SELECT ledger.*, count(*) OVER (PARTITION BY kind) AS entries,
                   row_number() OVER (PARTITION BY kind ORDER BY latest DESC,engine,run,role,profile,model) AS pos
            FROM ledger
        )
        SELECT kind,engine,run,role,profile,model,latest,calls,prompt,completion,total,
               known,unpriced,errors,ms,entries
        FROM ranked WHERE kind <> 'run' OR pos <= 25 ORDER BY kind,pos""", (owner, project))
    result = dict(runs=0, recent=[], by_role=[])
    for kind, engine, run, role, profile, model, latest, calls, prompt, completion, total, known, unpriced, errors, ms, size in groups:
        stats = dict(calls=calls, prompt=prompt, completion=completion, total=total,
                     cost_usd=None if unpriced else known, known_usd=known, unpriced=unpriced,
                     errors=errors, ms=round(ms, 3))
        if kind == "run":
            result["runs"] = size
            result["recent"].append(dict(engine=engine, id=run, created=latest.astimezone(timezone.utc).isoformat(), **stats))
        elif kind == "role":
            result["by_role"].append(dict(role=role, profile=profile, model=model, **stats))
        else:
            result.update(stats)
    return result
