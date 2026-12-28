"""Synthetic Meridian rollout. Product rules are shared, isolated demo state is not."""
from datetime import datetime, timezone
import json
import re

from bidforge import product as bid
from fieldsense import product as field
from invoiceiq import product as ap
from revenueguard import product as ar
from supplypilot import product as supply
import rollout_agent as agent
import rollout_sandboxes as books


APPS = {m.__name__.split(".")[0]: m.NAME for m in (bid, supply, field, ar, ap)}
ROLES = ("viewer", "operator", "reviewer", "admin")
TRIP = "SJ-247"


def _initial():
    visit = field.initial()
    field.act(visit, "select", {"site": "11"})
    # Scope this batch to WO-811. Never inherit the standalone demo's signed work.
    billing = ar.initial()
    order = next(row for row in billing["orders"] if row["site"] == 11)
    billing.update(orders=[dict(order, accepted=False)], invoices=[])
    return dict(bid=bid.initial(), transfer=supply.initial(), visit=visit,
                invoice=ap.initial(), billing=billing, makers={}, proofs={},
                training=None, acceptance=None, contract=None, attempts=0)


def _reports(s):
    return (bid.report(s["bid"]), supply.report(s["transfer"]), field.report(s["visit"]),
            ar.report(s["billing"]), ap.report(s["invoice"]))


def _money(cents):
    return "$" + (f"{cents/100:,.2f}" if cents % 100 else f"{cents//100:,}")


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_rollouts (
        owner TEXT PRIMARY KEY, revision INTEGER NOT NULL, scenario INTEGER NOT NULL, state TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_events (
        owner TEXT NOT NULL, revision INTEGER NOT NULL, scenario INTEGER NOT NULL,
        request_id TEXT NOT NULL, event TEXT NOT NULL,
        PRIMARY KEY(owner, revision), UNIQUE(owner,request_id))""")


def _events(db, owner, scenario):
    return [json.loads(row[0]) for row in db.execute(
        "SELECT event FROM hotel_events WHERE owner=? AND scenario=? ORDER BY revision", (owner, scenario))]


def _nodes(s, reports):
    b, tr, f, r, p = reports
    transfer = s["transfer"]
    case = s["visit"]
    signed = bool(s["acceptance"])
    complete = bool(r["posted"]) and r["paid"] == r["posted"]
    nodes = []

    def node(key, status, title, detail, records):
        nodes.append(dict(id=key, app=APPS[key], status=status, title=title, detail=detail, records=records))

    node("bidforge", "done" if s["contract"] else "review" if s["bid"]["partner"] else "active",
         "Award recorded" if s["contract"] else "Review coverage" if s["bid"]["partner"] else "Coverage gap",
         "Contract M-24 · 12 sites" if s["contract"] else
         "Northline agreement attached" if s["bid"]["partner"] else "Hotels 11 and 12 lack coverage",
         {"Response approvals": f'{b["reviewed"]} of {len(b["rows"])}',
          "Bid score": f'{b["strategy"]["score"]} / 100', "Service reach": f'{12-b["sites"].count(None)} of 12',
          "Partner": "Signed" if s["bid"]["partner"] else "Missing", "Fee per site": _money(s["billing"]["orders"][0]["rate"])})
    stage = transfer["stage"]
    permit = tr["permit"]
    route = tr["active"] or next(q for q in tr["quotes"] if q["id"] == tr["recommended"])
    title = {"plan": "Select freight", "reserved": "Ready to dispatch", "transit": f'Next stop {tr["next"]}',
             "complete": "Both delivered"}[stage]
    status = "done" if stage == "complete" else "active" if s["contract"] else "locked"
    if tr["incident"]:
        title, status = "Route blocked", "exception"
    if permit and not permit["approved"]:
        title, status = "Review freight", "review"
    node("supplypilot", status, title if s["contract"] else "Awaiting award",
         tr["issue"] if tr["incident"] else f'{route["title"]} · ${route["cost"]}',
         {"Route": route["title"], "Freight": f'${route["cost"]}', "Arrival (PT)": route["eta"],
          "Late fees": f'${tr["accrued"]}', "Projected fees": f'${tr["exposure"]}',
          "Proof of delivery": ", ".join(transfer["delivered"]) or "Pending"})
    phase = f["phase"]
    status = "active" if "H11" in s["proofs"] else "locked"
    title = {"ready": "Book installation", "booked": "Measure flow", "escalated": "Senior visit needed",
             "short": "Restock kit", "closed": "Record training"}[phase]
    if phase in ("ready", "short") and s["attempts"]:
        title, status = "Senior visit needed", "exception"
    if phase == "escalated":
        status = "exception"
    if s["training"]:
        status, title = ("done", "Site accepted") if signed else ("review", "Verify handover")
    reading = f["latest"]
    node("fieldsense", status, title if status != "locked" else "Waiting for H11",
         f'{case["serial"]} · Kit {f["kit"]}' if status != "locked" else "Requires delivery proof",
         {"Service order": f["order"], "Asset": case["serial"], "Kit": f["sku"],
          "Technician": (case["booking"] or {}).get("name", "Unassigned"),
          "Measured flow": f'{reading["left"]} / {reading["right"]} mL' if reading else "Pending",
          "Visits": s["attempts"], "Training": s["training"] or "Pending", "Acceptance": s["acceptance"] or "Pending"})
    balance = r["posted"] - r["paid"]
    stage = ("done", "Settled") if complete else ("active", "Collect balance") if r["posted"] else (
        "review", "Review correction") if s["billing"]["draft"] else ("active", "Draft correction") if signed else (
        "locked", "Awaiting signature")
    node("revenueguard", *stage, f'{_money(balance)} outstanding' if r["posted"] else
         f'{_money(r["total"])} eligible to bill', {"Work order": "WO-811",
         "Customer acceptance": s["acceptance"] or "Pending", "Billable": _money(r["total"]),
         "Posted": _money(r["posted"]), "Collected": _money(r["paid"]), "Balance": _money(balance)})
    node("invoiceiq", "done" if p["posted"] else "review" if p["ready"] else "active" if s["contract"] else "locked",
         "Journal posted" if p["posted"] else "Review vendor invoice" if p["ready"] else f'{_money(p["held"])} held',
         f'PO 507 · {s["invoice"]["received"]} of {p["ordered"]} units received',
         {"Vendor invoice": "884", "PO value": _money(p["total"]), "Quantity hold": _money(p["held"]),
          "Supplier receipts": ", ".join(rec["id"] for rec in p["receipts"]),
          "Journal": "JE-507" if p["posted"] else "Unposted"})
    return nodes


def _controls(s, reports, role, actor):
    """Use the same authority and eligibility checks for display and execution."""
    b, tr, f, r, p = reports
    controls = []
    product = "bidforge"

    def add(key, label, detail, *, review=None, fields=None, secondary=False):
        needed = "reviewer" if review else "operator"
        restricted = role not in ("admin", needed)
        own = bool(review and actor and actor in s["makers"].get(review, []))
        controls.append(dict(action=key, label=label, detail=detail, product=product, role=needed,
                             fields=fields or [], secondary=secondary, allowed=not (restricted or own),
                             reason="Another reviewer must sign this step." if own else
                             f"Requires {needed} access." if restricted else ""))

    if not s["contract"]:
        if not s["bid"]["partner"]:
            add("attach", "Attach signed agreement", "Northline covers hotels 11 and 12 within four hours under clause 4.2.")
        else:
            add("award", "Approve bid and record award",
                f'Approve clause 4.2, export the reviewed proposal and record the simulated award. Score {b["strategy"]["score"]}/100.',
                review="bid")
            add("return_bid", "Return for evidence", "Remove the attachment and reopen the coverage check.",
                review="bid", secondary=True)
        return controls
    product = "supplypilot"
    stage, permit = s["transfer"]["stage"], tr["permit"]

    def escalate(cost):
        if cost <= tr["limit"] or (permit and permit["approved"]):
            return False
        if permit:
            add("authorize", f"Approve ${cost} freight", "Review the exact quote above the $300 planner limit.", review="freight")
        else:
            add("review", f"Request ${cost} approval", "This quote exceeds the $300 freight limit. Route it to a reviewer.")
        return True

    if stage == "plan":
        quote = next(q for q in tr["quotes"] if q["id"] == tr["recommended"])
        if not escalate(quote["cost"]):
            add("reserve", f'Reserve {quote["title"]} · ${quote["cost"]}',
                f'Lowest eligible quote for two stock units. Last arrival {quote["eta"]} PT, before noon.')
        closure = tr["profile"] == "closure"
        add("traffic", "Clear closure" if closure else "Simulate US-101 closure",
            "Reprice routes and invalidate any freight approval.", secondary=True)
    elif stage == "reserved":
        add("dispatch", "Dispatch transfer SJ-247", "Move two machines from San Jose stock. Supplier receipts remain unchanged.")
        add("cancel", "Release stock", "Cancel the reservation and compare routes again.", secondary=True)
    elif stage == "transit":
        if tr["incident"]:
            wait, detour = tr["options"]
            if not escalate(detour["forecast"]["cost"]):
                add("detour", f'Divert via {detour["title"]}', f'Add {detour["minutes"]} minutes and ${detour["fee"]}. Freight plus projected late fees total ${detour["total"]}.')
            add("wait", "Wait for clearance",
                f'Add {wait["minutes"]} minutes. Freight plus projected late fees total ${wait["total"]}.', secondary=True)
        else:
            proof = tr["active"]["stops"][len(s["transfer"]["delivered"])]
            add("deliver"+tr["next"][1:], f'Confirm Hotel {tr["next"][1:]} delivery',
                f'{proof["city"]} · {proof["eta"]} PT. Save proof against {TRIP}. Late charge ${proof["penalty"]}.')
            if tr["issue"]:
                add("incident", "Report road incident", f'Simulate a {tr["issue"]} and compare recovery plans.', secondary=True)

    if "H11" in s["proofs"] and not s["acceptance"]:
        product = "fieldsense"
        phase = f["phase"]
        if phase in ("ready", "escalated") and f["available"]:
            retry = s["attempts"] > 0
            add("followup" if retry else "install",
                "Book senior follow-up" if retry else "Install and book test",
                f'Use {s["visit"]["serial"]} from the signed delivery and reserve one {f["sku"]}. Service days begin after delivery.')
        elif phase in ("escalated", "short"):
            add("restock", "Restock for follow-up", "Request and receive the matching part before the next senior visit.")
        elif phase == "booked":
            add("measure", "Sign measured result", "Each head must deliver 40–60 mL over 10 seconds, within 8 mL of the other. A failed result requires a new visit.",
                fields=[dict(key=k, label=label, type="number", min=0, max=150, value=v)
                        for k, label, v in (("left", "Left head · mL", 49), ("right", "Right head · mL", 51))])
        elif not s["training"]:
            add("train", "Record training attendance", "Log the 60-minute workshop required by the awarded bid before handover.")
        else:
            add("accept", "Verify signed acceptance", "Verify the simulated customer signature on WO-811 against measured results and training. Unlock one installation fee.", review="visit")
            add("reject", "Request another test", "Keep the failed handover in the record and require a senior visit.", review="visit", secondary=True)
    elif s["acceptance"]:
        product = "revenueguard"
        if s["billing"]["draft"]:
            add("approve", f'Approve and post {_money(r["total"])}', "Validate the proposal against customer acceptance. Post to the sandbox ledger.", review="draft")
            add("return_draft", "Send back proposal", "Revoke this draft. Preparing a replacement requires fresh review.", review="draft", secondary=True)
        elif r["total"]:
            add("draft", "Prepare correction", f'WO-811 has a customer signature and {_money(r["total"])} in unbilled installation work.')
        elif r["paid"] < r["posted"]:
            due = r["posted"] - r["paid"]
            add("settle", "Record customer receipt", "Apply a full or partial receipt to the posted correction. No payment leaves the sandbox.",
                fields=[dict(key="amount", label="Amount · USD", type="money", value=f"{due/100:.2f}", max=due/100)])
    product = "invoiceiq"
    if p["remaining"]:
        add("receipt", f'Receive supplier unit · {p["next_receipt"]}',
            "Record one physical delivery from Bella Macchine. Internal stock transfer SJ-247 never releases this hold.",
            fields=[dict(key="source", label="Supplier delivery reference", type="text", value=p["next_receipt"])])
    elif p["ready"]:
        add("post", f'Approve and post {_money(p["total"])}', "Check PO 507 against invoice 884 and all supplier receipts. Create equal debit and credit lines in JE-507.", review="receipt")
    if not controls:
        product = "bidforge"
        add("new", "Start another simulation", "Archive this timeline and begin a fresh synthetic rollout.", review="new")
    return controls


def _apply(s, reports, control, data, actor):
    """Project an authorized event into the five product states. Never trust posted totals."""
    key = control["action"]
    if sorted(data) != sorted(item["key"] for item in control["fields"]):
        raise ValueError("Use only the fields requested by the current step.")
    _, tr, f, r, p = reports
    transfer, visit, billing = s["transfer"], s["visit"], s["billing"]
    makers = s["makers"]
    if key == "attach":
        makers["bid"] = [actor]
        return bid.act(s["bid"], "partner", dict(id=bid.COVERAGE, signed=True))
    if key == "return_bid":
        return bid.act(s["bid"], "partner", dict(id=bid.COVERAGE, signed=False))
    if key == "award":
        bid.act(s["bid"], "approve", dict(id=bid.COVERAGE))
        bid.act(s["bid"], "export", dict(kind="txt"))
        decision = bid.report(s["bid"])
        rate = decision["strategy"]["revenue"] * 100 // len(decision["sites"])
        if not decision["ready"] or not all(decision["sites"]) or rate != billing["orders"][0]["rate"]:
            raise ValueError("The installation terms no longer agree with the service contract.")
        s["contract"] = dict(id="M-24", rate=rate, coverage=decision["sites"][10], scope=len(decision["sites"]))
        return f'Contract M-24 awarded for 12 sites at {_money(rate)} each. Released freight planning and PO 507.'
    if key == "traffic":
        return supply.act(transfer, "conditions", dict(profile="supplier" if tr["profile"] == "closure" else "closure", dwell=0))
    if key in ("review", "authorize", "reserve", "dispatch", "incident", "cancel"):
        if key == "review":
            makers["freight"] = [actor]
        return supply.act(transfer, key, dict(transfer=TRIP, route=tr["recommended"]))
    if key in ("detour", "wait"):
        return supply.act(transfer, "resolve", dict(transfer=TRIP, mode=key))
    if key in ("deliver11", "deliver12"):
        stop = "H"+key[-2:]
        proof = tr["active"]["stops"][len(transfer["delivered"])]
        result = supply.act(transfer, "deliver", dict(transfer=TRIP, stop=stop))
        s["proofs"][stop] = dict(proof, transfer=TRIP)
        if stop == "H11":
            serial = field.SITES["11"]["serials"][0]
            s["proofs"][stop]["serial"] = serial
            result += f' Linked {serial} to {f["order"]}.'
        return result
    if key in ("restock", "followup", "install"):
        serial = s["proofs"]["H11"]["serial"]
        if f["phase"] == "escalated":
            field.act(visit, "followup", {})
        if key == "restock":
            field.act(visit, "request", {})
            return field.act(visit, "receive", dict(sku=f["sku"]))
        field.act(visit, "scan", dict(serial=serial))
        assignment = field.report(visit)
        s["attempts"] += 1
        makers["visit"] = [actor]
        return field.act(visit, "dispatch", dict(slot=assignment["slots"][0]["id"], serial=serial, sku=assignment["sku"]))
    if key == "measure":
        result = field.act(visit, "measure", data)
        reading = visit["readings"][-1]
        makers["visit"].append(actor)
        note = f'{reading["left"]} and {reading["right"]} mL in 10 seconds. {reading["reason"]}.'
        return result + " " + field.act(visit, "sign", dict(passed=reading["passed"], note=note))
    if key == "train":
        makers["visit"].append(actor)
        s["training"] = f'TR-11-{s["attempts"]}'
        return f'{s["training"]} recorded 60 minutes of on-site training. Awaiting customer acceptance.'
    if key == "reject":
        # A customer may refuse a passing installation. Preserve the signed result.
        visit["visits"].append({k: visit[k] for k in ("serial", "outcome", "booking", "readings")})
        visit.update(booking=None, outcome=None, readings=[])
        s["training"] = None
        return "Handover returned. The original readings are retained. Schedule a senior visit."
    if key == "accept":
        if not (visit["outcome"]["passed"] and f["latest"]["passed"] and s["training"] and
                visit["serial"] == s["proofs"]["H11"]["serial"]):
            raise ValueError("Verify the signed visit, measured readings and workshop against the delivered asset.")
        s["acceptance"] = f'ACC-811-{s["attempts"]}'
        billing["orders"][0]["accepted"] = True
        return f'{s["acceptance"]} verified. WO-811 qualifies for one {_money(s["contract"]["rate"])} installation fee.'
    if key == "return_draft":
        billing["draft"] = None
        return "Correction returned without posting. Recheck the handover and prepare a fresh draft."
    if key in ("draft", "approve"):
        if not s["acceptance"] or r["total"] != s["contract"]["rate"]:
            raise ValueError("Check the correction against the accepted contract.")
        if key == "draft":
            makers["draft"] = [actor]
        return ar.act(billing, key, {})
    if key == "settle":
        ref = "RC-"+str(1+len(billing.get("receipts", [])))
        return ar.act(billing, key, dict(reference=ref, batch=billing["postings"][0]["ref"], amount=data["amount"]))
    if key == "receipt":
        if data["source"] != p["next_receipt"]:
            raise ValueError(f'Confirm supplier receipt {p["next_receipt"]} for PO 507. An internal transfer cannot release this hold.')
        makers.setdefault("receipt", []).append(actor)
        return ap.act(s["invoice"], key, dict(qty=1))
    if key == "post":
        return ap.act(s["invoice"], key, {})
    raise ValueError("Unknown rollout action.")


def _summary(s, reports):
    _, tr, f, r, p = reports
    return dict(hold=p["held"], received=s["invoice"]["received"], ap_posted=p["posted"],
                billable=r["total"], posted=r["posted"], paid=r["paid"], accepted=bool(s["acceptance"]),
                deliveries=s["transfer"]["delivered"][:], phase=f["phase"], incident=tr["incident"],
                freight=tr["freight"] * 100, delay=tr["accrued"] * 100, vendor_total=p["total"],
                reserved=2 if s["transfer"]["stage"]=="reserved" else 0,
                in_transit=tr["in_transfer"] if s["transfer"]["stage"]=="transit" else 0)


def _snapshot(s, nodes, metrics):
    """Small current-state sources for retrieval, excluding identities and stale events."""
    amount = _money(s["billing"]["orders"][0]["rate"])
    if not s["acceptance"]:
        facts = f"Hotel 11 cannot be billed for installation. Customer acceptance for WO-811 is missing. The fee is {amount}."
    elif metrics["posted"]:
        facts = f'Hotel 11 was billed {_money(metrics["posted"])}. Customer receipts total {_money(metrics["paid"])}. No second charge is due.'
    else:
        facts = f'Hotel 11 can be billed {_money(metrics["billable"])} for installation. Customer acceptance {s["acceptance"]} is on file.'
    facts += f' PO 507 has a separate {_money(metrics["hold"])} supplier hold.'
    docs = [dict(id="HOTEL11", title="Hotel 11 · Installation decision", text=facts)]
    for node in nodes:
        details = " ".join(f"{k} is {v}." for k, v in node["records"].items())
        docs.append(dict(id="M24-"+node["id"].upper(), title=node["app"]+" · Hotel 11 rollout",
                         text=f'{node["app"]} reports {node["title"]}. {node["detail"]}. {details}'))
    docs.extend([
        dict(id="GATES", title="Installation procedure", text="Hotel 11 requires delivery proof, a signed two-head flow test, a 60-minute training log and customer acceptance before billing. A repair sign-off alone is insufficient."),
        dict(id="LIMITS", title="Financial controls", text="The installation fee can be posted once against WO-811. Internal transfer SJ-247 does not count as a supplier receipt for PO 507. A supervisor must approve freight over $300.")])
    checks = [dict(name=n["app"], value=n["title"], level="ok" if n["status"] == "done" else
                   "warn" if n["status"] in ("exception", "review", "locked") else "info", detail=n["detail"]) for n in nodes]
    return dict(facts=facts, docs=docs, checks=checks)


def _commit(db, owner, case, s, rev, role, actor, key, action, data, approved):
    reports = _reports(s)
    operator, operative_role = actor, role
    if approved and approved["command"]["role"] == "operator":
        # An authenticated reviewer releases the exact command submitted by the operator.
        operator = approved["maker"] if actor else None
        operative_role = "operator"
    control = next((c for c in _controls(s, reports, operative_role, operator) if c["action"] == action), None)
    if not control:
        raise ValueError("This step is blocked. Review the active evidence and approvals.")
    if not control["allowed"]:
        raise ValueError(control["reason"])
    before = _summary(s, reports)
    if action == "new":
        if data:
            raise ValueError("A new simulation starts with the standard sample.")
        if books.inspect(db,owner,case,_events(db,owner,case))["issues"]:
            raise ValueError("Reconcile all four sandboxes before archiving.")
        case += 1
        s = _initial()
        summary = "Started a fresh simulation with the original synthetic records."
    else:
        summary = _apply(s,reports,control,data,operator)
    after = _summary(s,_reports(s))
    rev += 1
    event = dict(revision=rev, scenario=case, request_id=key, action=action, product=control["product"],
                 actor=actor or "Local operator", role=role, authority=control["role"],
                 at=datetime.now(timezone.utc).isoformat(), summary=summary,
                 detail=control["detail"], data=data, metrics=after,
                 changes={k: [before[k], v] for k, v in after.items() if before[k] != v})
    if approved:
        event["agent"] = dict(id=approved["id"], maker=approved["maker"], revision=approved["revision"],
                              tool=approved["command"]["tool"], source_ids=approved["command"]["source_ids"])
    db.execute("INSERT INTO hotel_events VALUES(?,?,?,?,?)", (owner,rev,case,key,json.dumps(event)))
    db.execute("""INSERT INTO hotel_rollouts VALUES(?,?,?,?) ON CONFLICT(owner) DO UPDATE SET
                  revision=excluded.revision, scenario=excluded.scenario, state=excluded.state""",
               (owner,rev,case,json.dumps(s)))
    agent.expire(db,owner,rev)
    books.enqueue(db,owner,event)
    books.synchronize(db,owner,case)
    return rev,case,s


def handle(db, owner, body, role="admin", *, actor=None):
    """Run inside the caller's transaction. The trusted host supplies scope, actor and role."""
    if not isinstance(owner, str) or not owner or role not in ROLES or not isinstance(body, dict):
        raise ValueError("Choose a valid rollout workspace and role.")
    if actor is not None and (not isinstance(actor, str) or not actor.strip()):
        raise ValueError("Identify the current operator.")
    _schema(db)
    agent.setup(db)
    books.setup(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hotel_requests (
        owner TEXT,request_id TEXT,scenario INTEGER,revision INTEGER,at TEXT,request TEXT,
        PRIMARY KEY(owner,request_id))""")
    row = db.execute("SELECT revision,scenario,state FROM hotel_rollouts WHERE owner=?", (owner,)).fetchone()
    rev, case, s = (row[0], row[1], json.loads(row[2])) if row else (0, 1, _initial())
    action = body.get("action", "state")
    replayed = None
    if action == "history":
        which = body.get("scenario")
        if type(which) is not int or not 1 <= which <= case:
            raise ValueError("Select a rollout in this workspace.")
        return dict(scenario=which, events=_events(db,owner,which),
                    decisions=agent.history(db,owner,which), integrations=books.inspect(db,owner,which,_events(db,owner,which)))
    if action != "state":
        key = body.get("request_id")
        data = body.get("data", {})
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,100}", key):
            raise ValueError("Supply a unique request ID.")
        if not isinstance(action, str) or not isinstance(data, dict) or type(body.get("revision")) is not int:
            raise ValueError("Supply the action, data and current revision.")
        if role == "viewer":
            raise ValueError("Viewers cannot change a rollout.")
        request = dict(action=action, data=data, actor=actor or "Local operator", revision=body["revision"])
        canonical = json.dumps(request, sort_keys=True, allow_nan=False)
        previous = db.execute("SELECT revision,request FROM hotel_requests WHERE owner=? AND request_id=?", (owner,key)).fetchone()
        if not previous:
            legacy = db.execute("SELECT event FROM hotel_events WHERE owner=? AND request_id=?", (owner,key)).fetchone()
            if legacy:
                old = json.loads(legacy[0])
                previous = (old["revision"],json.dumps(dict(action=old["action"],data=old["data"],actor=old["actor"],
                                                            revision=old["revision"]-1), sort_keys=True))
        if previous:
            if previous[1] != canonical:
                raise ValueError("This request ID already identifies a different operation.")
            replayed = previous[0]
        else:
            if rev != body["revision"]:
                raise ValueError("This rollout changed in another tab. Refresh before continuing.")
            approved = None
            execute = action not in agent.DECISIONS + books.SYNC_ACTIONS
            if action in agent.DECISIONS:
                reports = _reports(s)
                controls = _controls(s,reports,role,actor)
                docs = _snapshot(s,_nodes(s,reports),_summary(s,reports))["docs"]

                def prepare(control, inputs, why, maker):
                    return agent.plan(control,inputs,why,docs,s,reports,_apply,_summary,_reports,maker)

                approved = agent.process(db,owner,case,rev,role,actor,action,data,controls,reports,prepare)
                if approved:
                    execute = True
                    action, data = approved["command"]["action"], approved["command"]["inputs"]
            elif action in books.SYNC_ACTIONS:
                # Recover old snapshots and rebuild any missing outbox entries from authoritative events.
                for event in _events(db,owner,case):
                    books.enqueue(db,owner,event)
                books.change(db,owner,case,role,action,data)
            if execute:
                rev,case,s = _commit(db,owner,case,s,rev,role,actor,key,action,data,approved)
            db.execute("INSERT INTO hotel_requests VALUES(?,?,?,?,?,?)",
                       (owner,key,case,rev,agent.now(),canonical))
    reports = _reports(s)
    nodes = _nodes(s, reports)
    metrics = _summary(s, reports)
    actions = _controls(s, reports, role, actor)
    events = _events(db, owner, case)
    return dict(revision=rev, scenario=case, role=role, actor=actor or "Local operator",
                replayed=replayed, actions=actions, events=events, nodes=nodes, metrics=metrics,
                status="complete" if all(node["status"] == "done" for node in nodes) else "open",
                proposal=s["billing"]["draft"], journal=s["invoice"]["ledger"], proofs=s["proofs"],
                receipts=s["billing"].get("receipts", []), contract=s["contract"],
                agent=agent.inspect(db,owner,case,rev,role,actor,actions,reports),
                integrations=books.inspect(db,owner,case,events),
                **_snapshot(s, nodes, metrics))
