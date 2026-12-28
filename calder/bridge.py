"""Shared chain journal and trace stream for both editions of Calder AI Studio."""
from contextlib import closing
import json
import sqlite3
from threading import Lock

import studio
from research import DEFAULTS, FILTERS, case_summary, scope, fragments
from .lab import Workbench, sample
from . import providers, operations, telemetry


def catalog(lab):
    products={key:dict(name=item["name"],examples=studio.EXAMPLES.get(key,[item["question"]]))
              for key,item in lab.projects.items()}
    return dict(lab.catalog(),projects=dict(lab.projects),profile_revision=providers.revision(),chain=dict(products=products,defaults=DEFAULTS,filters=FILTERS))


def _transfer(lab,owner,project,archive,config=None,on_event=None):
    """Give the agent the chain's original eligible library, including trial passages."""
    case,run=archive["case"],archive["run"]
    question=run["question"]
    if "state" in case:
        docs=scope(dict(slug=project,case=case,question=question))
        facts=case_summary(project,case)
    else:
        docs=list(case["docs"])
        facts=case["facts"]
    docs.extend(fragments(run["config"]["note"],docs))
    frozen=dict(version=case["version"],docs=docs,facts=facts,checks=case.get("checks",[]))
    agent=Workbench(lab.database,lab.projects,lambda *_:frozen)
    return agent.open(owner,project,dict(action="run",question=question,config=config),on_event=on_event)


def stream(handler,work):
    """One newline-delimited JSON event per callback. Commit before announcing success."""
    handler.send_response(200)
    handler.send_header("Content-Type","application/x-ndjson; charset=utf-8")
    handler.send_header("Cache-Control","no-store")
    handler.send_header("X-Content-Type-Options","nosniff")
    handler.send_header("Connection","close")
    handler.close_connection=True
    if handler.fresh:
        cookie="calder_session" if hasattr(handler,"route") else "lab_session"
        handler.send_header("Set-Cookie",f"{cookie}={handler.user}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
    handler.end_headers()
    lock=Lock()
    connected=True
    def emit(event):
        nonlocal connected
        if event.get("type") not in ("delta","tool_delta"):
            telemetry.event(event)
        with lock:
            if connected:
                try:
                    handler.wfile.write((json.dumps(operations.protect(handler.user,event),allow_nan=False)+"\n").encode())
                    handler.wfile.flush()
                except OSError:
                    connected=False
            if event.get("type")=="progress":
                return connected
    try:
        result=work(emit)
    except (ValueError,RecursionError) as exc:
        emit(dict(type="failure",detail=str(exc)[:250]))
    except Exception:
        import traceback
        traceback.print_exc()
        emit(dict(type="failure",detail="The run could not finish. Check the local server log."))
    else:
        emit(dict(type="result",run=result))


def dispatch(handler,lab,read,body):
    project,action=body.get("project"),body.get("action")
    if not isinstance(project,str) or project not in lab.projects:
        raise ValueError("Unknown project.")
    owner=handler.user
    with closing(sqlite3.connect(lab.database,timeout=6)) as db:
        studio.ensure_journal(db)
        if action in ("load","agents"):
            saved=studio.load(db,owner,project,body.get("id"))
            if action=="load":
                return handler.send(saved["run"])
            def transfer(emit=None):
                return _transfer(lab,owner,project,saved,body.get("config"),emit)
            db.close()  # Transfer uses its own connection. Release the archive before replying.
            return stream(handler,transfer) if body.get("stream") is True else telemetry.reply(handler,transfer())
        if action=="history":
            return handler.send(dict(runs=studio.recent(db,owner,project)))
        if action not in ("preview","run"):
            raise ValueError("Unknown chain action.")
        parent=body.get("agent")
        if parent is not None:
            if body.get("fork") is not None:
                raise ValueError("Choose a single snapshot.")
            case=lab.snapshot(owner,project,parent)
        else:
            prompt=body.get("question",lab.projects[project]["question"])
            if operations.restricted(owner,project):
                snapshot=lab.capture(owner,project,prompt) if lab.capture else sample(project,prompt)
                case=operations.case(owner,project,snapshot)
            elif read:
                case=read(owner,project)
            elif lab.capture:
                case=lab.capture(owner,project,prompt)
            else:
                case=sample(project,prompt)
        if action=="preview":
            runs=studio.recent(db,owner,project)
            decisions=studio.decisions(db,owner,project,case["version"]) if read else []
            opts={"question":case["question"] if parent else lab.projects[project]["question"]}
            preview=studio.execute(None,owner,project,case,opts,"Preview")
            return handler.send(dict(current=preview,runs=runs,decisions=decisions))
        if "question" not in body:
            raise ValueError("Provide a question.")
        def execute(emit):
            with db:
                return studio.execute(db,owner,project,case,body,"Studio",on_event=emit)
        return stream(handler,execute)
