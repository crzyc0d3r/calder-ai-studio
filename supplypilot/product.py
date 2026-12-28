"""Order recovery rules for Calder Coffee's Bay Area pilot."""

NAME = "SupplyPilot"
DOCS = [
    {"id": "SLA-18", "title": "Meridian delivery terms §2",
     "text": "Each of the twelve hotels needs one Calder espresso machine by 12:00 Pacific time. "
             "The delayed pair for hotels 11 and 12 arrives at 14:10. Accept only routes that reach both sites by noon."},
    {"id": "INV-04", "title": "Stock substitution policy §4",
     "text": "Transfer identical machines from San Jose only. Both units must be free when a planner "
             "approves. Reserve the pair together. If stock is committed elsewhere, escalate to the buyer."},
    {"id": "RATE-7", "title": "Bay Area freight rate sheet §7",
     "text": "Choose the cheapest route that meets the deadline. The Peninsula loop costs $185, "
             "East Bay express costs $275 and the consolidated run costs $95. Prices cover both stops."},
    {"id": "POD-3", "title": "Dispatch procedure §3",
     "text": "Dispatch a reserved van from San Jose. Confirm each delivery in route order, one unit per "
             "hotel. Record proof against the transfer and hotel ID to prevent a duplicate delivery."},
]

STOPS = {"H11": "San Francisco", "H12": "Oakland"}
DEADLINE = 12 * 60
QUOTES = (
    ("peninsula", "Peninsula loop", 185, ("H11", "H12"), (10 * 60 + 30, 11 * 60 + 20)),
    ("east", "East Bay express", 275, ("H12", "H11"), (9 * 60 + 55, 10 * 60 + 45)),
    ("shared", "Consolidated run", 95, ("H12", "H11"), (11 * 60 + 35, 13 * 60 + 5)),
)


AUTHORITY = 300
PROFILES = {
    "supplier": {"name": "Supplier delay", "detail": "Regular carrier rates and bridge access.", "shifts": {}},
    "closure": {"name": "US-101 closure", "detail": "Peninsula adds 75 min. Express adds 15 min and $55.",
                "shifts": {"peninsula": (75, 0, 0), "east": (15, 0, 55)}},
    "bridge": {"name": "Bridge works", "detail": "Crossing adds 60 min and $35 to all fares.",
               "shifts": {key: (0, 60, 35) for key, *_ in QUOTES}},
}
# Hold and detour durations and the one-time carrier surcharge per affected leg.
INCIDENTS = (
    {"peninsula": ("US-101 obstruction", "I-280", 90, 15, 70),
     "east": ("I-880 obstruction", "I-680", 100, 25, 80)},
    {key: ("Bay Bridge closure", "San Mateo Bridge", 95, 35, 125) for key in ("peninsula", "east")},
)
DOCS.extend([
    {"id": "SLA-19", "title": "Delay charges §3",
     "text": "For each hotel past noon, accrue $50 for each started 15-minute interval. Track projected charges "
             "separately until delivery. Apply extra dock dwell after the first stop only."},
    {"id": "CAP-5", "title": "Freight approval policy §5",
     "text": "Planner authority covers freight up to $300 including detour fees and traffic surcharges. "
             "For higher costs, review the route in the local supervisor queue before accepting it. "
             "Changes to stock or route conditions invalidate the approval."},
    {"id": "ALT-9", "title": "Road incident response §9",
     "text": "During an obstruction pause delivery confirmation. Compare waiting with paying for a diversion. "
             "Delay the remaining stops only. Preserve each completed delivery and its recorded charge."},
])


def initial():
    return {"free": 2, "stage": "plan", "route": None, "delivered": [], "escalated": False,
            "profile": "supplier", "dwell": 0, "permit": None, "incident": False, "events": []}


def _clock(minutes):
    return f"{minutes // 60:02}:{minutes % 60:02}"


def _stop(site, eta):
    late = max(0, eta - DEADLINE)
    return {"id": site, "city": STOPS[site], "eta": _clock(eta), "minute": eta,
            "slack": DEADLINE - eta, "penalty": 50 * ((late + 14) // 15)}


def _quote(state, key, title, base, order, times):
    profile = PROFILES[state.get("profile", "supplier")]
    road, bridge, surge = profile["shifts"].get(key, (0, 0, 0))
    stops = [_stop(order[0], times[0] + road),
             _stop(order[1], times[1] + road + bridge + state.get("dwell", 0))]
    late = stops[-1]["slack"] < 0
    return {"id": key, "title": title, "cost": base + surge, "base": base, "surge": surge,
            "eligible": not late and state["free"] >= len(order) and state["stage"] == "plan",
            "late": late, "eta": stops[-1]["eta"], "stops": stops,
            "penalty": sum(t["penalty"] for t in stops), "slack": stops[-1]["slack"]}


def _journey(quote, events):
    """Replay each decision only from the affected leg onward."""
    stops = []
    for index, stop in enumerate(quote["stops"]):
        offset = sum(item["minutes"] for item in events if item["leg"] <= index)
        stops.append(_stop(stop["id"], stop["minute"] + offset))
    charge = sum(item["fee"] for item in events)
    return {**quote, "stops": stops, "eta": stops[-1]["eta"], "slack": stops[-1]["slack"],
            "cost": quote["cost"] + charge, "penalty": sum(t["penalty"] for t in stops),
            "late": stops[-1]["slack"] < 0, "extras": charge}


def _options(quote, events, leg):
    issue, bypass, hold, diversion, fee = INCIDENTS[leg][quote["id"]]
    options = []
    for mode, title, minutes, surcharge in (("wait", "Wait for clearance", hold, 0),
                                            ("detour", bypass, diversion, fee)):
        change = {"leg": leg, "mode": mode, "title": title, "minutes": minutes, "fee": surcharge}
        outcome = _journey(quote, [*events, change])
        options.append({**change, "forecast": outcome, "total": outcome["cost"] + outcome["penalty"]})
    return issue, options


def report(state):
    planning = state["stage"] == "plan"
    quotes = sorted((_quote(state, *row) for row in QUOTES), key=lambda q: (q["late"], q["cost"], q["eta"]))
    booked = next((q for q in quotes if q["id"] == state["route"]), None)
    recommended = next((q["id"] for q in quotes if q["eligible"]), None)
    events = state.get("events", [])
    active = _journey(booked, events) if booked else None
    leg = len(state["delivered"])
    remaining = active["stops"][leg:] if active else []
    can_report = state["stage"] == "transit" and not any(e["leg"] == leg for e in events)
    issue, options = _options(booked, events, leg) if can_report else (None, [])
    incident = state.get("incident", False)
    # While the road is blocked, project the wait until a recovery is chosen.
    projected = options[0]["forecast"] if incident else active
    covered = 10 + sum(t["slack"] >= 0 for t in projected["stops"]) if projected else 10
    paid = sum(t["penalty"] for t in active["stops"][:leg]) if active else 0
    return {
        "quotes": quotes, "recommended": recommended, "active": active,
        "next": remaining[0]["id"] if remaining else None, "in_transfer": len(remaining),
        "covered": covered, "deadline": _clock(DEADLINE), "transfer": "SJ-247" if active else None,
        "freight": active["cost"] if active else 0, "limit": AUTHORITY, "permit": state.get("permit"),
        "profile": state.get("profile", "supplier"), "dwell": state.get("dwell", 0),
        "profiles": [{"id": key, "name": p["name"], "detail": p["detail"]} for key, p in PROFILES.items()],
        "events": events, "issue": issue, "incident": incident, "options": options if incident else [],
        "accrued": paid, "forecast": projected, "exposure": projected["penalty"] - paid if projected else 0,
        "preview": _dwell_preview(state) if planning else [],
    }


def _dwell_preview(state):
    """Supply the UI slider with server-computed alternatives without writing a checkpoint."""
    preview = []
    for minutes in range(0, 91, 5):
        sample = dict(state, dwell=minutes)
        quotes = [_quote(sample, *row) for row in QUOTES]
        preview.append({"minutes": minutes, "quotes": quotes,
                        "recommended": next((q["id"] for q in quotes if q["eligible"]), None)})
    return preview


def insight(state, report):
    rows = []

    def add(name, value, detail, level="info"):
        rows.append(dict(name=name, value=value, detail=detail, level=level))

    active = report["active"]
    quote = active or next((q for q in report["quotes"] if q["id"] == report["recommended"]), None)
    count = len(state["delivered"])
    add("Check depot stock", f"{report['in_transfer']} remaining" if active else f"{state['free']} free",
        f"Transfer SJ-247 has {count} confirmed stops." if active else "Hotels 11 and 12 each require one spare.",
        "ok" if active or state["free"] == 2 else "warn")
    profile = PROFILES[report["profile"]]
    add("Apply traffic and dwell", profile["name"], profile["detail"] + f" Dock dwell adds {report['dwell']} min.")
    if quote is None:
        add("Screen offers", "Booking paused", "No available stock." if not state["free"] else
            "Every carrier misses noon. Reduce dwell or change conditions.", "warn")
        add("Buyer review", "Queued" if state["escalated"] else "Action needed",
            "No machines have been reserved.", "info" if state["escalated"] else "warn")
        return rows
    final = report["forecast"] or quote
    add("Check arrival times", final["eta"] + " PT", f"{quote['title']} finishes {abs(final['slack'])} minutes "
        + ("after noon." if final["late"] else "before or at the deadline."), "warn" if final["late"] else "ok")
    permit = report["permit"]
    verdict = "Within limit" if quote["cost"] <= AUTHORITY else "Supervisor review required"
    if active and quote["cost"] > AUTHORITY:
        verdict = "Approved overage"
    if permit:
        verdict = "Supervisor approved" if permit["approved"] else "Awaiting approval"
    add("Check spending authority", f"${permit['cost'] if permit else quote['cost']}", verdict + ". Planner limit is $300.",
        "warn" if verdict in ("Supervisor review required", "Awaiting approval") else "ok")
    if report["incident"]:
        wait, detour = report["options"]
        add("Compare recovery costs", report["issue"],
            f"Waiting totals ${wait['total']}. {detour['title']} totals ${detour['total']} including projected charges.", "warn")
    add("Confirm deliveries", f"{count} of 2", f"${report['accrued']} accrued and ${report['exposure']} projected in delay charges.",
        "ok" if count == 2 else "info")
    return rows


def _approved(state, token, cost):
    return state.get("permit") == {"token": token, "cost": cost, "approved": True}


def act(state, action, data):
    if not isinstance(data, dict):
        raise ValueError("Expected an object with the action details.")
    stage = state["stage"]
    view = report(state)
    planning = stage == "plan"
    locked = data.get("transfer") == view["transfer"] and not planning
    if action == "conditions" and planning:
        profile, dwell = data.get("profile"), data.get("dwell")
        if not isinstance(profile, str) or profile not in PROFILES or type(dwell) is not int or dwell not in range(0, 91, 5):
            raise ValueError("Choose traffic conditions and 0–90 minutes of dwell in five-minute steps.")
        state.update(profile=profile, dwell=dwell, permit=None, escalated=False)
        return f"{PROFILES[profile]['name']} with {dwell} extra minutes at the first hotel. Offers rechecked."
    if action == "allocate" and planning and state["free"] == 2:
        state.update(free=0, permit=None, escalated=False)
        return "A competing order took both San Jose units."
    if action == "release" and planning and state["free"] == 0:
        state.update(free=2, escalated=False)
        return "The competing order released two units. Freight offers rechecked."
    if action == "escalate" and planning and not view["recommended"] and not state["escalated"]:
        state["escalated"] = True
        return "Added H11 and H12 to the local buyer queue."
    quote = next((q for q in view["quotes"] if q["id"] == data.get("route") and q["eligible"]), None)
    if action == "review" and not view["permit"]:
        if planning and quote:
            token, cost = quote["id"], quote["cost"]
        elif locked and view["incident"]:
            token, cost = "detour", view["options"][1]["forecast"]["cost"]
        else:
            raise ValueError("Select an eligible route or a pending diversion.")
        if cost <= AUTHORITY:
            raise ValueError("The current freight charge is within planner authority.")
        state["permit"] = {"token": token, "cost": cost, "approved": False}
        return f"Sent ${cost} freight to the local supervisor queue."
    if action == "authorize" and view["permit"] and not view["permit"]["approved"]:
        state["permit"]["approved"] = True
        return f"Supervisor simulation approved ${state['permit']['cost']} freight."
    if action == "reserve" and planning:
        if not quote:
            raise ValueError("Recheck stock and choose a route that arrives by noon.")
        if quote["cost"] > AUTHORITY and not _approved(state, quote["id"], quote["cost"]):
            raise ValueError("Obtain supervisor approval for the current freight quote.")
        state.update(stage="reserved", route=quote["id"], free=state["free"] - 2, permit=None)
        return f"SJ-247 reserved two machines on {quote['title']} for ${quote['cost']}."
    if action == "cancel" and stage == "reserved" and locked:
        state.update(stage="plan", route=None, free=state["free"] + 2, permit=None)
        return "Cancelled the reservation before departure. Both units are available."
    if action == "dispatch" and stage == "reserved" and locked:
        state["stage"] = "transit"
        return "SJ-247 left San Jose with both machines."
    if action == "incident" and locked and view["issue"] and not view["incident"]:
        state["incident"] = True
        return f"{view['issue']} reported. Delivery confirmations paused before {view['next']}."
    if action == "resolve" and locked and view["incident"]:
        option = next((o for o in view["options"] if o["mode"] == data.get("mode")), None)
        if not option:
            raise ValueError("Choose how to handle the road incident.")
        cost = option["forecast"]["cost"]
        if option["fee"] and cost > AUTHORITY and not _approved(state, "detour", cost):
            raise ValueError("The diversion needs supervisor approval.")
        event = {key: option[key] for key in ("leg", "mode", "title", "minutes", "fee")}
        state.update(incident=False, events=[*view["events"], event], permit=None)
        return f"{event['title']} adds {event['minutes']} min and ${event['fee']} before {view['next']}."
    if action == "deliver" and stage == "transit" and locked and not view["incident"]:
        stop = data.get("stop")
        if stop != view["next"]:
            raise ValueError("Confirm the next outstanding hotel on this route.")
        proof = view["active"]["stops"][len(state["delivered"])]
        state["delivered"].append(stop)
        if len(state["delivered"]) == len(STOPS):
            state["stage"] = "complete"
        return f"Delivered to {stop} at {proof['eta']} PT. Delay charge ${proof['penalty']}."
    raise ValueError("That action is unavailable at this stage. Check the current transfer.")
