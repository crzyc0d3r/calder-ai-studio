"""Meter recorded model calls once, even when a user continues or replays a run."""
from collections import defaultdict
from decimal import Decimal


_ROLES={"model.hyde":"hyde","model.schedule":"coordinator","model.write":"writer","model.review":"reviewer"}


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


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS calder_usage (
        owner TEXT,project TEXT,engine TEXT,run TEXT,created TEXT,ordinal INTEGER,
        role TEXT,profile TEXT,model TEXT,prompt INTEGER,completion INTEGER,total INTEGER,
        cost_usd REAL,status TEXT,ms REAL,PRIMARY KEY(owner,project,engine,run,ordinal))""")


def save(db,owner,project,engine,key,created,rows,*,first=0):
    if not rows:
        return
    _schema(db)
    db.executemany("""INSERT INTO calder_usage
        (owner,project,engine,run,created,ordinal,role,profile,model,prompt,completion,total,cost_usd,status,ms)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",[
        (owner,project,engine,key,created,i,r["role"],r["profile"],r["model"],r["prompt"],
         r["completion"],r["total"],r["cost_usd"],r["status"],r["ms"]) for i,r in enumerate(rows,first)])


def history(db,owner,project):
    _schema(db)
    cursor=db.execute("""SELECT engine,run,created,role,profile,model,prompt,completion,total,cost_usd,status,ms
        FROM calder_usage WHERE owner=? AND project=? ORDER BY created DESC,ordinal""",(owner,project))
    columns=[c[0] for c in cursor.description]
    rows=[dict(zip(columns,r)) for r in cursor]
    runs=defaultdict(list)
    for r in rows:
        runs[r["engine"],r["run"],r["created"]].append(r)
    return dict(report(rows),runs=len(runs),recent=[
        dict(engine=engine,id=key,created=created,**summarize(group))
        for (engine,key,created),group in list(runs.items())[:25]])
