"""Standalone workbench. The app adapter supplies read-only snapshots."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from secrets import token_hex
import json
import os
import sqlite3
import zlib

from . import providers, usage, operations
from .datasets import generate
from .suites import SuiteStore
from .evaluation import audit, benchmark
from .local import complete
from .memory import Memory
from .runtime import DEFAULTS, ROLES, Team

SAMPLE = [
    ("SO-318","Atlas refurbishment order","Atlas Museum ordered twelve Lumiere projectors for the east gallery. Supply order SO-318 ships from Harbor Depot."),
    ("DEPOT","Harbor Depot stock ledger","Harbor Depot has eight Lumiere projectors ready. Four more units from Alpine Optics are due on Thursday."),
    ("PO-18","Backup supply contract","Alpine Optics supplies spare Lumiere projectors under PO-18. A courier upgrade costs $240 and requires approval from the operations lead."),
    ("INSTALL","Gallery installation plan","The east gallery at Atlas Museum requires all twelve projectors by Friday at noon. Studio North will install the equipment on Friday afternoon."),
    ("TRANSIT","Transit schedule","Standard freight leaves Harbor Depot on Thursday and arrives on Monday. The express courier arrives on Friday before 10 AM."),
    ("CHECK","Acceptance checklist","Studio North must test each projector and sign the handover at Atlas Museum before invoicing."),
]
DEMO = {"name":"Atlas Museum","question":"How does Harbor Depot stock affect the Atlas Museum order?"}


def sample(project,question):
    return dict(version=1,facts="Eight projectors are ready. Four more are due on Thursday.",
        docs=[dict(id=i,title=t,text=s) for i,t,s in SAMPLE],
        checks=[dict(name="Stock shortfall",level="warn",value="4 units")])


def _recall(memory,question):
    notes=memory.recall(question,limit=5)
    # Repeated runs on the same question should not crowd out a standing rule.
    if len(notes)==5 and not any(m["kind"]=="procedural" for m in notes):
        rule=memory.recall(question,kind="procedural",limit=1)
        if rule:
            notes[-1]=rule[0]
    return notes


def _read(db, owner, project, key):
    if not isinstance(key,str) or len(key)!=24:
        raise ValueError("Invalid experiment reference.")
    row=db.execute("SELECT data FROM calder_runs WHERE owner=? AND project=? AND id=?",
                   (owner,project,key)).fetchone()
    if not row:
        raise ValueError("This experiment is unavailable.")
    return json.loads(zlib.decompress(row[0]))


def _save(db,owner,project,case,state,key,parent,created):
    data=zlib.compress(json.dumps([case,state],allow_nan=False).encode())
    db.execute("INSERT INTO calder_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
        (key,owner,project,created,case["version"],parent,state["status"],
         state["question"],state["method"],data))


def _runs(db,owner,project):
    keys=("id","created","version","parent","status","question","method")
    rows=db.execute("""SELECT id,created,version,parent,status,question,method FROM calder_runs
        WHERE owner=? AND project=? ORDER BY created DESC LIMIT 50""",(owner,project))
    return [dict(zip(keys,r)) for r in rows]


def library(case, supplement):
    if not isinstance(supplement,str) or len(supplement)>10000:
        raise ValueError("Use up to 10,000 characters of source text.")
    docs=case["docs"].copy()
    if supplement.strip():
        blocks=[x for x in supplement.split("\n---\n") if x.strip()]
        if len(blocks)>8:
            raise ValueError("Add up to eight source passages.")
        for i,block in enumerate(blocks,1):
            title,_,text=block.strip().partition("\n")
            docs.append(dict(id=f"trial-{i}",title=title[:90],text=(text.strip() or title)))
    return dict(case,docs=docs,supplement=supplement)


class Workbench:
    def __init__(self, database, projects=None, capture=None):
        self.database=Path(database)
        self.projects=projects or {"atlas":DEMO}
        self.capture=capture

    def catalog(self):
        return dict(projects=self.projects, roles=ROLES, defaults=DEFAULTS,
                    model=os.environ.get("CALDER_MODEL",""), profiles=providers.catalog(), integrated=bool(self.capture))

    def snapshot(self,owner,project,key):
        """Return the current session's archived case as a chain data source."""
        if not isinstance(project,str) or project not in self.projects:
            raise ValueError("Unknown workspace.")
        with closing(sqlite3.connect(self.database,timeout=6)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='calder_runs'").fetchone():
                raise ValueError("This experiment is unavailable.")
            case,state=_read(db,owner,project,key)
        return dict(case,question=state["question"],agent_parent=key)

    def open(self,owner,project,body,*,on_event=None):
        if not isinstance(body,dict) or not isinstance(project,str) or project not in self.projects:
            raise ValueError("Unknown workspace.")
        with closing(sqlite3.connect(self.database,timeout=6)) as db,db:
            db.execute("""CREATE TABLE IF NOT EXISTS calder_runs(
                id TEXT PRIMARY KEY,owner TEXT,project TEXT,created TEXT,version INTEGER,
                parent TEXT,status TEXT,question TEXT,method TEXT,data BLOB)""")
            db.execute("CREATE INDEX IF NOT EXISTS calder_history ON calder_runs(owner,project,created DESC)")
            return self._dispatch(db,owner,project,body,on_event)

    def _dispatch(self,db,owner,project,body,on_event):
        memory=Memory(db,owner,project)
        action=body.get("action","preview")
        if action=="usage":
            return usage.history(db,owner,project)
        if isinstance(action,str) and action.startswith("eval_"):
            def capture(source):
                if source.get("parent") is not None:
                    return _read(db,owner,project,source["parent"])[0]
                prompt=source.get("question",self.projects[project]["question"])
                if not isinstance(prompt,str) or not 2<=len(prompt.strip())<=320:
                    raise ValueError("Use a valid case question.")
                if source.get("full"):
                    prompt=None
                case=self.capture(owner,project,prompt) if self.capture else sample(project,prompt)
                return library(operations.case(owner,project,case),source.get("supplement",""))
            return SuiteStore(db,owner,project,capture,on_event=on_event).dispatch(body)
        def notes():
            if "memory" in getattr(owner,"denied",()):
                return dict(memory=[],counts=dict(episodic=0,semantic=0,procedural=0))
            return dict(memory=memory.recent(limit=60),counts=memory.stats())
        if action=="remember":
            memory.remember(body.get("kind"),body.get("text"),body.get("source",""),body.get("key") or None)
            return notes()
        if action=="retire":
            if not memory.forget(body.get("id")):
                raise ValueError("This version is no longer active.")
            return notes()
        if action=="recall":
            if "memory" in getattr(owner,"denied",()):
                raise ValueError("Memory disabled for this account.")
            return dict(memory=memory.recall(body.get("query"),limit=30),counts=memory.stats())
        question=body.get("question",self.projects[project]["question"])
        if not isinstance(question,str) or not 2<=len(question.strip())<=320:
            raise ValueError("Ask a question of 2 to 320 characters.")
        parent=body.get("parent")
        if parent is not None:
            if action=="preview":
                raise ValueError("Preview uses the current case.")
            case,state=_read(db,owner,project,parent)
            if action=="fork":
                question=body.get("question",state["question"])
        else:
            base=self.capture(owner,project,question) if self.capture else sample(project,question)
            case=library(operations.case(owner,project,base),body.get("supplement",""))
        engine=Team(case["docs"],facts=case.get("facts",""),checks=case.get("checks"),inference=complete,on_event=on_event)
        if action=="benchmark":
            return benchmark(engine,body["examples"] if "examples" in body else generate(case["docs"]),body.get("limit",3))
        if action=="audit":
            if parent is None:
                raise ValueError("Select a saved run first.")
            return audit(body.get("claim"),state["sources"])
        if action not in ("run","step","preview","load","fork","resume"):
            raise ValueError("Unknown experiment action.")
        if action in ("load","fork","resume") and parent is None:
            raise ValueError("Choose an experiment to open.")
        key=parent
        if action!="load":
            if action=="resume":
                state=engine.resume(state,body.get("step"))
            elif parent is None or action=="fork":
                config={} if action=="preview" else body.get("config")
                if action=="fork" and "config" not in body:
                    config=state["config"]
                recalled=state["memories"] if action=="fork" else ([] if "memory" in getattr(owner,"denied",()) else _recall(memory,question))
                state=engine.start(question,config,recalled)
            elif state["status"]!="running":
                raise ValueError("This run has finished. Fork its snapshot to run again.")
            if state["config"]["model"] and not providers.catalog():
                raise ValueError("Local model is disabled.")
            start=len(state["events"])
            state=engine.advance(state,capture_errors=True)
            if action!="step":
                while state["status"]=="running":
                    state=engine.advance(state,capture_errors=True)
            if action!="preview":
                key=token_hex(12)
                created=datetime.now(timezone.utc).isoformat()
                _save(db,owner,project,case,state,key,parent,created)
                usage.save(db,owner,project,"agents",key,created,usage.measured(state["events"][start:],default_role="agent"))
                if state["status"] in ("answered","abstained") and action not in ("fork","resume") and "memory" not in getattr(owner,"denied",()):
                    memory.remember("episodic",state["question"]+" · "+state["status"]+" · "+
                        ", ".join(row["title"] for row in state["hits"][:3])[:800],
                        source="run="+key+" method="+state["method"])
        public={k:v for k,v in state.items() if k not in ("memories","remaining","_checkpoints")}
        # The complete structured calls appear once in trace.spans.
        public["events"]=[{k:v for k,v in e.items() if k not in ("inputs","calls")} for e in state["events"]]
        trace=engine.trace(state)
        trace["usage"]=usage.report(usage.measured(trace["spans"],default_role="agent"))
        return dict(result=public,id=key,version=case["version"],docs=case["docs"],
            supplement=case.get("supplement",""),examples=generate(case["docs"]) if action=="preview" else [],graph=engine.graph.network(),
            index=engine.index.stats(),knowledge=engine.graph.stats(),trace=trace,
            runs=_runs(db,owner,project),**notes())
