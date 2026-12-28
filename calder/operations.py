"""Loopback access control, operational journal, limits and read-only connectors."""
from __future__ import annotations

import argparse
import contextvars
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import getpass
import hashlib
import hmac
import html
from http.client import HTTPSConnection, HTTPException
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlencode, urlsplit


ROLES = {
    "admin": {"admin", "run", "edit", "approve"},
    "operator": {"run", "edit"},
    "reviewer": {"run", "approve"},
    "viewer": set(),
}
CAPABILITIES = {"model", "jobs", "connector", "memory", "evaluation", "product", "mcp"}
_ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,47}")
_current = contextvars.ContextVar("calder_owner", default=None)
_SESSION = 8 * 3600


def _now():
    return datetime.now(timezone.utc).isoformat()


def _identity(value):
    if not isinstance(value, str) or not _ACCOUNT.fullmatch(value):
        raise ValueError("Use 2–48 letters, digits, dots, dashes or underscores, starting with a letter or digit.")
    return value.lower()


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _password(value, salt):
    return hashlib.scrypt(value.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=64*1024**2)


class Owner(str):
    """Existing data stores take this opaque scope as an ordinary SQL parameter."""
    def __new__(cls, key, database, *, name="Local operator", role="admin", org="Local",
                accounts=None, docs=None, denied=(), daily=None, calls=None):
        obj = super().__new__(cls, key)
        obj.database, obj.accounts = database, accounts
        obj.role, obj.name, obj.org = role, name, org
        obj.docs, obj.denied, obj.daily, obj.calls = docs, set(denied), daily, calls
        return obj

    def __deepcopy__(self, memo):
        return self


def team(owner):
    """Only the connected business timeline is shared by an organization."""
    if getattr(owner, "accounts", None):
        return "org:" + _digest(str(Path(owner.accounts).resolve()) + "\0" + owner.org)
    return str(owner)


def current_owner():
    return _current.get()


@contextmanager
def bind(owner):
    token = _current.set(owner)
    try:
        yield
    finally:
        _current.reset(token)


def allow(owner, permission):
    role = getattr(owner, "role", "admin")
    if permission in CAPABILITIES:
        return "run" in ROLES.get(role, ()) and permission not in getattr(owner, "denied", ())
    return permission in ROLES.get(role, ())


def require(owner, permission):
    if not allow(owner, permission):
        _audit(owner, "access.denied", str(permission))
        raise ValueError("Your account lacks permission for this action (" + str(permission) + ").")


def restricted(owner, project):
    acl = getattr(owner, "docs", None)
    return acl is not None and acl.get(project) != ["*"]


def require_product(owner, project):
    if restricted(owner, project) or "product" in getattr(owner, "denied", ()):
        raise ValueError("This account has limited source access. Use the Studio document view.")


def documents(owner, project, docs):
    if not restricted(owner, project):
        return list(docs)
    wanted = set(owner.docs.get(project, ()))
    return [d for d in docs if d.get("id") in wanted]


def case(owner, project, snapshot):
    """Computed facts, summaries, checks and drafts may depend on excluded documents."""
    if not restricted(owner, project):
        return snapshot
    docs = documents(owner, project, snapshot["docs"])
    if not docs:
        raise ValueError("No documents are available to this account in this project.")
    return dict(docs=docs, version=snapshot["version"], facts="", checks=[])


_SECRET = re.compile(r"(?i)^(?:authorization|cookie|password|passphrase|access[-_]?token|api[-_]?key|secret|client_secret|refresh_token)$")
_WORD = re.compile(r"(?i)\b(?:bearer\s+[a-z0-9._~+/=-]{4,}|sk-[a-z0-9_-]{10,}|"
                   r"(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*[^\s,;]+)")
_EMAIL = re.compile(r"(?i)\b[\w.%+-]{1,64}@[\w.-]{1,192}\.[a-z]{2,24}\b")
_ID = re.compile(r"(?<!\w)(?:\d{3}-\d{2}-\d{4}|(?:\d[ -]?){15,18}\d)(?!\w)")


def redact(value):
    """Mask common sensitive fields and patterns. Keep IDs, metrics and timestamps usable."""
    if isinstance(value, dict):
        return {k: "[redacted]" if _SECRET.fullmatch(str(k)) else redact(v) for k,v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _ID.sub("[redacted]", _EMAIL.sub("[email]", _WORD.sub("[secret]", value)))
    return value


def protect(owner, value):
    return redact(value) if getattr(owner, "accounts", None) else value


def _journal(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ops_audit (
        id INTEGER PRIMARY KEY, owner TEXT NOT NULL, created TEXT NOT NULL,
        event TEXT NOT NULL, detail TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS ops_audit_scope ON ops_audit(owner,created)")


def _accounts(db):
    _journal(db)
    db.execute("""CREATE TABLE IF NOT EXISTS ops_accounts(
        org TEXT NOT NULL, name TEXT NOT NULL, scope TEXT UNIQUE NOT NULL,
        salt BLOB NOT NULL, verifier BLOB NOT NULL, policy TEXT NOT NULL,
        PRIMARY KEY(org, name))""")
    db.execute("""CREATE TABLE IF NOT EXISTS ops_sessions(
        digest TEXT PRIMARY KEY, scope TEXT NOT NULL, expires INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS ops_attempts(
        identity TEXT PRIMARY KEY, start INTEGER NOT NULL, count INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS ops_counters(
        owner TEXT NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL,
        PRIMARY KEY(owner, day, kind))""")


def provision(path, org, name, role, *, password=None, docs=None, denied=(), daily=100, calls=200):
    """CLI-only. Updating grants invalidates sessions and changes the entire storage namespace."""
    org, name = _identity(org), _identity(name)
    if role not in ROLES or set(denied) - CAPABILITIES:
        raise ValueError("Choose a valid role and capabilities.")
    if any(type(n) is not int or not 0 <= n <= 1_000_000 for n in (daily, calls)):
        raise ValueError("Daily limits must be whole numbers from 0 to 1,000,000.")
    if docs is not None:
        for project, ids in docs.items():
            if not _ACCOUNT.fullmatch(project) or not isinstance(ids,list) or not ids or (
                    "*" in ids and ids != ["*"]) or any(not isinstance(v,str) or not v.strip() for v in ids):
                raise ValueError("Use --allow project=ID1,ID2 or --allow project=*.")
    if password is not None and (not isinstance(password, str) or not 12 <= len(password) <= 256):
        raise ValueError("Use a passphrase of 12–256 characters.")
    policy = json.dumps(dict(role=role,docs=docs,denied=list(denied),daily=daily,calls=calls))
    scope = "u:" + secrets.token_hex(24)
    with closing(sqlite3.connect(path)) as db, db:
        _accounts(db)
        if password is None:
            changes = db.execute("UPDATE ops_accounts SET policy=?,scope=? WHERE org=? AND name=?",
                                 (policy,scope,org,name))
            if not changes.rowcount:
                raise ValueError("Account was not found.")
        else:
            salt = secrets.token_bytes(24)
            try:
                db.execute("INSERT INTO ops_accounts VALUES(?,?,?,?,?,?)",
                           (org,name,scope,salt,_password(password,salt),policy))
            except sqlite3.IntegrityError:
                raise ValueError("Account already exists.") from None
        _record(db, scope, "access.granted", role)


def _load(db, scope, database, accounts):
    row=db.execute("SELECT org, name, policy FROM ops_accounts WHERE scope=?", (scope,)).fetchone()
    if row:
        return Owner(scope, database, accounts=accounts, org=row[0], name=row[1], **json.loads(row[2]))


def resolve(scope, database):
    """Workers recheck current grants. Old jobs cannot cross authentication modes."""
    path = os.environ.get("CALDER_ACCOUNTS")
    if path:
        with closing(sqlite3.connect(path)) as db:
            return _load(db,scope,database,path)
    if not scope.startswith("u:"):
        return Owner(scope,database)


def _login(path, org, name, password):
    org, name = _identity(org), _identity(name)
    if not isinstance(password,str) or len(password)>256:
        return
    identity = _digest(org+"\0"+name)
    now = int(time.time())
    with closing(sqlite3.connect(path,timeout=8)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        attempt=db.execute("SELECT start,count FROM ops_attempts WHERE identity=?", (identity,)).fetchone()
        if attempt and attempt[0]+300>now and attempt[1]>=6:
            raise ValueError("Too many attempts. Try again in five minutes.")
        db.execute("""INSERT INTO ops_attempts VALUES(?,?,1)
            ON CONFLICT(identity) DO UPDATE SET
            start=CASE WHEN start+300<=excluded.start THEN excluded.start ELSE start END,
            count=CASE WHEN start+300<=excluded.start THEN 1 ELSE count+1 END""", (identity,now))
        row=db.execute("SELECT scope,salt,verifier FROM ops_accounts WHERE org=? AND name=?", (org,name)).fetchone()
        check=_password(password,row[1] if row else bytes(24))
        if not row or not hmac.compare_digest(check,row[2]):
            if row:
                _record(db,row[0],"login.failed")
            return
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM ops_attempts WHERE identity=?", (identity,))
        db.execute("DELETE FROM ops_sessions WHERE expires<=?", (now,))
        db.execute("INSERT INTO ops_sessions VALUES(?,?,?)", (_digest(token),row[0],now+_SESSION))
        _record(db,row[0],"login.success")
        return token


def _session(path, token, database):
    if not token:
        return
    with closing(sqlite3.connect(path)) as db:
        result=db.execute("SELECT scope FROM ops_sessions WHERE digest=? AND expires>?",
                          (_digest(token),int(time.time()))).fetchone()
        return _load(db,result[0],database,path) if result else None


def _record(db, owner, event, detail=""):
    db.execute("INSERT INTO ops_audit(owner,created,event,detail) VALUES(?,?,?,?)",
               (owner,_now(),event,redact(str(detail))[:120]))


def _audit(owner,event,detail=""):
    if getattr(owner,"accounts",None):
        with closing(sqlite3.connect(owner.accounts)) as db, db:
            _record(db,owner,event,detail)


def _reserve(owner, kind, detail):
    if not getattr(owner,"accounts",None):
        return
    day = _now()[:10]
    limit = {"runs": owner.daily, "calls": owner.calls}[kind]
    with closing(sqlite3.connect(owner.accounts, timeout=8)) as store, store:
        changed=store.execute("""INSERT INTO ops_counters
            SELECT ?,?,?,1 WHERE ?>0
            ON CONFLICT(owner,day,kind) DO UPDATE SET amount=amount+1 WHERE amount<?""",
            (owner,day,kind,limit,limit)).rowcount
        if changed:
            _record(store,owner,kind+".accepted",detail)
        else:
            _record(store,owner,kind+".blocked","Daily limit reached")
    if not changed:
        raise ValueError("Daily limit reached for "+kind+". Quotas reset at 00:00 UTC.")


def guard(owner, body):
    """Authorize before dispatch, including non-streaming and archived run paths."""
    action=body.get("action","preview")
    project=body.get("project")
    if project and getattr(owner,"docs",None) is not None and (
            not isinstance(project,str) or not owner.docs.get(project)):
        raise ValueError("Your account lacks access to this project.")
    if action in ("run","step","fork","resume","agents","eval_run","benchmark"):
        require(owner,"run")
        if action in ("eval_run","benchmark"):
            require(owner,"evaluation")
        _reserve(owner,"runs",action)
    elif action in ("remember","retire"):
        require(owner,"memory")
        require(owner,"edit")
        _audit(owner,"memory."+action)
    elif action == "eval_save":
        require(owner,"evaluation")
        require(owner,"approve" if body.get("approve") else "edit")
        _audit(owner,"suite.approve" if body.get("approve") else "suite.save")


@contextmanager
def model_call(owner, profile):
    if owner is None or not getattr(owner,"accounts",None):
        yield
        return
    require(owner,"model")
    profile=profile.get("id","") if isinstance(profile,dict) else str(profile)
    _reserve(owner,"calls",profile)
    started=time.monotonic()
    try:
        yield
    except Exception:
        _audit(owner,"model.failed",profile)
        raise
    else:
        _audit(owner,"model.completed",f"{profile} · {int(1000*(time.monotonic()-started))} ms")

def _signin(error=""):
    return ("""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>Sign in to Calder</title>
    <style>*{box-sizing:border-box}body{display:grid;min-height:100vh;place-items:center;margin:0;padding:4vw;
    background:#10362e;color:#193731;font:16px/1.45 "Segoe UI",system-ui,sans-serif}
    form{background:white;padding:clamp(20px,5vw,40px);border-radius:20px;width:min(100%,430px)}
    h1{letter-spacing:-.05em;margin:.4em 0}label,input,button{display:block;width:100%;font:inherit}
    input{margin-top:5px;border-radius:8px;border:1px solid #a7bdb2;padding:10px}
    label{font-weight:600;margin:12px 0}button{background:#10513f;color:white;border:0;padding:12px;
    border-radius:8px;font-weight:600;margin-top:22px;cursor:pointer}p{color:#93371c}
    b{font-size:19px;letter-spacing:-.04em;color:#10513f}small{color:#526b61}</style></head><body>
    <form method="post" action="/lab/login"><b>Calder AI Studio</b><h1>Sign in</h1>
    <small>Use the local account your administrator created.</small><p role="alert">""" +
    html.escape(error)+"""</p><label>Organization<input name="org" required autocomplete="organization"></label>
    <label>Username<input name="name" required autocomplete="username"></label>
    <label>Passphrase<input type="password" name="password" required autocomplete="current-password"></label>
    <button>Sign in</button></form></body></html>""").encode()


def _redirect(handler, cookie, value, url):
    handler.send_response(303)
    handler.send_header("Set-Cookie",f"{cookie}={value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={_SESSION if value else 0}")
    handler.send_header("Location",url)
    handler.send_header("Cache-Control","no-store")
    handler.send_header("Content-Length","0")
    handler.end_headers()


def _proxy_active():
    return any(k in os.environ for k in ("CALDER_PROXY_TOKEN","CALDER_PROXY_ORIGIN"))


def _proxy_settings():
    origin=os.getenv("CALDER_PROXY_ORIGIN","")
    token=os.getenv("CALDER_PROXY_TOKEN","")
    if (not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::\d{1,5})?",origin)
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",token)):
        raise ValueError("Configure a valid trusted proxy.")
    return origin,token


def _proxy_identity(handler,database,accounts):
    """Trust only a local authenticated intermediary with an exact public origin."""
    origin,token=_proxy_settings()
    if handler.client_address[0] not in ("127.0.0.1","::1"):
        raise ValueError()
    headers=handler.headers
    def one(key):
        values=headers.get_all(key) or []
        if len(values)!=1:
            raise ValueError()
        return values[0]
    if not hmac.compare_digest(one("X-Calder-Proxy-Token").encode(),token.encode()):
        raise ValueError()
    user,org=(_identity(one(k)) for k in ("X-Calder-User","X-Calder-Org"))
    if handler.command=="POST" or "Origin" in headers:
        if one("Origin")!=origin:
            raise ValueError()
        # Only after validation, translate the origin to the internal loopback host
        # checked again by both application transports.
        headers.replace_header("Origin","http://"+one("Host"))
    with closing(sqlite3.connect(accounts)) as db:
        row=db.execute("SELECT scope FROM ops_accounts WHERE org=? AND name=?",(org,user)).fetchone()
        if not row:
            raise ValueError()
        identity=_load(db,row[0],database,accounts)
        if not identity:
            raise ValueError()
        return identity


def healthy(database):
    try:
        accounts=os.environ.get("CALDER_ACCOUNTS")
        if _proxy_active():
            _proxy_settings()
            if not accounts:
                return False
        if accounts:
            if not Path(accounts).is_file() or Path(database).resolve()==Path(accounts).resolve():
                return False
            with closing(sqlite3.connect(accounts,timeout=1)) as db:
                db.execute("SELECT scope FROM ops_accounts LIMIT 1")
        with closing(sqlite3.connect(database,timeout=1)) as db:
            db.execute("SELECT name FROM sqlite_master LIMIT 1")
        return True
    except (sqlite3.Error,OSError,ValueError):
        return False


def gate(handler,database):
    """Install per-request identity or serve a private operations / authentication route."""
    _current.set(None)
    path=urlsplit(handler.path).path
    accounts=os.environ.get("CALDER_ACCOUNTS")
    post=handler.command=="POST"
    if path=="/healthz" and not post:
        handler.fresh=False
        ready=healthy(database)
        handler.send({"ready":ready},status=200 if ready else 503)
        return True
    if _proxy_active():
        handler.fresh=False
        if not accounts or not Path(accounts).is_file() or Path(database).resolve()==Path(accounts).resolve():
            handler.send({"detail":"Check account and proxy settings."},status=503)
            return True
        try:
            handler.user=_proxy_identity(handler,database,accounts)
        except ValueError:
            handler.send({"detail":"Use your organization’s identity gateway."},status=403)
            return True
    if accounts or path=="/lab/api/operations":
        if post and handler.headers.get("Origin","http://"+handler.headers["Host"])!="http://"+handler.headers["Host"]:
            handler.send({"detail":"Use the local Studio."},status=403)
            return True
    if accounts and not _proxy_active():
        handler.fresh=False
        if not Path(accounts).is_file() or Path(database).resolve()==Path(accounts).resolve():
            handler.send({"detail":"Check the separate CALDER_ACCOUNTS database."},status=503)
            return True
        cookie="calder_login_"+str(handler.server.server_port)
        jar=SimpleCookie()
        jar.load(handler.headers.get("Cookie",""))
        token=jar[cookie].value if cookie in jar else ""
        if path=="/lab/login":
            if not post:
                handler.send(_signin(),"text/html")
            else:
                n=int(handler.headers.get("Content-Length",0))
                if not 0<n<=4096 or handler.headers.get_content_type()!="application/x-www-form-urlencoded":
                    handler.send(_signin("Use the sign-in form."),"text/html",status=400)
                    return True
                try:
                    form=parse_qs(handler.rfile.read(n).decode(),max_num_fields=3)
                    token=_login(accounts,*(form.get(key,[""])[0] for key in ("org","name","password")))
                    if not token:
                        raise ValueError("Check your organization, username and passphrase.")
                except ValueError as exc:
                    handler.send(_signin(str(exc)),"text/html",status=401)
                else:
                    _redirect(handler,cookie,token,"/lab/")
            return True
        if path=="/lab/logout" and post:
            with closing(sqlite3.connect(accounts)) as db,db:
                db.execute("DELETE FROM ops_sessions WHERE digest=?",(_digest(token),))
            _redirect(handler,cookie,"","/lab/login")
            return True
        identity=_session(accounts,token,database)
        if not identity:
            if post or "/api/" in path:
                handler.send({"detail":"Session expired. Reload Studio to sign in."},status=401)
            else:
                handler.send(b"",status=302,location="/lab/login")
            return True
        handler.user=identity
    elif not accounts:
        handler.user=Owner(handler.user,database)
    _current.set(handler.user)
    if path!="/lab/api/operations":
        return False
    if not post or handler.headers.get_content_type()!="application/json":
        handler.send({"detail":"Use a Studio JSON request."},status=405)
        return True
    n=int(handler.headers.get("Content-Length",0))
    if not 0<n<=16384:
        handler.send({"detail":"Choose a smaller operation."},status=413)
        return True
    body=json.loads(handler.rfile.read(n))
    if not isinstance(body,dict):
        raise ValueError("Expected an operation.")
    result=handle(handler.user,body)
    handler.send(result)
    return True


_RECORD_LIMIT = 2_000_000
_TIME_LIMIT = 8


def _connection():
    """Exactly one server-owned source. Never take a URL, path or credential from a request."""
    file, url, token = (os.environ.get("CALDER_CONNECTOR_"+k,"") for k in ("FILE","URL","TOKEN"))
    if file and not url:
        return "file",file,None
    if (not file and url and len(url)<=2048 and not re.search(r"[\s\\@?#\x00-\x1f]",url)
            and re.fullmatch(r"[a-zA-Z0-9._~+/=-]{8,4096}",token)):
        endpoint=urlsplit(url)
        if (endpoint.scheme=="https" and endpoint.hostname and endpoint.port!=0
                and not endpoint.path.startswith("//") and token not in url):
            return "https",url,token
    raise ValueError("Configure one JSON source on both the server and the worker.")


def connector_kind():
    try:
        return _connection()[0]
    except ValueError:
        return ""


def connector_enabled():
    return bool(connector_kind())


def connector_revision():
    if connector_enabled():
        kind,source,_=_connection()
        return _digest(kind+"\0"+source)
    return ""


def _download(url,token,org,project):
    endpoint=urlsplit(url)
    path=(endpoint.path or "/")+"?"+urlencode(dict(org=org,project=project))
    headers={"Accept":"application/json","Authorization":"Bearer "+token,"Accept-Encoding":"identity"}
    deadline=time.monotonic()+_TIME_LIMIT
    with closing(HTTPSConnection(endpoint.hostname,endpoint.port,timeout=_TIME_LIMIT)) as client:
        client.request("GET",path,headers=headers)
        with closing(client.getresponse()) as response:
            expected=response.getheader("Content-Length")
            if (response.status!=200 or response.getheader("Content-Type","").split(";",1)[0].strip().lower()!="application/json"
                    or response.getheader("Content-Encoding","identity").lower()!="identity"
                    or (expected is not None and not 0<=int(expected)<=_RECORD_LIMIT)):
                raise ValueError()
            raw=bytearray()
            while len(raw)<=_RECORD_LIMIT:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise TimeoutError()
                if client.sock:
                    client.sock.settimeout(remaining)
                block=response.read1(min(65536,_RECORD_LIMIT+1-len(raw)))
                if not block:
                    if expected is not None and len(raw)!=int(expected):
                        raise ValueError()
                    if time.monotonic()>deadline:
                        raise TimeoutError()
                    return raw
                raw.extend(block)
    raise ValueError()


def connector(owner, project, *, revision=None):
    """Perform one explicit read. Reject stale selection before contacting an HTTPS service."""
    require(owner, "connector")
    project=_identity(project)
    org=getattr(owner,"org","")
    _identity(org)
    if getattr(owner,"docs",None) is not None and not owner.docs.get(project):
        raise ValueError("Your account lacks access to this project.")
    try:
        kind,source,token=_connection()
    except ValueError:
        raise ValueError("Check the connector configuration on the server and worker.") from None
    if (kind=="https" or revision is not None) and revision!=_digest(kind+"\0"+source):
        raise ValueError("Connector changed. Refresh Studio and choose the source again.")
    try:
        if kind=="file":
            with open(source,"rb") as stream:
                raw=stream.read(_RECORD_LIMIT+1)
        else:
            raw=_download(source,token,org,project)
        if len(raw)>_RECORD_LIMIT:
            raise ValueError()
        rows=json.loads(raw)
        if not isinstance(rows,list) or len(rows)>512:
            raise ValueError()
        docs=[]
        seen=set()
        for row in rows:
            if not isinstance(row,dict) or not all(isinstance(row.get(k),str)
                    for k in ("id","org","project","title","text")):
                raise ValueError()
            if row["org"]!=org or row["project"]!=project:
                continue
            if token and any(token in row[k] for k in ("id","title","text")):
                raise ValueError()
            key=row["id"]
            if not key.strip() or key in seen or len(key)>96 or not row["text"].strip() or (
                    len(row["text"])>10000 or not 1<=len(row["title"])<=200):
                raise ValueError()
            seen.add(key)
            docs.append(redact({k:row[k] for k in ("id","title","text")}))
        visible=documents(owner,project,docs)
        _audit(owner,"connector.read",project+" · "+str(len(visible))+" records")
        return visible
    except (OSError, HTTPException, RecursionError, ValueError, OverflowError):
        _audit(owner,"connector.failed",project)
        raise ValueError("Check connector access and the record format on the server.") from None


def _report(owner,db):
    def read(store):
        rows=store.execute("""SELECT created,event,detail FROM ops_audit
               WHERE owner=? ORDER BY id DESC LIMIT 25""",(owner,))
        log=[dict(created=x,event=y,detail=z) for x,y,z in rows]
        counts={}
        if owner.accounts:
            counts=dict(store.execute(
                "SELECT kind,amount FROM ops_counters WHERE owner=? AND day=?",(owner,_now()[:10])))
        return dict(events=log,runs=counts.get("runs",0),calls=counts.get("calls",0))
    if owner.accounts:
        with closing(sqlite3.connect(owner.accounts)) as store:
            return read(store)
    return read(db)


def _history(db,owner,project,days,ack):
    """Review a fingerprinted scope before changing specific historical artifacts."""
    from .memory import Memory
    require(owner,"admin")
    if type(days) is not int or not 1<=days<=3650:
        raise ValueError("Set a retention period of 1–3650 days.")
    cutoff=(datetime.now(timezone.utc)-timedelta(days=days)).date().isoformat()
    db.execute("BEGIN IMMEDIATE")
    tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    selected={}
    operations=[]
    stamp=hashlib.sha256((owner+project+cutoff).encode())
    specs=(
        ("calder_runs","project","created",""),
        ("runs","product","created",""),
        ("calder_evaluations","project","created"," AND type='run'"),
        ("calder_usage","project","created",""),
        ("designer_runs","project","created",""),
        ("designer_feedback","project","created",""),
        ("calder_activity","project","created",""),
        ("calder_team_runs","project","created"," AND status IN ('finished','failed','cancelled','limited')"),
        ("ops_jobs","project","updated"," AND state IN ('completed','failed','cancelled')"),
    )
    for table,key,when,extra in specs:
        if table not in tables:
            continue
        where=f"WHERE owner=? AND {key}=? AND {when}<?"+extra
        params=(owner,project,cutoff)
        rows=db.execute(f"SELECT rowid,{when} FROM {table} "+where+" ORDER BY rowid",params)
        selected[table]=0
        for row in rows:
            stamp.update(repr((table,row)).encode())
            selected[table]+=1
        operations.append((f"DELETE FROM {table} "+where,params))
    expired=[]
    if "calder_memory_journal" in tables:
        expired=[row[0] for row in db.execute("""SELECT id FROM calder_memory_journal m
            WHERE owner=? AND project=? AND kind='episodic' AND operation='remember' AND created<?
            AND NOT EXISTS(SELECT 1 FROM calder_memory_journal n
            WHERE n.owner=m.owner AND n.project=m.project AND n.kind=m.kind
            AND n.item_key=m.item_key AND n.version>m.version) ORDER BY id""",(owner,project,cutoff))]
        stamp.update(repr(expired).encode())
    selected["episodes to retire"]=len(expired)
    token=stamp.hexdigest()
    if ack is not None:
        if not isinstance(ack,str) or not hmac.compare_digest(ack,token):
            raise ValueError("The retention scope changed. Recheck the counts first.")
        for sql,params in operations:
            db.execute(sql,params)
        if expired:
            memory=Memory(db,owner,project)
            for key in expired:
                memory.forget(key)
        _event(db,owner,"retention.applied",project+" · "+str(sum(selected.values()))+" rows")
    return dict(cutoff=cutoff,counts=selected,token=token,applied=ack is not None)


def _event(db,owner,event,detail=""):
    if owner.accounts:
        _audit(owner,event,detail)
    else:
        _record(db,owner,event,detail)


def handle(owner,body):
    from . import worker, mcp
    action=body.get("action","status")
    project=_identity(body.get("project"))
    if owner.docs is not None and not owner.docs.get(project):
        raise ValueError("Your account lacks access to this project.")
    with closing(sqlite3.connect(owner.database,timeout=8)) as db,db:
        worker.schema(db)
        if action=="status":
            return dict(user=dict(name=owner.name,org=owner.org,role=owner.role,secure=bool(owner.accounts),
                                  proxy=_proxy_active(),
                                  limited=restricted(owner,project),daily=owner.daily,calls=owner.calls),
                        can={x:allow(owner,x) for x in ("admin","jobs","connector","mcp")},
                        mcp=mcp.enabled() and allow(owner,"mcp") and not restricted(owner,project),
                        mcp_revision=mcp.revision() if allow(owner,"mcp") else "",
                        connector=connector_enabled(),connector_kind=connector_kind(),
                        connector_revision=connector_revision() if allow(owner,"connector") else "",
                        **_report(owner,db),**worker.status(db,owner,project))
        if action in ("mcp_list","mcp_call"):
            require(owner,"mcp")
            if restricted(owner,project):
                raise ValueError("MCP requires access to the whole project.")
            if not mcp.enabled() or body.get("mcp_revision")!=mcp.revision():
                raise ValueError("Recheck MCP settings and refresh the page.")
            if action=="mcp_list":
                return dict(tools=mcp.tools(owner,project))
            _reserve(owner,"runs","mcp")
            result=mcp.call(owner,project,body.get("name"),body.get("arguments"))
            if not owner.accounts:
                _record(db,owner,"mcp.call",body["name"])
            return dict(result=result)
        if action=="enqueue":
            return worker.enqueue(db,owner,project,body)
        if action=="job":
            return worker.detail(db,owner,project,body.get("id"))
        if action=="cancel":
            return worker.cancel(db,owner,project,body.get("id"))
        if action=="connector":
            docs=connector(owner,project,revision=body.get("connector_revision"))
            if not owner.accounts:
                _event(db,owner,"connector.read",project+" · "+str(len(docs))+" records")
            return dict(records=[{"id":d["id"],"title":d["title"]} for d in docs])
        if action=="retention":
            return _history(db,owner,project,body.get("days"),body.get("confirm"))
        raise ValueError("Unknown operations action.")


def main():
    parser=argparse.ArgumentParser(description="Create a local account or replace access grants and invalidate old sessions")
    parser.add_argument("action",choices=("create","grant"))
    parser.add_argument("--accounts",required=True)
    parser.add_argument("--org",required=True)
    parser.add_argument("--name",required=True)
    parser.add_argument("--role",choices=sorted(ROLES),required=True)
    parser.add_argument("--allow",action="append",help="project=DOC1,DOC2 or project=*")
    parser.add_argument("--deny",action="append",choices=sorted(CAPABILITIES),default=[])
    parser.add_argument("--daily",type=int,default=100,help="Daily run attempts")
    parser.add_argument("--calls",type=int,default=200,help="Daily model calls")
    args=parser.parse_args()
    try:
        docs=dict(item.split("=",1) for item in args.allow) if args.allow else None
        if docs is not None:
            docs={key:raw.split(",") for key,raw in docs.items()}
        password=None
        if args.action=="create":
            password=getpass.getpass("Passphrase (12–256 characters): ")
            if password!=getpass.getpass("Repeat passphrase: "):
                raise ValueError("Passphrases did not match.")
        provision(args.accounts,args.org,args.name,args.role,password=password,docs=docs,
                  denied=args.deny,daily=args.daily,calls=args.calls)
    except (ValueError,sqlite3.Error) as exc:
        parser.error(str(exc))
    print("Access saved. Set CALDER_ACCOUNTS to this account database in the server and worker.")


if __name__=="__main__":
    main()
