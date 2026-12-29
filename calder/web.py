"""Local transport shared by the full portfolio and standalone distribution."""
import json
from pathlib import Path
from secrets import token_hex
from threading import Event, Lock
from documents import extract_text
from . import bridge, providers, designer, operations, evidence, telemetry, lmstudio
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent.parent
ASSETS={"targets.js","teams.js","teams.css","library.js","library.css","rollout.js","rollout.css","operations.js","operations.css","designer.js","designer.css","models.js","models.css","trace.html","open-trace.js","studio.css","studio.js","communication.js","communication.css","sequence.js","lab.eval.css","lab.eval.js","lab.js","lab.css","graph-layout.js","graph-model.js","graph-view.js","graph-view.css","timeline.js"}


def serve(handler,lab,read=None):
    path=urlsplit(handler.path).path
    if handler.command=="POST":
        if path not in ("/lab/api/launch","/lab/api/teams","/lab/api/library","/lab/api/rollout","/lab/api/designer","/lab/api/chain","/lab/api/session","/lab/api/evaluate","/lab/api/extract"):
            return handler.send({"detail":"Unknown action."},status=404)
        if handler.headers.get("Origin","http://"+handler.headers["Host"])!="http://"+handler.headers["Host"]:
            return handler.send({"detail":"Open the local workbench."},status=403)
        size=int(handler.headers.get("Content-Length","0"))
        maximum={"/lab/api/library":2_000_000,"/lab/api/extract":5_000_000,"/lab/api/evaluate":2_000_000}.get(path,120000)
        if not 0<size<=maximum:
            # Drain small overruns so closing a socket with unread request bytes
            # does not reset the connection before the 413 reaches the caller.
            if 0<size<=240000:
                handler.rfile.read(size)
            return handler.send({"detail":"Choose a smaller experiment."},status=413)
        if path=="/lab/api/extract":
            return handler.send({"text":extract_text(handler.rfile.read(size))})
        if handler.headers.get_content_type()!="application/json":
            return handler.send({"detail":"Use JSON."},status=415)
        body=json.loads(handler.rfile.read(size))
        if not isinstance(body,dict):
            raise ValueError("Expected a JSON object.")
        if path=="/lab/api/launch":
            from . import launch
            return handler.send(launch.handle(lab,handler.user,body))
        if path=="/lab/api/teams":
            from . import teams
            return handler.send(teams.handle(lab,handler.user,body))
        if path=="/lab/api/library":
            from . import library
            return handler.send(library.handle(lab,handler.user,body))
        project=body.get("project")
        if isinstance(project,str) and project in lab.projects and body.get("action") in (
                "run","step","fork","resume","agents","eval_run","execute"):
            engine={"session":"agents","chain":"chain","evaluate":"evaluation","designer":"designer"}.get(
                path.rsplit("/",1)[1],"rollout")
            with telemetry.measure(lab.database,handler.user,project,engine):
                return _dispatch(handler,lab,read,path,body)
        return _dispatch(handler,lab,read,path,body)
    if path in ("/","/lab"):
        return handler.send(b"",status=302,location="/lab/")
    if path=="/lab/api/catalog":
        catalog=bridge.catalog(lab)
        user=handler.user
        catalog["lmstudio"]=lmstudio.public_settings(user)
        if catalog["lmstudio"] is not None:
            from . import model_profiles
            catalog["lmstudio"]["settings_revision"]=providers.settings_revision(user)
            catalog["lmstudio"]["credentials"]=model_profiles.credentials()
            for profile in catalog["profiles"]:
                if profile["id"] in getattr(user,"manual_profiles",{}):
                    profile["definition"]=user.manual_profiles[profile["id"]]
                    if profile["definition"].get("credential") == "@session":
                        profile["key_ready"]=bool(model_profiles.session_key(user,profile["id"],profile["definition"]))
        catalog.update(evidence=evidence.capabilities(),rollout=designer.connected(lab,user),
                       connector=operations.connector_kind() if operations.allow(user,"connector") else "",
                       connector_revision=operations.connector_revision(),
                       secure=bool(getattr(user,"accounts",None)))
        catalog["restricted"]=[p for p in lab.projects if operations.restricted(user,p) or "product" in getattr(user,"denied",())]
        if catalog["secure"]:
            from hashlib import sha256
            catalog["storage"]=sha256(str(user).encode()).hexdigest()[:24]+"-"
        if getattr(user,"docs",None) is not None:
            for group in (catalog["projects"],catalog["chain"]["products"]):
                for key in list(group):
                    if not user.docs.get(key):
                        group.pop(key)
        return handler.send(catalog)
    if path=="/lab/":
        return handler.send((ROOT/"viewer/index.html").read_bytes(),"text/html")
    name=path.removeprefix("/lab/")
    if path.startswith("/lab/") and name in ASSETS:
        mime={".css":"text/css",".html":"text/html",".js":"text/javascript"}[Path(name).suffix]
        return handler.send((ROOT/"viewer"/name).read_bytes(),mime)
    return handler.send({"detail":"Unknown asset."},status=404)


# Only running requests have a stop handle. It belongs to this session and project.
_active_evaluations = {}
_eval_lock = Lock()


def _evaluate(handler,lab,body):
    project=body.get("project")
    if not isinstance(project,str) or project not in lab.projects:
        raise ValueError("Choose an available project.")
    key=(handler.user,project)
    if body["action"]=="eval_stop":
        handle=body.get("handle")
        if not isinstance(handle,str):
            raise ValueError("Choose an active evaluation.")
        with _eval_lock:
            stop=_active_evaluations.get((*key,handle))
            if stop:
                stop.set()
        return handler.send(dict(stopping=bool(stop)))

    def execute(emit):
        handle=token_hex(12)
        stop=Event()
        with _eval_lock:
            _active_evaluations[(*key,handle)]=stop
        try:
            emit(dict(type="started",handle=handle))

            def update(packet):
                connected=emit(packet)
                return connected is not False and not stop.is_set()

            return lab.open(handler.user,project,body,on_event=update)
        finally:
            with _eval_lock:
                _active_evaluations.pop((*key,handle),None)

    return bridge.stream(handler,execute)


def _dispatch(handler,lab,read,path,body):
    if path=="/lab/api/rollout":
        return handler.send(designer.rollout_request(lab,handler.user,body))
    if path=="/lab/api/designer":
        if body.get("action")=="execute":
            return bridge.stream(handler,lambda emit:designer.handle(lab,handler.user,body,emit))
        return handler.send(designer.handle(lab,handler.user,body))
    operations.guard(handler.user,body)
    if body.get("action") in ("run","step","fork","resume","agents","eval_run"):
        providers.check_selection(body)
    if path=="/lab/api/chain":
        return bridge.dispatch(handler,lab,read,body)
    if path=="/lab/api/evaluate" and not str(body.get("action","")).startswith("eval_"):
        raise ValueError("Choose an evaluation action.")
    if path=="/lab/api/evaluate" and (body["action"]=="eval_stop" or
                                     (body["action"]=="eval_run" and body.get("stream") is True)):
        return _evaluate(handler,lab,body)
    if path=="/lab/api/session" and body.get("stream") is True:
        if body.get("action") not in ("run","step","fork","resume"):
            raise ValueError("Select a supported execution action.")
        return bridge.stream(handler,lambda emit:lab.open(handler.user,body.get("project"),body,on_event=emit))
    return telemetry.reply(handler,lab.open(handler.user,body.get("project"),body))
