"""Synthetic business adapters, durable outbox and an optional loopback replica."""
import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from secrets import token_hex
import sqlite3


SYNC_ACTIONS = ("sync", "pause_sync", "resume_sync")
NAMES = {"erp":"ERP", "crm":"CRM", "inventory":"Inventory", "accounting":"Accounting"}


def erp(event):
    """PO lines and supplier receipts never use an internal dispatch as delivery evidence."""
    m = event["metrics"]
    if event["action"] not in ("award", "receipt", "post"):
        return
    return dict(po="507", vendor_invoice="884", ordered=12, received=m["received"],
                hold_cents=m["hold"], status="Posted" if m["ap_posted"] else "Held" if m["hold"] else "Matched",
                receipt=event["data"].get("source", "GR-201" if event["action"] == "award" else ""))


def crm(event):
    m = event["metrics"]
    if event["action"] not in ("attach","award","return_bid","deliver11","install","measure","train",
                               "followup","accept","reject","draft","return_draft","approve","settle"):
        return
    return dict(account="Meridian Hotels",site=11,work_order="WO-811",activity=event["action"],
                visit=m["phase"],accepted=m["accepted"],billable_cents=m["billable"],
                receivable_cents=m["posted"]-m["paid"])


def inventory(event):
    m = event["metrics"]
    if event["action"] not in ("award","reserve","cancel","dispatch","deliver11","deliver12","receipt"):
        return
    # Reservation and dispatch changes are reported as deltas and positions.
    reserved = m.get("reserved", 2 if event["action"] == "reserve" else 0)
    transit = m.get("in_transit", max(0,2-len(m["deliveries"])) if event["action"] in ("dispatch","deliver11") else 0)
    free = 2-reserved-transit-len(m["deliveries"])
    return dict(transfer="SJ-247",available=free,reserved=reserved,in_transit=transit,
                delivered=m["deliveries"],supplier_received=m["received"])


def accounting(event):
    action, changes = event["action"], event["changes"]
    if action == "approve":
        debit, credit = "Accounts receivable", "Installation revenue"
        amount = changes["posted"][1]-changes["posted"][0]
    elif action == "settle":
        debit, credit = "Cash", "Accounts receivable"
        amount = changes["paid"][1]-changes["paid"][0]
    elif action == "post":
        debit, credit = "Equipment", "Accounts payable"
        amount = event["metrics"].get("vendor_total", 4200000)
    else:
        return
    if amount <= 0:
        raise ValueError("Expected a positive journal amount.")
    return dict(entry="JE-507" if action == "post" else "WO-811-"+str(event["revision"]),
                debit=debit, credit=credit, debit_cents=amount, credit_cents=amount)


ADAPTERS = {"erp":erp, "crm":crm, "inventory":inventory, "accounting":accounting}


def _sink(db):
    db.execute("""CREATE TABLE IF NOT EXISTS sandbox_books (
        scope TEXT,adapter TEXT,revision INTEGER,entry TEXT, PRIMARY KEY(scope,adapter,revision))""")


def setup(db):
    _sink(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_outbox (
        owner TEXT,scenario INTEGER,adapter TEXT,revision INTEGER,entry TEXT,
        attempts INTEGER DEFAULT 0, error TEXT DEFAULT '',
        PRIMARY KEY(owner,scenario,adapter,revision))""")
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_integration (
        owner TEXT,scenario INTEGER,adapter TEXT,paused INTEGER,scope TEXT,
        PRIMARY KEY(owner,scenario,adapter))""")


def port():
    value = os.environ.get("CALDER_SANDBOX_PORT", "")
    if not value:
        return 0
    if not value.isdecimal() or not 1024 <= int(value) <= 65535:
        raise ValueError("CALDER_SANDBOX_PORT must be a loopback port from 1024 to 65535.")
    return int(value)


def _destination(adapter):
    # A locally delivered row cannot stand in for confirmation from a new replica.
    target = port()
    return f"{adapter}@{target}" if target else adapter


def _config(db, owner, case, adapter):
    args = (owner,case,_destination(adapter))
    row = db.execute("SELECT scope,paused FROM hotel_integration WHERE owner=? AND scenario=? AND adapter=?",args).fetchone()
    if row is None:
        row = (token_hex(24),0)
        db.execute("INSERT INTO hotel_integration VALUES(?,?,?,0,?)", (*args,row[0]))
    return row


def enqueue(db, owner, event):
    for adapter, project in ADAPTERS.items():
        record = project(event)
        if not record:
            continue
        case, rev = event["scenario"], event["revision"]
        entry = dict(revision=rev, action=event["action"], at=event["at"], record=record)
        db.execute("""INSERT INTO hotel_outbox(owner,scenario,adapter,revision,entry) VALUES(?,?,?,?,?)
                      ON CONFLICT(owner,scenario,adapter,revision) DO UPDATE SET entry=excluded.entry
                      WHERE entry<>excluded.entry""",
                   (owner,case,adapter,rev,json.dumps(entry, sort_keys=True)))


def _apply(db, scope, adapter, entries):
    """Idempotent ledger writes. The outbox owns the authoritative value for each key."""
    if (adapter not in ADAPTERS or not isinstance(scope,str) or len(scope) != 48 or
            not isinstance(entries,list) or not 1 <= len(entries) <= 100):
        raise ValueError("Invalid sandbox batch.")
    for item in entries:
        record = item["record"]
        if type(item["revision"]) is not int or not isinstance(record,dict):
            raise ValueError("Invalid ledger record.")
        if adapter == "accounting" and (record["debit_cents"] <= 0 or record["debit_cents"] != record["credit_cents"]):
            raise ValueError("Unbalanced journal.")
        if adapter == "inventory" and (record["available"] + record["reserved"] +
                                       record["in_transit"] + len(record["delivered"]) != 2):
            raise ValueError("Transfer quantities do not reconcile.")
        db.execute("""INSERT INTO sandbox_books VALUES(?,?,?,?)
                      ON CONFLICT(scope,adapter,revision) DO UPDATE SET entry=excluded.entry
                      WHERE entry<>excluded.entry""", (scope,adapter,item["revision"],json.dumps(item,sort_keys=True)))
    return [json.loads(db.execute("SELECT entry FROM sandbox_books WHERE scope=? AND adapter=? AND revision=?",
                                (scope,adapter,item["revision"])).fetchone()[0]) for item in entries]


def _replicate(target, scope, adapter, entries):
    # Scope is an opaque random namespace. Operator names, case documents and prompts stay in Studio.
    with closing(HTTPConnection("127.0.0.1",target,timeout=2)) as conn:
        raw = json.dumps(dict(scope=scope,adapter=adapter,entries=entries)).encode()
        conn.request("POST","/sandbox/sync",raw,{"Content-Type":"application/json","X-Calder-Sandbox":"1"})
        response = conn.getresponse()
        if response.status != 200 or response.getheader("X-Calder-Sandbox") != "1":
            raise ValueError("Sandbox unavailable.")
        if json.loads(response.read(512001)) != entries:
            raise ValueError("Confirmation did not match the outbox.")


def _rows(db, owner, case, adapter, scope):
    return db.execute("""SELECT q.revision,q.entry,q.attempts,q.error,b.entry
        FROM hotel_outbox q LEFT JOIN sandbox_books b
        ON b.scope=? AND b.adapter=q.adapter AND b.revision=q.revision
        WHERE q.owner=? AND q.scenario=? AND q.adapter=? ORDER BY q.revision""",
        (scope,owner,case,adapter)).fetchall()


def synchronize(db, owner, case, *, explicit=False):
    target = port()
    for adapter in ADAPTERS:
        scope, paused = _config(db, owner, case, adapter)
        rows = _rows(db,owner,case,adapter,scope)
        pending = [json.loads(raw) for _,raw,_,err,book in rows if raw != book or err or (explicit and target)]
        if not pending:
            continue
        if target and not explicit and not paused:
            # Network sync runs only on a separate request after the originating transaction commits.
            continue
        for start in range(0,len(pending),100):
            batch = pending[start:start+100]
            error = ""
            if paused:
                error = "Delivery paused. Resume to retry this batch."
            else:
                if target:
                    try:
                        _replicate(target,scope,adapter,batch)
                    except (ValueError, OSError, HTTPException):
                        error = "Local replica did not confirm this batch. Check the service and retry."
                if not error:
                    _apply(db,scope,adapter,batch)
            db.executemany("""UPDATE hotel_outbox SET attempts=attempts+1,error=?
                              WHERE owner=? AND scenario=? AND adapter=? AND revision=?""",
                           [(error,owner,case,adapter,e["revision"]) for e in batch])
            if error:
                break


def change(db,owner,case,role,action,data):
    if action == "sync":
        if role not in ("operator","admin") or data:
            raise ValueError("An operator can reconcile this simulation.")
    else:
        if role != "admin" or set(data) != {"adapter"} or data["adapter"] not in tuple(ADAPTERS):
            raise ValueError("An administrator can pause or resume a registered adapter.")
        adapter = data["adapter"]
        _config(db,owner,case,adapter)
        db.execute("UPDATE hotel_integration SET paused=? WHERE owner=? AND scenario=? AND adapter=?",
                   (int(action=="pause_sync"),owner,case,_destination(adapter)))
        if action == "pause_sync":
            return
    synchronize(db,owner,case,explicit=True)


def _decoded(raw):
    try:
        return json.loads(raw)
    except (ValueError,TypeError):
        return {"record":{"error":"Unreadable entry. Reconcile to rebuild this record."}}


def inspect(db,owner,case,events):
    systems = []
    target = port()
    for adapter, project in ADAPTERS.items():
        scope, paused = _config(db, owner, case, adapter)
        rows = _rows(db,owner,case,adapter,scope)
        entries = []
        expected = {}
        for event in events:
            record = project(event)
            if record:
                expected[event["revision"]] = dict(revision=event["revision"], action=event["action"],
                                                   at=event["at"], record=record)
        seen = set()
        for rev, raw, attempts, error, book in rows:
            seen.add(rev)
            status = "failed" if error else "queued" if book is None else "drift" if raw != book else "synced"
            item = expected.get(rev)
            if item is None:
                continue
            if _decoded(raw) != item:
                status = "drift"
            entries.append(dict(**item,status=status,error=error,attempts=attempts,
                                observed=_decoded(book) if book and status=="drift" else None))
        issues = len(set(expected)-seen) + sum(e["status"]!="synced" for e in entries)
        systems.append(dict(id=adapter,name=NAMES[adapter],paused=bool(paused),expected=len(expected),
                            issues=issues,entries=entries))
    return dict(mode="Loopback replica" if target else "Local SQLite",systems=systems,
                issues=sum(system["issues"] for system in systems))


class Handler(BaseHTTPRequestHandler):
    """Only the sample ledger protocol is served, without general-purpose SQL or external calls."""
    timeout = 5

    def log_message(self,*args):
        pass

    def do_POST(self):
        if (self.path != "/sandbox/sync" or self.headers.get("X-Calder-Sandbox") != "1" or
                self.headers.get("Origin") or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or
                self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length","0"))
            if not 0 < size <= 512000:
                raise ValueError()
            body = json.loads(self.rfile.read(size))
            with closing(sqlite3.connect(self.server.database)) as db, db:
                _sink(db)
                output = _apply(db,body["scope"],body["adapter"],body["entries"])
            payload = json.dumps(output).encode()
        except (KeyError,TypeError,ValueError,OverflowError,sqlite3.Error,RecursionError):
            return self.send_error(422)
        self.send_response(200)
        self.send_header("X-Calder-Sandbox","1")
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def service(database, bind_port=0):
    server = ThreadingHTTPServer(("127.0.0.1",bind_port),Handler)
    server.database = database
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the local synthetic ledger replica.")
    parser.add_argument("--port",type=int,default=48852)
    parser.add_argument("--db",default="sandbox-books.sqlite3")
    args = parser.parse_args()
    with service(args.db,args.port) as httpd:
        print(f"Calder sandbox replica on 127.0.0.1:{httpd.server_port}",flush=True)
        httpd.serve_forever()
