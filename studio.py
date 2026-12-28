"""Durable run journal. Snapshots are scoped to one browser and one product."""
import json
from datetime import datetime, timezone
from secrets import token_hex
import zlib

from research import investigate
from calder import usage

EXAMPLES = {
    "atlas":["How does Harbor Depot stock affect the Atlas Museum order?"],
    "revenueguard":["How does the signed waiver affect unbilled work?","What is the proposed amount for Oakland?","Which credits reduce the balance?"],
    "fieldsense":["Which valve kit fits the machine?","How do we confirm flow at both heads?","Who can sign off a service visit?"],
    "supplypilot":["Which freight route meets the deadline?","Why is the consolidated run ineligible?","What happens during a road incident?"],
    "invoiceiq":["Why is this supplier invoice on hold?","What counts as a supplier receipt?","Which approvals are required before posting?"],
    "bidforge":["Can we guarantee four-hour service at all hotels?","Which training plan applies?","What is the proposal deadline?"]
}


def ensure_journal(db):
    db.execute("""CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY, owner TEXT, product TEXT, created TEXT,
        version INTEGER, origin TEXT, question TEXT, status TEXT, duration REAL, payload BLOB)""")
    db.execute("CREATE INDEX IF NOT EXISTS recent_runs ON runs(owner,product,created DESC)")


def recent(db,user,slug):
    rows=db.execute("""SELECT id,created,version,origin,question,status,duration FROM runs
        WHERE owner=? AND product=? ORDER BY created DESC LIMIT 60""",(user,slug))
    keys=("id","created","version","origin","question","status","duration")
    return [dict(zip(keys,row)) for row in rows]


def decisions(db,user,slug,version):
    """Match a case event only with its own automatic decision snapshot."""
    rows=db.execute("""SELECT e.revision,e.at,e.summary,r.id
        FROM events AS e LEFT JOIN runs AS r
        ON r.owner=e.user AND r.product=e.product AND r.version=e.revision AND r.origin='Decision'
        WHERE e.user=? AND e.product=? AND e.revision<=?
        ORDER BY e.revision DESC LIMIT 60""",(user,slug,version))
    return [dict(version=revision,at=at,summary=summary,id=key) for revision,at,summary,key in rows]


def load(db,user,slug,key):
    if not isinstance(key,str) or len(key)!=24:
        raise ValueError("Invalid run reference.")
    row=db.execute("SELECT payload FROM runs WHERE owner=? AND product=? AND id=?",
                   (user,slug,key)).fetchone()
    if not row:
        raise ValueError("This run is unavailable in this workspace.")
    return json.loads(zlib.decompress(row[0]))


def execute(db,user,slug,case,body,origin,*,on_event=None):
    parent=body.get("fork")
    if parent is not None:
        case=load(db,user,slug,parent)["case"]
        origin="Fork"
    question=body["question"] if "question" in body else EXAMPLES[slug][0]
    result=investigate(slug,question,case,body.get("config",{}),on_event=on_event)
    rows=usage.measured(result["spans"])
    result["usage"]=usage.report(rows)
    result.update(checks=case.get("checks",[]),origin=origin,product=slug,fork=parent,
                  agent_parent=case.get("agent_parent"),
                  created=datetime.now(timezone.utc).isoformat(),decision=case.get("flow",{}),
                  event=case.get("history",[])[-1:] or [])
    if db is None:
        return dict(result,id=None)
    key=token_hex(12)
    result["id"]=key
    usage.save(db,user,slug,"chain",key,result["created"],rows)
    saved=dict(case,history=case.get("history",[])[-1:])
    blob=zlib.compress(json.dumps({"case":saved,"run":result},allow_nan=False).encode())
    db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
               (key,user,slug,result["created"],case["version"],origin,question,result["status"],
                result["duration"],blob))
    return result
