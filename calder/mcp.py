"""Read-only MCP tools over Streamable HTTP. Endpoints and grants are operator-owned."""
import argparse
from contextlib import closing, contextmanager
import hmac
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import re
import secrets
from threading import Lock
import time
from urllib.parse import urlsplit

from . import operations as ops

VERSION = "2025-11-25"
_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,63}")
_LIMIT = 256_000
_CALL_SIZE = 8_192
_TOKEN = re.compile(r"[A-Za-z0-9_.~/+=-]{24,512}")


def _settings():
    url,token,grants=(os.getenv("CALDER_MCP_"+k,"") for k in ("URL","TOKEN","TOOLS"))
    if not _TOKEN.fullmatch(token) or token in url or re.search(r"[\s\\@?#\x00-\x1f]",url):
        raise ValueError("Check the configured MCP server and bearer token.")
    target=urlsplit(url)
    if (not target.hostname or target.port==0 or target.path.startswith("//") or
            not (target.scheme=="https" or target.scheme=="http" and target.hostname in ("127.0.0.1","::1"))):
        raise ValueError("Use HTTPS or a numeric loopback HTTP address for MCP.")
    allowed=sorted(set(k.strip() for k in grants.split(",")))
    if len(allowed)>32 or not all(_NAME.fullmatch(k) for k in allowed):
        raise ValueError("List up to 32 approved tool names in CALDER_MCP_TOOLS.")
    return target,token,allowed


def enabled():
    try:
        _settings()
        return True
    except ValueError:
        return False


def revision():
    if not enabled():
        return ""
    url,_,allowed=_settings()
    return ops._digest(json.dumps([url.geturl(),allowed]))


def _check_schema(schema):
    if (not isinstance(schema,dict) or schema.get("type")!="object" or
            set(schema)-{"type","properties","required","additionalProperties","title","description","$schema"}):
        raise ValueError()
    props=schema.get("properties",{})
    required=schema.get("required",[])
    if (not isinstance(props,dict) or len(props)>20 or not isinstance(required,list)
            or not isinstance(schema.get("additionalProperties",False),bool)
            or any(not isinstance(k,str) or k not in props for k in required)):
        raise ValueError()
    for key,field in props.items():
        if (not _NAME.fullmatch(key) or key in {"constructor","prototype","token"}
                or ops._SECRET.fullmatch(key) or not isinstance(field,dict)
                or set(field)-{"type","title","description","minimum","maximum","minLength","maxLength","enum","default"}
                or field.get("type") not in ("string","number","integer","boolean")):
            raise ValueError()
        for k in ("minimum","maximum","minLength","maxLength"):
            if k in field and (type(field[k]) not in (int,float) or not math.isfinite(field[k])):
                raise ValueError()
        if "enum" in field and (not isinstance(field["enum"],list) or not 1<=len(field["enum"])<=64
                                or any(type(v) not in (int,float,str,bool) for v in field["enum"])):
            raise ValueError()
    return props


def _validate(schema,arguments):
    props=_check_schema(schema)
    if (not isinstance(arguments,dict) or len(json.dumps(arguments,allow_nan=False))>_CALL_SIZE
            or set(arguments)-props.keys() or set(schema.get("required",()))-arguments.keys()):
        raise ValueError("Supply only approved fields and include every required argument.")
    types={"string":(str,), "integer":(int,), "boolean":(bool,), "number":(int,float)}
    for key,value in arguments.items():
        field=props[key]
        if (type(value) not in types[field["type"]] or ("enum" in field and value not in field["enum"]) or
                (isinstance(value,str) and (len(value)>1024 or
                    not field.get("minLength",0)<=len(value)<=field.get("maxLength",1024))) or
                (type(value) in (int,float) and (not math.isfinite(value) or
                    not field.get("minimum",-1e15)<=value<=field.get("maximum",1e15)))):
            raise ValueError("Check tool argument "+key+".")


def _read(response):
    expected=response.getheader("Content-Length",None)
    if expected is not None and (not expected.isdigit() or int(expected)>_LIMIT):
        raise ValueError()
    mime=response.getheader("Content-Type","").split(";")[0].lower().strip()
    end=time.monotonic()+8
    if mime=="application/json":
        raw=bytearray()
        while len(raw)<=_LIMIT and time.monotonic()<end:
            block=response.read1(min(65536,_LIMIT+1-len(raw)))
            if not block:
                if expected is not None and len(raw)!=int(expected):
                    raise ValueError()
                return json.loads(raw)
            raw.extend(block)
    if mime=="text/event-stream":
        data=[]
        size=0
        while size<_LIMIT and time.monotonic()<end:
            line=response.readline(_LIMIT+1-size)
            size+=len(line)
            if not line or size>_LIMIT:
                break
            if line.startswith(b"data:"):
                data.append(line[5:].strip())
            elif not line.strip() and data:
                message=json.loads(b"\n".join(data))
                if not isinstance(message,dict) or "id" in message:
                    return message
                data=[]
    raise ValueError()


class _Session:
    def __init__(self,target,token,owner,project):
        self.target=target
        self.token=token
        self.headers={"Content-Type":"application/json","Accept":"application/json, text/event-stream",
                      "Authorization":"Bearer "+token,"X-Calder-Organization":getattr(owner,"org","Local"),
                      "X-Calder-Project":project,"X-Calder-Scope":ops._digest(str(owner))}
        self.serial=0

    def rpc(self,method,params,notify=False):
        self.serial+=1
        value=dict(jsonrpc="2.0",method=method,params=params)
        if not notify:
            value["id"]=self.serial
        raw=json.dumps(value,allow_nan=False).encode()
        client=HTTPSConnection if self.target.scheme=="https" else HTTPConnection
        with closing(client(self.target.hostname,self.target.port,timeout=8)) as conn:
            conn.request("POST",self.target.path or "/",body=raw,headers=self.headers)
            with closing(conn.getresponse()) as response:
                if notify and response.status==202:
                    return
                if notify or response.status!=200:
                    raise ValueError()
                result=_read(response)
                if (not isinstance(result,dict) or result.get("jsonrpc")!="2.0" or
                        type(result.get("id")) is not int or result["id"]!=self.serial or
                        "error" in result or not isinstance(result.get("result"),dict)
                        or self.token in json.dumps(result,allow_nan=False)):
                    raise ValueError()
                sid=response.getheader("Mcp-Session-Id")
                if method=="initialize":
                    if sid is not None:
                        if not re.fullmatch(r"[!-~]{1,256}",sid) or self.token in sid:
                            raise ValueError()
                        self.headers["Mcp-Session-Id"]=sid
                    self.headers["MCP-Protocol-Version"]=VERSION
                elif sid and sid!=self.headers.get("Mcp-Session-Id"):
                    raise ValueError()
                return result["result"]

    def close(self):
        if "Mcp-Session-Id" not in self.headers:
            return
        client=HTTPSConnection if self.target.scheme=="https" else HTTPConnection
        try:
            with closing(client(self.target.hostname,self.target.port,timeout=3)) as conn:
                conn.request("DELETE",self.target.path or "/",headers=self.headers)
                conn.getresponse().close()
        except (OSError,HTTPException):
            pass


@contextmanager
def _session(owner,project):
    ops.require(owner,"mcp")
    project=ops._identity(project)
    if ops.restricted(owner,project):
        raise ValueError("MCP requires access to the whole project.")
    if getattr(owner,"accounts",None) and not ops.resolve(owner,owner.database):
        raise ValueError("This grant has changed. Sign in again.")
    target,token,allowed=_settings()
    session=_Session(target,token,owner,project)
    try:
        init=session.rpc("initialize",dict(protocolVersion=VERSION,capabilities={},
                            clientInfo={"name":"calder","version":"1.0"}))
        if (init.get("protocolVersion")!=VERSION or not isinstance(init.get("serverInfo"),dict)
                or not isinstance(init.get("capabilities",{}).get("tools"),dict)):
            raise ValueError()
        session.rpc("notifications/initialized",{},notify=True)
        catalog={}
        params={}
        for _ in range(4):
            page=session.rpc("tools/list",params)
            rows=page.get("tools")
            if not isinstance(rows,list) or len(rows)>256:
                raise ValueError()
            for tool in rows:
                name=tool["name"]
                if name not in allowed:
                    continue
                if name in catalog:
                    raise ValueError()
                flags=tool.get("annotations",{})
                if flags.get("readOnlyHint") is not True or flags.get("destructiveHint",False) is not False:
                    continue
                schema=tool["inputSchema"]
                _check_schema(schema)
                catalog[name]=dict(name=name,description=ops.redact(str(tool.get("description",""))[:500]),
                                   inputSchema=dict(schema,additionalProperties=False))
            if not page.get("nextCursor"):
                break
            cursor=page["nextCursor"]
            if not isinstance(cursor,str) or len(cursor)>1024:
                raise ValueError()
            params={"cursor":cursor}
        else:
            raise ValueError()
        if len(json.dumps(catalog))>64_000:
            raise ValueError()
        yield session,catalog
    except (OSError,HTTPException,ValueError,KeyError,TypeError,AttributeError,RecursionError,OverflowError):
        ops._audit(owner,"mcp.failed",project)
        raise ValueError("MCP operation failed. Check the server, authorized tool and input schema.") from None
    finally:
        session.close()


def tools(owner,project):
    """List only tools explicitly approved by the operator and advertised as read-only."""
    with _session(owner,project) as (_,catalog):
        ops._audit(owner,"mcp.list",project)
        return list(catalog.values())


def call(owner,project,name,arguments):
    """Negotiate and validate against the currently offered schema, never an archived client copy."""
    if not isinstance(name,str) or not _NAME.fullmatch(name) or name not in _settings()[2]:
        raise ValueError("Choose an approved MCP tool.")
    with _session(owner,project) as (session,catalog):
        _validate(catalog[name]["inputSchema"],arguments)
        if ops.redact(arguments)!=arguments or session.token in json.dumps(arguments):
            raise ValueError()
        result=session.rpc("tools/call",dict(name=name,arguments=arguments))
        if result.get("isError") or not isinstance(result.get("content"),list):
            raise ValueError()
        if any(part.get("type")!="text" or not isinstance(part["text"],str) for part in result["content"]):
            raise ValueError()
        if "structuredContent" in result:
            value=result["structuredContent"]
        else:
            value={"text":"\n".join(p["text"] for p in result["content"])}
        if (not isinstance(value,dict) or len(json.dumps(value,allow_nan=False))>32000
                or session.headers.get("Mcp-Session-Id","\0") in json.dumps(value)):
            raise ValueError()
        ops._audit(owner,"mcp.call",project+" · "+name)
        return ops.redact(value)

def _tool(name,description,properties):
    return dict(name=name,description=description,annotations={"readOnlyHint":True,"destructiveHint":False,
                "openWorldHint":False},inputSchema=dict(type="object",properties=properties,
                additionalProperties=False,required=list(properties)))


DEMO=[
    _tool("shipment_lookup","Look up a synthetic shipment, such as SO-318 or SO-412.",
          {"order":{"type":"string","minLength":2,"maxLength":32}}),
    _tool("freight_quote","Estimate the USD charge for shipping one to 100 demonstration units.",
          {"units":{"type":"integer","minimum":1,"maximum":100},"express":{"type":"boolean"}}),
]


def _execute(name,args):
    spec=next((s for s in DEMO if s["name"]==name),None)
    if not spec:
        raise ValueError()
    _validate(spec["inputSchema"],args)
    if name=="freight_quote":
        return dict(currency="USD",total=(65 if args["express"] else 35)+args["units"]*12,
                    units=args["units"],express=args["express"])
    data={"SO-318":dict(destination="Atlas Museum",ordered=12,ready=8),
          "SO-412":dict(destination="Meridian Hotel 11",ordered=2,ready=2)}
    key=args["order"].strip().upper()
    return dict(order=key,found=key in data,**data.get(key,{}))


class Demo(BaseHTTPRequestHandler):
    """Loopback-only synthetic MCP service. There is no file, database or shell tool."""
    timeout=8

    def log_message(self,*args):
        pass

    def _send(self,status,data=None):
        body=json.dumps(data,allow_nan=False).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        if status==405:
            self.send_header("Allow","POST, DELETE")
        if getattr(self,"new",None):
            self.send_header("Mcp-Session-Id",self.new)
        self.end_headers()
        self.wfile.write(body)

    def _request(self):
        if self.path!="/mcp":
            return self._send(404)
        if ("Origin" in self.headers or self.headers.get_all("Host")!=["127.0.0.1:"+str(self.server.server_port)]
                or "Transfer-Encoding" in self.headers):
            return self._send(403)
        auth=self.headers.get_all("Authorization") or []
        if len(auth)!=1 or not hmac.compare_digest(auth[0].encode(),b"Bearer "+self.server.token.encode()):
            return self._send(401)
        if self.command=="GET":
            return self._send(405)
        sid=self.headers.get("Mcp-Session-Id","")
        if self.command=="DELETE":
            with self.server.lock:
                deleted=self.server.sessions.pop(sid,None)
            return self._send(204 if deleted else 404)
        lengths=self.headers.get_all("Content-Length") or []
        if len(lengths)!=1 or not lengths[0].isdigit():
            return self._send(400)
        n=int(lengths[0])
        if not 0<n<=16_384 or self.headers.get_content_type()!="application/json":
            return self._send(400)
        req=json.loads(self.rfile.read(n))
        key=req.get("id")
        if (req.get("jsonrpc")!="2.0" or (key is not None and type(key) not in (str,int))):
            return self._send(400)
        method=req.get("method")
        params=req.get("params",{})
        now=time.monotonic()
        if method=="initialize":
            if sid or key is None or not isinstance(params.get("clientInfo"),dict):
                return self._send(400)
            with self.server.lock:
                self.server.sessions={k:v for k,v in self.server.sessions.items() if v[0]>now}
                if len(self.server.sessions)>=128:
                    return self._send(429)
                self.new=secrets.token_urlsafe(32)
                self.server.sessions[self.new]=(now+90,False)
            result=dict(protocolVersion=VERSION,serverInfo=dict(name="calder-synthetic",version="1.0"),
                        capabilities=dict(tools={"listChanged":False}))
        else:
            if self.headers.get("MCP-Protocol-Version")!=VERSION:
                return self._send(400)
            with self.server.lock:
                expires,ok=self.server.sessions.get(sid,(0,False))
                if expires<=now:
                    return self._send(404)
                if method=="notifications/initialized" and key is None:
                    self.server.sessions[sid]=(expires,True)
                    return self._send(202)
            if not ok or key is None:
                return self._send(400)
            if method=="tools/list":
                result=dict(tools=DEMO)
            elif method=="tools/call":
                try:
                    data=_execute(params["name"],params.get("arguments",{}))
                    result=dict(structuredContent=data,content=[dict(type="text",text=json.dumps(data))])
                except (TypeError,ValueError,KeyError):
                    return self._send(200,dict(jsonrpc="2.0",id=key,error=dict(code=-32602,message="Invalid tool input")))
            else:
                return self._send(200,dict(jsonrpc="2.0",id=key,error=dict(code=-32601,message="Unknown method")))
        self._send(200,dict(jsonrpc="2.0",id=key,result=result))

    def handle_rpc(self):
        try:
            self._request()
        except (AttributeError,TypeError,ValueError,RecursionError,OverflowError):
            self._send(400)
        except OSError:
            return

    do_POST=do_DELETE=do_GET=handle_rpc


def demo_server(port):
    token=os.getenv("CALDER_MCP_TOKEN","")
    if not _TOKEN.fullmatch(token):
        raise ValueError("Set a random CALDER_MCP_TOKEN of 24 or more URL-safe characters.")
    server=ThreadingHTTPServer(("127.0.0.1",port),Demo)
    server.token=token
    server.sessions={}
    server.lock=Lock()
    return server


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Serve read-only synthetic MCP tools")
    parser.add_argument("--port",type=int,default=48920)
    with demo_server(parser.parse_args().port) as server:
        print(f"MCP sample at http://127.0.0.1:{server.server_port}/mcp",flush=True)
        server.serve_forever()
