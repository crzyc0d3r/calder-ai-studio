"""Save versioned investigation graphs and immutable execution checkpoints."""
from contextlib import closing
from secrets import token_hex
import json
import sqlite3
import zlib

from . import operations, providers, recall, supervisor, usage
from .lab import sample

PRODUCTS={"bidforge","invoiceiq","revenueguard","fieldsense","supplypilot"}


def connected(lab,owner):
    return PRODUCTS<=set(lab.projects) and "product" not in getattr(owner,"denied",()) and all(
        not operations.restricted(owner,k) for k in PRODUCTS)


def rollout_request(lab,owner,body):
    if not connected(lab,owner):
        raise ValueError("This workspace requires access to all five products.")
    import rollout
    action=body.get("action","state")
    if action not in ("state","history"):
        operations.require(owner,"product")
    with closing(sqlite3.connect(lab.database,timeout=6)) as db,db:
        db.execute("BEGIN IMMEDIATE")
        return rollout.handle(db,operations.team(owner),body,getattr(owner,"role","admin"),
                              actor=owner.name if getattr(owner,"accounts",None) else None)


def setup(db):
    recall.setup(db)
    db.execute("""CREATE TABLE IF NOT EXISTS designer_runs (
        owner TEXT,project TEXT,id TEXT PRIMARY KEY,created TEXT,question TEXT,
        status TEXT,parent TEXT,method TEXT,ms REAL,tokens INTEGER,cost REAL,config TEXT,data BLOB)""")
    db.execute("""CREATE TABLE IF NOT EXISTS designer_versions (
        owner TEXT,project TEXT,id TEXT PRIMARY KEY,created TEXT,name TEXT,spec TEXT)""")


def index(db,owner,project):
    versions=[dict(id=i,created=t,name=n,spec=json.loads(s)) for i,t,n,s in db.execute(
        "SELECT id,created,name,spec FROM designer_versions WHERE owner=? AND project=? ORDER BY created DESC LIMIT 50",
        (owner,project))]
    runs=[dict(id=i,created=t,question=q,status=s,parent=p,method=m,ms=ms,tokens=tok,cost=c,
               name=n,rating=rating) for i,t,q,s,p,m,ms,tok,c,n,rating in db.execute(
        """SELECT r.id,r.created,r.question,r.status,r.parent,r.method,r.ms,r.tokens,r.cost,r.config,f.rating
           FROM designer_runs r LEFT JOIN designer_feedback f ON r.id=f.run AND r.owner=f.owner AND r.project=f.project
           WHERE r.owner=? AND r.project=? ORDER BY r.created DESC LIMIT 50""",(owner,project))]
    return dict(versions=versions,runs=runs,tools=supervisor.TOOLS,defaults=supervisor.DEFAULT)


def read(db,owner,project,key):
    if not isinstance(key,str):
        raise ValueError("Choose a saved run.")
    row=db.execute("SELECT data FROM designer_runs WHERE owner=? AND project=? AND id=?",
                   (owner,project,key)).fetchone()
    if not row:
        raise ValueError("Run unavailable.")
    return json.loads(zlib.decompress(row[0]))


def adaptive_routes(db,owner,project,models):
    """Prefer positively rated local models for an assigned local role, breaking ties by latency."""
    local={p["id"] for p in providers.catalog() if p["local"]}
    result={}
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calder_usage'").fetchone():
        return result
    for role,p in models.items():
        if p not in local:
            continue
        candidates=db.execute("""SELECT u.profile,SUM(f.rating)*1.0/(COUNT(*)+2) AS score,AVG(u.ms)
            FROM (SELECT owner,project,run,profile,role,AVG(ms) ms FROM calder_usage
                  WHERE engine='designer' AND owner=? AND project=? AND role=?
                  GROUP BY owner,project,run,profile,role) u
            JOIN designer_feedback f ON u.owner=f.owner AND u.project=f.project AND f.run=u.run
            GROUP BY u.profile HAVING score>0 ORDER BY score DESC,AVG(u.ms),u.profile""",(owner,project,role))
        picked=next((row[0] for row in candidates if row[0] in local),None)
        if picked:
            result[role]=picked
    return result


def handle(lab,owner,body,send=lambda _:None,*,origin=None):
    project=body.get("project")
    if not isinstance(project,str) or project not in lab.projects:
        raise ValueError("Choose a project.")
    with closing(sqlite3.connect(lab.database,timeout=6)) as db,db:
        setup(db)
        action=body.get("action")
        operations.guard(owner,dict(action="read",project=project))
        if action=="index":
            return index(db,owner,project)
        if action in ("memory","digest"):
            if "memory" in getattr(owner,"denied",()):
                raise ValueError("Memory disabled for this account.")
            if action=="digest":
                operations.require(owner,"edit")
                operations.require(owner,"memory")
                recall.consolidate(db,owner,project,body.get("ids"))
            return recall.inspect(db,owner,project,body.get("query",""),as_of=body.get("seq"),
                                  semantic=body.get("semantic") is True)
        if action in ("rate","load"):
            result=read(db,owner,project,body.get("id"))["run"]
            if action=="load":
                return result
            operations.require(owner,"memory")
            recall.rating(db,owner,project,result,body.get("rating"))
            return index(db,owner,project)
        if action not in ("execute","save"):
            raise ValueError("Unknown designer action.")
        spec,_=supervisor.validate(body.get("spec"))
        key=token_hex(12)
        if action=="save":
            operations.require(owner,"edit")
            db.execute("INSERT INTO designer_versions VALUES(?,?,?,?,?,?)",
                       (owner,project,key,recall.now(),spec["name"],json.dumps(spec)))
            return index(db,owner,project)
        operations.guard(owner,{"action":"run","project":project})
        if body.get("profile_revision")!=providers.revision():
            raise ValueError("Refresh Studio before running a workflow.")
        available={p["id"] for p in providers.catalog()}
        if any(p and p not in available for p in spec["models"].values()):
            raise ValueError("Select a configured profile.")
        if any(spec["models"].values()) or any(spec["evidence"][k] for k in ("neural","cross_encoder","hyde")):
            operations.require(owner,"model")
        parent=body.get("parent")
        q=body.get("question")
        if not isinstance(q,str) or not 2<=len(q.strip())<=320:
            raise ValueError("Enter a question of 2 to 320 characters.")
        archive=None
        if parent is not None:
            snap=read(db,owner,project,parent)
            archive,case,working,source=(snap[k] for k in ("run","case","working","source"))
            if q!=archive["question"]:
                raise ValueError("A comparison uses the original question.")
        else:
            source=body.get("source","project")
            if source=="rollout":
                state=rollout_request(lab,owner,dict(action="state"))
                case=dict(docs=state["docs"],checks=state["checks"],facts=state["facts"],version=state["revision"])
            elif source=="project":
                case=lab.capture(owner,project,None) if lab.capture else sample(project,q)
            elif source=="library":
                from . import library
                case=library.snapshot(lab,owner,project,q)
            elif source=="connector":
                payload=operations.connector(owner,project,revision=body.get("connector_revision"))
                case=dict(docs=payload,facts="",checks=[],version=0)
            else:
                raise ValueError("Choose an available source.")
            case=operations.case(owner,project,case)
            if not case["docs"]:
                raise ValueError("No records available.")
            working={"notes":[],"patterns":[],"preferred":""}
            if any(n["kind"]=="recall" for n in spec["nodes"]) and "memory" not in getattr(owner,"denied",()):
                state=recall.inspect(db,owner,project,q,semantic=spec["evidence"]["neural"])
                working=dict(notes=[n for n in state["active"] if n["score"]>0][:5],
                             patterns=state["patterns"],preferred=state["preferred"])
            db.commit()  # Do not retain a write lock while waiting for inference.
        if not body.get("restart"):
            working.pop("routing",None)
            if spec["adaptive"] and "memory" not in getattr(owner,"denied",()):
                working["routing"]=adaptive_routes(db,owner,project,spec["models"])
        local_ids={p["id"] for p in providers.catalog() if p["local"]}
        if any(v not in local_ids for v in working.get("routing",{}).values()):
            raise ValueError("A local route changed. Start a new run.")
        result=supervisor.run(q,case,spec,working,send,parent=archive,restart=body.get("restart"))
        created=recall.now()
        result.update(id=key,parent=parent,created=created,version=case["version"],source=source,
                      restart=body.get("restart"))
        if origin:
            result["origin"]=origin
        usage.save(db,owner,project,"designer",key,created,result.pop("rows"))
        data=zlib.compress(json.dumps(dict(run=result,case=case,working=working,source=source),
                                      allow_nan=False).encode())
        db.execute("INSERT INTO designer_runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (owner,project,key,created,q,result["status"],parent,result["method"],result["ms"],
                    result["usage"]["total"],result["usage"]["cost_usd"],spec["name"],data))
        return result
