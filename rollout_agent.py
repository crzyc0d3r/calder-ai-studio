"""Deterministic agent that can evaluate approved tools against copies, never commit them."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from secrets import token_hex
from bidforge import product as bid
from fieldsense import product as field
from invoiceiq import product as ap
from revenueguard import product as ar
from supplypilot import product as supply

RULES = {
    "attach": (bid, "RFP MAP PARTNER"), "award": (bid, "RFP PARTNER PRICE SCOPE"),
    "reserve": (supply, "RATE-7 SLA-18 INV-04"), "dispatch": (supply, "POD-3 INV-04"),
    "deliver11": (supply, "POD-3"), "deliver12": (supply, "POD-3"),
    "review": (supply, "CAP-5"), "authorize": (supply, "CAP-5"),
    "detour": (supply, "ALT-9 CAP-5 SLA-19"), "wait": (supply, "ALT-9 SLA-19"),
    "install": (field, "AS-11 SB-41A OP-09"), "measure": (field, "FT-2 OP-09"),
    "followup": (field, "FT-2 CAL"), "restock": (field, "CAL OP-09"),
    "train": (bid, "TRAIN"), "accept": (ar, "MSA"),
    "draft": (ar, "MSA FIN"), "approve": (ar, "MSA FIN"), "settle": (ar, "CASH"),
    "receipt": (ap, "PO REC"), "post": (ap, "PO AP ERP REC"),
}
ATTEST = {"attach", "award", "dispatch", "deliver11", "deliver12", "install", "measure",
          "train", "accept", "settle", "receipt", "restock", "followup"}
DECISIONS = ("propose", "approve_proposal", "reject_proposal")


def now():
    return datetime.now(timezone.utc).isoformat()


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_proposals (
        owner TEXT,scenario INTEGER,id TEXT,revision INTEGER,created TEXT,
        status TEXT,proposal TEXT,decision TEXT,PRIMARY KEY(owner,id))""")


def pending(db, owner, case, revision):
    row = db.execute("""SELECT proposal FROM hotel_proposals
        WHERE owner=? AND scenario=? AND revision=? AND status='pending'""", (owner, case, revision)).fetchone()
    return json.loads(row[0]) if row else None


def rank(controls, reports):
    chosen = [a for a in controls if a["action"] in RULES and not a["secondary"]]
    b, route, f, r, p = reports
    if not chosen:
        return None, ""
    stage = chosen[0]["action"]
    approvals = f'{b["reviewed"]} of {len(b["rows"])} bid responses are approved.'
    evidence = f'Visit {f["order"]} uses kit {f["sku"]}.'
    if f["latest"]:
        reading = f["latest"]
        evidence = f'The signed flow readings were {reading["left"]} and {reading["right"]} mL. {reading["reason"]}.'
    reasons = {
        "attach": f'{approvals} Coverage is missing at {b["sites"].count(None)} sites. Obtain a signed partner copy before award.',
        "award": f'{approvals} The partner agreement now covers both outstanding hotels.',
        "review": f'The recommended route exceeds the planner limit of ${route["limit"]}.',
        "authorize": "The route remains blocked until the supervisor confirms the current quote.",
        "dispatch": "Both stock units are reserved. Dispatch creates an in-transit position.",
        "deliver11": "The next stop is San Francisco. Delivery opens the matching field ticket.",
        "deliver12": "The next stop is Oakland. Confirm proof in the assigned route order.",
        "install": f'{evidence} Delivery proof is on file for the matching serial.',
        "measure": f'{evidence} The symptom alone cannot establish a passing result.',
        "train": f'{evidence} The contract requires attendance before handover.',
        "accept": f'{evidence} Training is recorded. Only customer acceptance permits billing.',
        "draft": f'The signed site has ${r["total"]/100:,.2f} of unbilled work after credits and previous charges.',
        "approve": f'The draft matches ${r["total"]/100:,.2f} in eligible fees. Check the signed work order before posting.',
        "settle": f'The open balance is ${(r["posted"]-r["paid"])/100:,.2f}. Receipt amounts cannot exceed it.',
        "receipt": f'{p["remaining"]} supplier units remain unmatched. Internal transfers cannot release the ${p["held"]/100:,.2f} hold.',
        "post": f'All {p["ordered"]} units match PO {p["po"]}. Unit price agrees and the quantity hold is zero.',
    }
    why = reasons.get(stage, chosen[0]["detail"])
    if route["incident"]:
        wait, detour = route["options"]
        why = (f'{route["issue"]}. Waiting costs ${wait["total"]} including late charges, '
               f'compared with ${detour["total"]} for diversion. Preserve completed deliveries.')
        if wait["total"] <= detour["total"]:
            chosen.insert(0, next(c for c in controls if c["action"] == "wait"))
    elif reports[2]["phase"] == "escalated":
        chosen.sort(key=lambda a:a["product"] != "fieldsense")
        why = "The signed flow result failed. Require a senior visit before training or billing."
    elif chosen and chosen[0]["action"] == "reserve":
        eligible = [q for q in route["quotes"] if q["eligible"]]
        why = "Compare on-time freight costs for both stops. " + ", ".join(
            f'{q["title"]} ${q["cost"]}' for q in eligible) + ". Reserve the cheapest eligible route."
    return (chosen[0] if chosen else None), why


def references(control, docs):
    key = control["action"]
    module, codes = RULES[key]
    records = {d["id"]: d for d in docs}
    ids = ["M24-"+control["product"].upper()]
    if control["product"] == "revenueguard" or key == "accept":
        ids += ["HOTEL11", "M24-FIELDSENSE", "GATES"]
    if control["product"] in ("invoiceiq", "supplypilot"):
        ids.append("LIMITS")
    records.update({d["id"]: d for d in module.DOCS})
    return [records[uid] for uid in dict.fromkeys(ids+codes.split())]


def typed(fields, values):
    if not isinstance(values, dict) or set(values) != {f["key"] for f in fields}:
        raise ValueError("Supply the required observations from the action form.")
    for f in fields:
        v = values[f["key"]]
        if f["type"] == "number":
            if type(v) is not int or not f["min"] <= v <= f["max"]:
                raise ValueError("Enter whole measurements within the specified range.")
        elif not isinstance(v, str) or not 1 <= len(v) <= 32:
            raise ValueError("Check the receipt reference or amount.")
    return [{"key":f["key"], "type":f["type"], "value":values[f["key"]]} for f in fields]


def plan(control, inputs, why, docs, state, reports, apply, summarize, report, actor):
    """Build a typed command with exact source text and a transaction-free rehearsal."""
    key = control["action"]
    args = typed(control["fields"], inputs)
    draft = deepcopy(state)
    before = summarize(state, reports)
    summary = apply(draft, reports, control, inputs, actor)
    after = summarize(draft, report(draft))
    refs = references(control, docs)
    _, tr, f, r, p = reports
    subject = {
        "bidforge": dict(rfp="24-07",clause=bid.COVERAGE),
        "supplypilot": dict(transfer="SJ-247",route=tr["recommended"] or state["transfer"]["route"],stop=tr["next"]),
        "fieldsense": dict(work_order=f["order"],serial=state["visit"]["serial"],kit=f["sku"]),
        "revenueguard": dict(work_order="WO-811",acceptance=state["acceptance"],eligible_cents=r["total"]),
        "invoiceiq": dict(purchase_order=p["po"],invoice=state["invoice"]["ref"],held_cents=p["held"]),
    }[control["product"]]
    return dict(tool=control["product"]+"."+key, subject=subject, action=key, inputs=inputs, arguments=args,
                role=control["role"], label=control["label"], rationale=why+" "+control["detail"],
                attestation=key in ATTEST, preview=summary,
                changes={k:[before[k],v] for k,v in after.items() if before[k]!=v},
                source_ids=[d["id"] for d in refs], sources=refs)


def gate(proposal, control, actor, role):
    if role not in ("admin", "reviewer"):
        return "Requires reviewer access."
    if actor and proposal["maker"] == actor:
        return "A different reviewer must decide on this proposal."
    if not control or control["action"] != proposal["command"]["action"]:
        return "The suggested action is no longer eligible."
    if control["role"] == "reviewer" and not control["allowed"]:
        return control["reason"]
    return ""


def inspect(db, owner, case, revision, role, actor, controls, reports):
    proposal = pending(db, owner, case, revision)
    candidate, reason = rank(controls, reports)
    return dict(pending=proposal, recent=history(db,owner,case)[:30], reason=reason,
                candidate=candidate, can_propose=bool(role in ("admin","operator") and candidate and not proposal),
                blocked=gate(proposal, candidate, actor, role) if proposal else "")


def history(db, owner, case):
    rows = db.execute("""SELECT status,proposal,decision FROM hotel_proposals
        WHERE owner=? AND scenario=? ORDER BY rowid DESC""", (owner, case))
    history = []
    for status, raw, decision in rows:
        p = json.loads(raw)
        history.append(dict(status=status, **p, decision=json.loads(decision) if decision else None))
    return history


def process(db, owner, case, revision, role, actor, action, data, controls, reports, prepare):
    p = pending(db, owner, case, revision)
    candidate, why = rank(controls, reports)
    if action == "propose":
        if p or role not in ("operator", "admin") or not candidate:
            raise ValueError("An operator can request one suggestion per active decision.")
        if set(data)-{"inputs"}:
            raise ValueError("Only observed inputs may be supplied. The agent selects the action.")
        command = prepare(candidate, data.get("inputs", {}), why, actor)
        payload = dict(id=token_hex(12), maker=actor or "Local operator", created=now(),
                       scenario=case, revision=revision, command=command)
        db.execute("INSERT INTO hotel_proposals VALUES(?,?,?,?,?,?,?,NULL)",
                   (owner,case,payload["id"],revision,payload["created"],"pending",json.dumps(payload)))
        return None
    if not p or data.get("id") != p["id"]:
        raise ValueError("This proposal expired or has already been decided.")
    error = gate(p, candidate, actor, role)
    if error:
        raise ValueError(error)
    approve = action == "approve_proposal"
    if set(data) != ({"id", "confirmed"} if approve else {"id", "reason"}):
        raise ValueError("Review the frozen proposal without changing its action or inputs.")
    reason = data.get("reason", "")
    if approve:
        if data["confirmed"] is not True:
            raise ValueError("Confirm the proposed action and supporting evidence.")
        maker = p["maker"] if actor else None
        if prepare(candidate, p["command"]["inputs"], why, maker) != p["command"]:
            raise ValueError("The evidence or command changed. Reject this proposal and request another.")
    elif not isinstance(reason, str) or not 3 <= len(reason.strip()) <= 240:
        raise ValueError("Give a reason of 3 to 240 characters for returning this proposal.")
    decision = dict(actor=actor or "Local operator", at=now(), reason=reason, role=role)
    db.execute("UPDATE hotel_proposals SET status=?, decision=? WHERE owner=? AND id=? AND status='pending'",
               ("approved" if approve else "rejected",json.dumps(decision),owner,p["id"]))
    return p if approve else None


def expire(db, owner, revision):
    db.execute("""UPDATE hotel_proposals SET status='superseded'
                  WHERE owner=? AND status='pending' AND revision<?""",(owner,revision))
