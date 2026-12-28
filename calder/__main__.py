"""Run a standalone Calder workbench on loopback."""
import argparse
import json
import re
import psycopg
from . import storage
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_urlsafe

from .lab import Workbench
from .web import serve
from . import operations


class Handler(BaseHTTPRequestHandler):
    timeout=15
    def log_message(self,*args):
        pass

    def send(self,obj,mime="application/json",status=200,location=None):
        data=obj if isinstance(obj,bytes) else json.dumps(operations.protect(getattr(self,"user",None),obj),allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if location:
            self.send_header("Location",location)
        if getattr(self,"fresh",False):
            self.send_header("Set-Cookie",f"lab_session={self.user}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(data)

    def handle_lab(self):
        try:
            if not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::\d+)?",self.headers.get("Host","")):
                return self.send({"detail":"Use localhost."},status=403)
            cookie=SimpleCookie(self.headers.get("Cookie","")).get("lab_session")
            self.fresh=not cookie or not re.fullmatch(r"[A-Za-z0-9_-]{32}",cookie.value)
            self.user=token_urlsafe(24) if self.fresh else cookie.value
            if not operations.gate(self,self.server.lab.database):
                serve(self,self.server.lab)
        except (ValueError,CookieError,RecursionError) as exc:
            self.send({"detail":str(exc)[:200]},status=422)
        except psycopg.Error:
            self.send({"detail":"Unable to store this experiment."},status=500)
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return

    do_GET=do_HEAD=do_POST=handle_lab


def main():
    parser=argparse.ArgumentParser(description="Open the Calder AI workbench locally")
    parser.add_argument("--port",type=int,default=48851)
    parser.add_argument("--db",default=storage.database("calder"))
    args=parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        server.lab=Workbench(args.db)
        from . import teams
        if not storage.health(server.lab.database):
            raise SystemExit("PostgreSQL or Redis unavailable. Check docker compose ps and .env.")
        teams.serve(server.lab.database)
        print(f"Open http://127.0.0.1:{server.server_port}/lab/",flush=True)
        server.serve_forever()


if __name__=="__main__":
    main()
