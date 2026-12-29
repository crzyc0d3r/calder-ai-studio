"""Local server for the Calder rollout. Run from a source checkout with Python 3.11+."""
import argparse
import importlib
import json
import os
import re
from calder import storage
from contextlib import contextmanager
from datetime import datetime, timezone
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import urlsplit

from research import DEFAULTS, FILTERS
import studio
import lab_bridge
from calder import operations
from calder.web import serve as serve_lab
from calder.providers import check_selection
from documents import extract_text
from workflows import workflow

ROOT = Path(__file__).resolve().parent
DB = storage.database()
PRODUCTS = {p.parent.name: importlib.import_module(f"{p.parent.name}.product")
            for p in sorted(ROOT.glob("*/product.py"))}
FLOWS = {name:workflow(name,product) for name,product in PRODUCTS.items()}
TYPES = {".html":"text/html", ".js":"text/javascript", ".css":"text/css",
         ".svg":"image/svg+xml", ".png":"image/png", ".txt":"text/plain", ".csv":"text/csv"}
STUDIO_ASSETS = {
    "/studio/", "/studio/studio.css", "/studio/studio.js", "/studio/timeline.js",
    "/studio/trace.html", "/studio/sequence.js", "/studio/communication.css",
    "/studio/communication.js", "/studio/open-trace.js", "/studio/graph-layout.js", "/studio/graph-model.js",
    "/studio/graph-view.js", "/studio/graph-view.css", "/studio/example.json",
}


class Problem(ValueError):
    def __init__(self, status, detail):
        self.status = status
        super().__init__(detail)


@contextmanager
def store(user, slug, write=False):
    with storage.connect(DB, owner=user) as db:
        if write:
            storage.lock(db, "case", user, slug)
        else:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        row = db.execute("SELECT revision,payload FROM cases WHERE \"user\"=%s AND product=%s", (user,slug)).fetchone()
        version, checkpoint = (row[0],json.loads(row[1])) if row else (0,FLOWS[slug].start({}))
        yield db, version, checkpoint


def transact(user, slug, change=None):
    product = PRODUCTS[slug]
    with store(user,slug,change is not None) as (db,version,checkpoint):
        if change is not None:
            action, data = change.get("action"), change.get("data",{})
            if not isinstance(action,str) or not isinstance(data,dict) or len(action)>64:
                raise Problem(422,"Invalid command.")
            if type(change.get("version")) is not int or version != change["version"]:
                raise Problem(409,"Another tab changed this case. Refresh and review the current evidence.")
            try:
                checkpoint=FLOWS[slug].resume(checkpoint,{"action":action,"data":data})
                summary=checkpoint["state"]["summary"]
            except (KeyError,TypeError,IndexError,ArithmeticError):
                raise Problem(422,"Check the fields in this record.") from None
            version += 1
            db.execute("INSERT INTO cases VALUES(%s,%s,%s,%s) ON CONFLICT(\"user\",product) DO UPDATE SET revision=excluded.revision,payload=excluded.payload",
                       (user,slug,version,json.dumps(checkpoint,allow_nan=False)))
            db.execute("INSERT INTO events VALUES(%s,%s,%s,%s,%s,%s)",
                       (user,slug,version,datetime.now(timezone.utc).isoformat(),action,summary))
        history = db.execute("SELECT at,action,summary FROM events WHERE \"user\"=%s AND product=%s ORDER BY revision DESC LIMIT 100", (user,slug)).fetchall()
        state=checkpoint["state"]["case"]
        report = (product.report(state) if change is not None else
                  storage.cached_state(DB, user, slug, version, state, lambda: product.report(state)))
        result=dict(state=state, report=report, version=version, docs=product.DOCS,
                    checks=product.insight(state,report),
                    flow=dict(graph=checkpoint["graph"],cursor=checkpoint["cursor"],
                              trace=checkpoint["trace"],nodes=FLOWS[slug].describe()),
                    history=[dict(at=at,action=action,summary=summary) for at,action,summary in reversed(history)])
        if change is not None:
            studio.execute(db,user,slug,result,{},"Decision")
        return result


class Workspace(BaseHTTPRequestHandler):
    server_version = "Calder/1"
    timeout = 15

    def log_message(self,*args):
        pass

    def send(self, obj, mime="application/json", status=200, location=None):
        data = obj if isinstance(obj,bytes) else json.dumps(operations.protect(getattr(self,"user",None),obj), allow_nan=False).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type",mime + ("; charset=utf-8" if not mime.startswith("image") else ""))
        self.send_header("Content-Length",str(len(data)))
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","same-origin")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if getattr(self,"fresh",False):
            self.send_header("Set-Cookie",f"calder_session={self.user}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
        if location:
            self.send_header("Location",location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def route(self):
        host = self.headers.get("Host","")
        if not re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d+)?",host,re.I):
            raise Problem(403,"Open the workspace on localhost.")
        cookies = SimpleCookie()
        cookies.load(self.headers.get("Cookie",""))
        key = cookies.get("calder_session")
        self.fresh = not key or not re.fullmatch("[A-Za-z0-9_-]{32}",key.value)
        self.user = token_urlsafe(24) if self.fresh else key.value
        if operations.gate(self,DB):
            return
        path = urlsplit(self.path).path
        if path=="/lab" or path.startswith("/lab/"):
            return serve_lab(self,lab_bridge.build(DB,PRODUCTS,transact),transact)
        slug, _, resource = path.lstrip("/").partition("/")
        if slug in PRODUCTS:
            operations.require_product(self.user,slug)
        investigation = slug == "revenueguard" and slug in PRODUCTS and resource == "api/investigations"
        if investigation:
            from revenueguard import audits
            if self.command != "POST":
                return self.send(audits.get(DB, self.user, urlsplit(self.path).query))
        if self.command == "POST":
            if self.headers.get("Origin","http://"+host) != "http://"+host:
                raise Problem(403,"Open this page in the local workspace.")
            if not investigation and (slug not in PRODUCTS or resource not in ("api/action","api/ask","api/run","api/extract")):
                raise Problem(404,"Unknown command.")
            n = int(self.headers.get("Content-Length","-1"))
            limit = 12 * 1024**2 if investigation else (5_000_000 if resource=="api/extract" else 1_000_000)
            if not 0 <= n <= limit:
                raise Problem(413,"Choose a smaller file.")
            raw = self.rfile.read(n)
            if resource == "api/extract":
                return self.send({"text":extract_text(raw)})
            if self.headers.get_content_type() != "application/json":
                raise Problem(415,"Expected JSON.")
            body = json.loads(raw)
            if not isinstance(body,dict):
                raise Problem(422,"Expected an object.")
            if investigation:
                return self.send(audits.post(DB, self.user, body))
            if resource in ("api/ask","api/run"):
                operations.guard(self.user,{"action":"run"})
                check_selection(body)
                if "question" not in body:
                    raise Problem(422,"Provide a question.")
                current=transact(self.user,slug)
                with storage.connect(DB, owner=self.user) as db:
                    answer=studio.execute(db,self.user,slug,current,body,"Ask" if resource=="api/ask" else "Studio")
                return self.send(answer)
            operations.require(self.user,"product")
            approval=body.get("action") in ("ruling","approve","sign","post","clear","verify","authorize","export")
            operations.require(self.user,"approve" if approval else "edit")
            return self.send(transact(self.user,slug,body))
        if path == "/favicon.ico":
            return self.send(b"",status=204)
        if path == "/api/catalog":
            return self.send(dict(products={slug:dict(name=p.NAME,examples=studio.EXAMPLES[slug])
                                            for slug,p in PRODUCTS.items()},
                                  defaults=DEFAULTS,filters=FILTERS,model=os.environ.get("CALDER_MODEL","")))
        if path == "/studio":
            return self.send(b"",status=302,location="/studio/")
        if path in STUDIO_ASSETS:
            asset=ROOT/"viewer"/(resource or "index.html")
            if not asset.is_file():
                raise Problem(404,"Unknown studio file.")
            mime = "application/json" if asset.suffix == ".json" else TYPES[asset.suffix]
            return self.send(asset.read_bytes(), mime)
        if path == "/":
            if len(PRODUCTS)==1:
                return self.send(b"",status=302,location=f"/{next(iter(PRODUCTS))}/")
            return self.send((ROOT/"hub/index.html").read_bytes(),"text/html")
        if slug not in PRODUCTS:
            raise Problem(404,"Unknown product.")
        if path == "/"+slug:
            return self.send(b"",status=302,location=path+"/")
        if resource == "api/state":
            return self.send(transact(self.user,slug))
        if resource == "api/studio":
            current=transact(self.user,slug)
            with store(self.user,slug) as (db,_,__):
                runs=studio.recent(db,self.user,slug)
                decisions=studio.decisions(db,self.user,slug,current["version"])
            return self.send(dict(current=studio.execute(None,self.user,slug,current,{},"Preview"),
                                  runs=runs,decisions=decisions))
        if resource.startswith("api/runs/"):
            with store(self.user,slug) as (db,_,__):
                result=studio.load(db,self.user,slug,resource.removeprefix("api/runs/"))["run"]
            return self.send(result)
        if resource in ("agent.js", "actions.css"):
            asset = ROOT/resource
            return self.send(asset.read_bytes(), TYPES[asset.suffix])
        root = ROOT/slug/"static"
        asset = (root/(resource or "index.html")).resolve()
        if not asset.is_relative_to(root) or not asset.is_file() or asset.suffix not in TYPES:
            raise Problem(404,"Unknown file.")
        return self.send(asset.read_bytes(),TYPES[asset.suffix])

    def handle_request(self):
        try:
            self.route()
        except Problem as err:
            self.send({"detail":str(err)},status=err.status)
        except (ValueError,CookieError,RecursionError) as err:
            self.send({"detail":str(err)[:200]},status=422)
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return
        except Exception:
            import traceback
            traceback.print_exc()
            self.send({"detail":"Unable to finish this operation. Check the server log."},status=500)

    do_GET = do_HEAD = do_POST = handle_request


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the local enterprise AI workspaces")
    parser.add_argument("--port",type=int,default=48850)
    parser.add_argument("--host",default="127.0.0.1")
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host,args.port),Workspace) as server:
        from calder import teams
        if not storage.health(DB):
            raise SystemExit("PostgreSQL or Redis unavailable. Check docker compose ps and .env.")
        teams.serve(DB)
        print(f"Open http://127.0.0.1:{server.server_port}/",flush=True)
        server.serve_forever()
