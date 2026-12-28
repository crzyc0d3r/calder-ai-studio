"""FieldSense service queue, shared depot inventory and field diagnostics."""

NAME = "FieldSense"

ASSETS = {
    "CC-07-1842": {"revision": "A", "warranty": "Standard coverage"},
    "CC-07-2271": {"revision": "B", "warranty": "Replacement coverage"},
}
PARTS = {
    "A": {"kit": "A", "sku": "VP-14", "fit": "14 mm inlet", "bulletin": "SB-41A"},
    "B": {"kit": "B", "sku": "VP-18", "fit": "18 mm inlet", "bulletin": "SB-41B"},
}
SLOTS = [
    {"id": "t1", "name": "Jo Reyes", "time": "09:00", "qualified": "A"},
    {"id": "t2", "name": "Noor Lee", "time": "11:30", "qualified": "AB"},
    {"id": "t3", "name": "Cam Park", "time": "14:00", "qualified": "B"},
]
DOCS = [
    {"id": "AS-07", "title": "Meridian Hotels • Site 07 register",
     "text": "Calder Coffee Alto 2 espresso machine. CC-07-1842 is the original revision A under standard coverage. The replacement CC-07-2271 is revision B under replacement coverage. A freshly scanned serial takes precedence over the ticket."},
    {"id": "M-08", "title": "Alto 2 service manual • p. 8",
     "text": "Ticket E14 flags low inlet flow on both group heads. The service bulletin lists an inlet valve kit for qualified technicians to inspect. A reported symptom alone cannot confirm valve failure."},
    {"id": "SB-41A", "title": "Service bulletin 41 • revision A, p. 2",
     "text": "Alto 2 revision A requires valve Kit A, part VP-14 with a 14 mm inlet. Kit B does not fit the original machine. Book a revision A technician."},
    {"id": "SB-41B", "title": "Service bulletin 41 • revision B, p. 3",
     "text": "Replacement Alto 2 revision B requires valve Kit B, part VP-18 with an 18 mm inlet. Kit A is incompatible. Source stock before confirming the visit. Book a revision B technician."},
    {"id": "OP-09", "title": "Dispatch policy • §9",
     "text": "Reserve one compatible kit and a qualified time slot together. Releasing a booking returns the kit to the depot. Technician sign-off requires a passing flow test and a service note. Escalate an unresolved fault instead of closing the ticket."},
]


SITES = {
    "07": {"place": "Lobby espresso bar", "order": "FS-0704", "priority": "Routine",
           "serials": ["CC-07-1842", "CC-07-2271"], "original": 0},
    "03": {"place": "Breakfast counter", "order": "FS-0318", "priority": "Urgent",
           "serials": ["CC-03-4312", "CC-03-9708"], "original": 1},
    "11": {"place": "Conference lounge", "order": "FS-1122", "priority": "Priority",
           "serials": ["CC-11-4715", "CC-11-9720"], "original": 0},
}
DOCS.extend([
    {"id": "AS-03", "title": "Site 03 • Breakfast counter register",
     "text": "The replacement at Hotel 03 is CC-03-9708, revision B. The original CC-03-4312 is revision A. The breakfast counter needs measured flow readings before sign-off."},
    {"id": "AS-11", "title": "Site 11 • Conference lounge register",
     "text": "Hotel 11 uses CC-11-4715, revision A. Its replacement CC-11-9720 is revision B. The conference lounge requires measured flow evidence."},
    {"id": "FT-2", "title": "Demo acceptance test • §2",
     "text": "For this simulation each group head must report 40 to 60 mL over ten seconds. Both readings must also agree within 8 mL. Use the latest run in the current visit. An unsuccessful sign-off requires senior review and measured evidence at the next visit."},
    {"id": "CAL", "title": "Shared dispatch calendar • §5",
     "text": "Jo Reyes covers revision A. Cam Park covers revision B. Noor Lee covers both and owns follow-up visits. Each appointment can serve one site. Failed visits consume the original slot and kit. Book a fresh kit and a senior appointment for the next service day."},
])


def _fresh(site):
    row = SITES[site]
    return {"serial": row["serials"][row["original"]], "requested": False,
            "booking": None, "outcome": None, "readings": [], "visits": []}


def initial():
    return {**_fresh("07"), "stock": {"A": 4, "B": 0}, "others": {}}


def _ticket(case):
    return {k: v for k, v in case.items() if k not in {"stock", "others"}}


def _cases(state):
    current = state["serial"][3:5]
    return {site: _ticket(state) if site == current else state.get("others", {}).get(site, _fresh(site))
            for site in SITES}


def _status(case, stock):
    site = case["serial"][3:5]
    kit = "AB"[SITES[site]["serials"].index(case["serial"])]
    if case["outcome"]:
        return "closed" if case["outcome"]["passed"] else "escalated"
    if case["booking"]:
        return "booked"
    if case["requested"]:
        return "ordered"
    return "ready" if stock[kit] else "short"


def _slots(cases, case, revision):
    past = case.get("visits", [])
    taken = {visit["booking"]["id"] for row in cases.values() for visit in row.get("visits", [])}
    taken.update(row["booking"]["id"] for row in cases.values() if row["booking"])
    day = 0 if not past else past[-1]["booking"].get("day", 0) + 1
    while True:
        result = []
        for slot in SLOTS:
            if revision not in slot["qualified"] or (past and slot["id"] != "t2"):
                continue
            key = slot["id"] if not day else f"{slot['id']}-{day}"
            if key not in taken:
                result.append(dict(slot, id=key, day=day))
        if result:
            return result
        day += 1


def report(state):
    site = state["serial"][3:5]
    sites = _cases(state)
    info = SITES[site]
    revision = "AB"[info["serials"].index(state["serial"])]
    asset = list(ASSETS.values())["AB".index(revision)]
    part = PARTS[revision]
    slots = _slots(sites, state, revision)
    queue = [{"site": key, "place": SITES[key]["place"], "priority": SITES[key]["priority"],
              "phase": _status(row, state["stock"]), "order": SITES[key]["order"],
              "booking": row["booking"], "serial": row["serial"]} for key, row in sites.items()]
    runs = state.get("readings", [])
    return {**asset, **part, "available": state["stock"][revision], "phase": _status(state, state["stock"]),
            "slots": slots, "fault": "E14", "site": "Meridian Hotel " + site, "site_id": site,
            "queue": queue, "order": info["order"], "place": info["place"],
            "alternate": info["serials"][int(revision == "A")],
            "required": site != "07" or bool(state.get("visits")), "latest": runs[-1] if runs else None}


def _reading(data):
    left, right = data.get("left"), data.get("right")
    if any(type(n) is not int or not 0 <= n <= 150 for n in (left, right)):
        raise ValueError("Use whole readings from 0 to 150 mL for both heads.")
    faults = []
    if min(left, right) < 40:
        faults.append("Low flow")
    if max(left, right) > 60:
        faults.append("High flow")
    if abs(left-right) > 8:
        faults.append("Uneven flow")
    return dict(left=left, right=right, passed=not faults, reason=", ".join(faults) or "Within range")


def act(state, action, data):
    order = report(state)
    phase, kit = order["phase"], order["kit"]
    site = order["site_id"]
    if action == "select":
        target = data.get("site")
        if not isinstance(target, str) or target not in SITES or target == site:
            raise ValueError("Choose another hotel in the service queue.")
        cases = _cases(state)
        active = cases.pop(target)
        stock = state["stock"]
        state.clear()
        state.update(active, stock=stock, others=cases)
        return f"Opened {SITES[target]['order']} for Hotel {target}."
    if action == "followup" and phase == "escalated":
        state.setdefault("visits", []).append({
            "serial": state["serial"], "outcome": state["outcome"],
            "booking": state["booking"], "readings": state.get("readings", [])})
        state.update(booking=None, outcome=None, readings=[])
        return f"Hotel {site} reopened for a senior visit with measured flow evidence."
    if phase in ("closed", "escalated"):
        raise ValueError("This visit already has a signed outcome.")
    if action == "scan" and phase in ("ready", "short"):
        serial = data.get("serial")
        if serial not in SITES[site]["serials"]:
            raise ValueError("Unknown serial. Confirm the site and read the nameplate again.")
        state["serial"] = serial
        return f"Verified {serial} against the site register. Select Kit {report(state)['kit']}."
    if action == "request" and phase == "short":
        state["requested"] = True
        return f"Hotel {site} requested one Kit {kit} from central stores."
    if action == "receive" and phase == "ordered":
        if data.get("sku") != order["sku"]:
            raise ValueError("This part does not match the transfer.")
        state["stock"][kit] += 1
        state["requested"] = False
        return f"Received one Kit {kit} at the shared service depot for Hotel {site}."
    if action == "dispatch" and phase == "ready":
        slot = next((s for s in order["slots"] if s["id"] == data.get("slot")), None)
        if not slot or data.get("serial") != state["serial"] or data.get("sku") != order["sku"]:
            raise ValueError("Review the serial, kit and technician together before booking.")
        state["stock"][kit] -= 1
        state["booking"] = dict(slot)
        return f"Hotel {site} reserved Kit {kit} for {slot['name']} at {slot['time']} on day {slot['day']+1}."
    if action == "cancel" and phase == "booked":
        if state.get("readings"):
            raise ValueError("This visit has test evidence. Sign the result before leaving.")
        state["booking"] = None
        state["stock"][kit] += 1
        return f"Hotel {site} released the technician and returned Kit {kit} to stock."
    if action == "measure" and phase == "booked":
        run = _reading(data)
        state.setdefault("readings", []).append(run)
        return f"Hotel {site} measured {run['left']} and {run['right']} mL. {run['reason']}."
    if action == "sign" and phase == "booked":
        note, passed = data.get("note"), data.get("passed")
        if not isinstance(note, str) or not 3 <= len(note.strip()) <= 300 or type(passed) is not bool:
            raise ValueError("Record a flow test result and a service note of 3 to 300 characters.")
        run = order["latest"]
        if not run and order["required"]:
            raise ValueError("This visit requires a two-head flow test.")
        if run and passed != run["passed"]:
            raise ValueError("The result must agree with the most recent measured flow.")
        tech = state["booking"]["name"]
        state["outcome"] = {"passed": passed, "note": note.strip(), "technician": tech}
        return f"{tech} signed the visit at Hotel {site}. " + ("Flow test passed. Case closed." if passed else "Flow test failed. Escalated for review.")
    raise ValueError("This step is unavailable. Review the latest work order.")


def insight(state, report):
    r = report
    run = r["latest"]
    booking = state["booking"]
    test = run["reason"] if run else ("Measured values required" if r["required"] else "Manual or measured")
    if not run and state["outcome"]:
        test = "Signed manual test"
    return [
        dict(name="Asset register", value=state["serial"], level="ok",
             detail=f"{r['site']} uses revision {r['revision']} under {r['warranty'].lower()}."),
        dict(name="Bulletin match", value="Kit "+r["kit"], level="ok",
             detail=f"{r['bulletin']} specifies {r['sku']} for a {r['fit']}."),
        dict(name="Depot", value=f"{r['available']} available", level="warn" if r["phase"] in ("ordered","short") else "ok",
             detail="A transfer still needs a matching receipt." if state["requested"] else "The same depot supplies all three hotels. Booking consumes one kit."),
        dict(name="Dispatch", value=booking["name"] if booking else f"{len(r['slots'])} eligible",
             detail="Senior technician required." if state.get("visits") else "Booked slots are excluded across hotels.",
             level="ok" if booking else "info"),
        dict(name="Acceptance", value=test, level=("ok" if run["passed"] else "warn") if run else "info",
             detail=f"{run['left']} / {run['right']} mL over ten seconds." if run else "Two heads must each deliver 40–60 mL with a difference no greater than 8 mL."),
        dict(name="Work order", value=r["phase"], level="warn" if r["phase"]=="escalated" else "ok" if r["phase"]=="closed" else "info",
             detail=f"{r['order']} has {len(state.get('visits', []))} archived visits plus the current record."),
    ]
