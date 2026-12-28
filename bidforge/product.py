"""BidForge's review policy and export formats. No network calls."""

import csv
import io
import re
from datetime import datetime, timedelta

NAME = "BidForge"
DOCS = [
    {"id": "RFP", "title": "Meridian RFP §4.2, p. 8",
     "text": "On-site service is mandatory within four hours of a fault at each of the twelve hotels. Subcontracted sites require a signed agreement."},
    {"id": "MAP", "title": "Service map, p. 3",
     "text": "Calder Coffee field operations guarantees on-site attendance within four hours at hotels 01 through 10. Hotels 11 and 12 are outside the route."},
    {"id": "PARTNER", "title": "Partner agreement, p. 2",
     "text": "Northline Service will attend hotels 11 and 12 within four hours for the full contract term. Valid only when the signed copy is attached to this bid."},
    {"id": "SCOPE", "title": "Equipment schedule, p. 1",
     "text": "Calder Coffee will provide and install one commercial espresso machine at each of Meridian’s twelve hotels."},
    {"id": "PRICE", "title": "Rate sheet, p. 2",
     "text": "Standard installation is $1,200 per property. Each fee is itemized separately from equipment and ongoing service."},
    {"id": "TRAIN", "title": "Training plan, p. 5",
     "text": "A Calder trainer will provide a 60-minute hands-on session at each site before handover. Attendance is logged."},
    {"id": "OPS", "title": "Reporting standard, p. 4",
     "text": "Service operations issues a monthly log with ticket references, attendance times and resolutions for each hotel."},
]
SUPPLEMENT = {"id": "TRAIN90", "title": "Extended workshop order, p. 1",
              "text": "Calder trainers will hold a 90-minute workshop at each hotel before handover and record attendance."}
SOURCES = {doc["id"]: doc for doc in DOCS + [SUPPLEMENT]}
OWNERS = ["Maya Chen", "Nora Ellis", "Leo Parker", "Sam Rivera"]
COVERAGE = "4.2"
REQUIREMENTS = [
    ("2.1", "Equipment scope", 3, "The supplier shall install one commercial espresso machine at each of the twelve hotels.", "SCOPE", 0),
    ("3.1", "Installation fees", 6, "The response must separate installation charges from the equipment price.", "PRICE", 1),
    (COVERAGE, "Service coverage", 8, DOCS[0]["text"], "MAP", 2),
    ("4.3", "Staff training", 9, "The supplier must train each hotel’s staff before handover and record attendance.", "TRAIN", 3),
    ("5.1", "Service reports", 11, "The supplier shall report ticket details, attendance and resolutions by site each month.", "OPS", 2),
]


def initial():
    return {"partner": False, "rows": [
        {"id": key, "title": title, "source": f"RFP 24-07, p. {page}",
         "clause": clause, "refs": [ref], "owner": OWNERS[index],
         "answer": SOURCES[ref]["text"], "approved": key != COVERAGE}
        for key, title, page, clause, ref, index in REQUIREMENTS
    ], "export": None}


def coverage(partner):
    routes = {"MAP": range(1, 11)}
    if partner:
        routes["PARTNER"] = (11, 12)
    return [next((doc for doc, sites in routes.items() if hotel in sites), None)
            for hotel in range(1, 13)]


CLOCK = datetime(2026, 6, 8, 9)
DEFAULT_PLAN = {"elapsed": 0, "revision": "original", "extension": False, "workshop": False,
                "labor": 78, "freight": 150, "reserve": 1000, "ruling": None, "needs_lead": False}
LEADS = ["Avery Ross", "Drew Kim"]
TERMS = {"original": "Original RFP", "pending": "Conflicting dates",
         "adopted": "Bulletin 02", "clarified": "Clarification C-12"}


def evaluate(state, rows, sites, reviewed):
    """Score installation services only, using whole dollars and simulated Pacific time."""
    plan = {**DEFAULT_PLAN, **state.get("plan", {})}
    revision = plan["revision"]
    cutoff = 56 if revision in ("adopted", "pending") else 104
    if plan["extension"]:
        cutoff += 48
    remaining = cutoff - plan["elapsed"]
    owners = []
    for name in OWNERS:
        group = [r for r in rows if r["owner"] == name]
        open_rows = [r["id"] for r in group if not r["reviewed"]]
        owners.append(dict(name=name, count=len(group), pending=open_rows))
    runway = 4 + 2 * max(len(owner["pending"]) for owner in owners)
    revenue = 12 * 1200
    hours = 96 + (6 if revision == "adopted" else 0)
    costs = [("Crew", plan["labor"] * hours), ("Freight", 12 * plan["freight"]),
             ("Partner allowance", 440), ("Contingency", plan["reserve"])]
    spend = sum(cost for _, cost in costs)
    profit = revenue - spend
    scores = [
        ("Service reach", 35 * (12 - sites.count(None)) // 12, 35),
        ("Owner reviews", 25 * reviewed // len(rows), 25),
        ("Gross margin", min(25, max(0, 100 * profit // revenue)), 25),
        ("Time buffer", min(15, max(0, remaining - runway)), 15),
    ]
    score = sum(value for _, value, _ in scores)
    issues = []
    if remaining <= 0:
        issues.append("Submission window closed")
    elif remaining < runway:
        issues.append("Too little time to finish review and production")
    if revision == "pending":
        issues.append("Resolve conflicting terms in Bulletin 02")
    if revision == "adopted" and not plan["workshop"]:
        issues.append("Book 90-minute training at all sites")
    if sites.count(None):
        issues.append("Attach signed coverage for hotels 11 and 12")
    if profit * 100 < 12 * revenue:
        issues.append("Gross margin is below 12%")
    if reviewed != len(rows):
        issues.append(f"{len(rows) - reviewed} responses awaiting approval")
    if score < 80:
        issues.append("Weighted score is below 80")
    ruling = plan["ruling"]
    verdict = ruling["decision"] if ruling else None
    stop = verdict == "decline" or remaining <= 0 or profit * 100 < 12 * revenue
    recommendation = "No bid" if stop else "Hold" if issues else "Bid"
    ready = not issues and not stop and (not plan["needs_lead"] or verdict == "bid")
    def stamp(offset):
        return (CLOCK + timedelta(hours=offset)).strftime("%b %d, %H:%M")
    return {**plan, "version": TERMS[revision], "now": stamp(plan["elapsed"]),
            "due": stamp(cutoff), "remaining": remaining, "runway": runway, "leads": LEADS,
            "owners": owners, "score": score, "scores": scores, "issues": issues, "hours": hours,
            "revenue": revenue, "profit": profit, "costs": costs, "spend": spend,
            "recommendation": recommendation, "released": ready}


def insight(state, report):
    s = report["strategy"]
    pending = len(report["rows"]) - report["reviewed"]
    available = 12 - report["sites"].count(None)
    decision = next(iter(s["issues"]), "Lead review required.")
    if report["ready"]:
        decision = "Ready to export."
    elif s["ruling"] and s["ruling"]["decision"] == "decline":
        decision = "The lead declined this bid."
    def step(name, value, detail, ok):
        return {"name": name, "value": value, "detail": detail, "level": "ok" if ok else "warn"}
    return [
        step("Resolve terms", s["version"], f"Due {s['due']} PT. {s['remaining']} hours remain.",
             s["revision"] != "pending" and s["remaining"] >= s["runway"]),
        step("Verify service", f"{available}/12 hotels",
             "Northline covers hotels 11 and 12." if state["partner"] else "Two sites need a signed agreement.",
             available == 12),
        step("Check margin", f"{s['profit']/s['revenue']:.1%}",
             f"Projected cost USD {s['spend']:,} on USD {s['revenue']:,} in fees. Minimum margin is 12%.",
             100*s["profit"] >= 12*s["revenue"]),
        step("Review responses", f"{report['reviewed']}/{len(report['rows'])} approved",
             f"Allow {s['runway']} hours for parallel reviews and production.", pending == 0),
        step("Decide bid", f"{s['recommendation']} · {s['score']}/100", decision, report["ready"]),
    ]


def report(state):
    sites = coverage(state["partner"])
    plan = {**DEFAULT_PLAN, **state.get("plan", {})}
    rows = []
    for row in state["rows"]:
        gaps = sites.count(None) if row["id"] == COVERAGE else 0
        ready = not gaps and bool(row["answer"].strip()) and bool(row["refs"])
        if row["id"] == "4.3":
            ready = ready and plan["revision"] != "pending"
            if plan["revision"] == "adopted":
                ready = ready and plan["workshop"] and "TRAIN90" in row["refs"]
        rows.append({**row, "gaps": gaps, "ready": ready,
                     "reviewed": ready and row["approved"]})
    count = sum(row["reviewed"] for row in rows)
    strategy = evaluate(state, rows, sites, count)
    return {"rows": rows, "reviewed": count, "sites": sites, "owners": OWNERS,
            "ready": strategy["released"], "strategy": strategy,
            "supplements": [SUPPLEMENT] if plan["workshop"] else [],
            "options": [key for key in SOURCES if key != "RFP" and
                        (key != "TRAIN90" or plan["workshop"]) and
                        (key != "TRAIN" or plan["revision"] != "adopted") and
                        (key != "PARTNER" or state["partner"])]}


def mandatory(text):
    """Pick explicit obligation sentences from a text addendum, keeping source order."""
    if not isinstance(text, str) or len(text) > 200_000:
        raise ValueError("Use an addendum of at most 200,000 characters.")
    lines = re.split(r"(?:\r?\n)+|(?<=[.!?])\s+", text)
    candidates = list(dict.fromkeys(
        " ".join(s.split()) for s in lines if re.search(r"\b(must|shall|mandatory|required)\b", s, re.I)
    ))
    if not candidates:
        raise ValueError("No explicit obligations found. Use must, shall, mandatory or required.")
    if len(candidates) > 12 or any(len(c) > 900 for c in candidates):
        raise ValueError("Use up to 12 short obligations, each under 901 characters.")
    return candidates


def sheet_value(value):
    # Protect spreadsheet readers from user-supplied formulas and hidden control characters.
    value = " ".join(value.split())
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def export(rows, kind):
    if kind == "csv":
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(["Clause", "Source", "Requirement", "Owner", "Response", "Evidence", "Status"])
        for row in rows:
            refs = " | ".join(SOURCES[key]["title"] for key in row["refs"])
            writer.writerow(map(sheet_value, [row["id"], row["source"], row["clause"],
                                              row["owner"], row["answer"], refs, "Reviewed"]))
        return out.getvalue()
    if kind == "txt":
        lines = ["Calder Coffee  /  Meridian Hotels", "Reviewed response to RFP 24-07", ""]
        for row in rows:
            lines.extend([f"§{row['id']}  {row['title']}", row["source"], row["clause"],
                          "", row["answer"], ""])
            lines.extend(f"  [{key}] {SOURCES[key]['title']}" for key in row["refs"])
            lines.extend([f"  Reviewed for {row['owner']}", ""])
        return "\n".join(lines)
    raise ValueError("Choose the proposal or the compliance matrix.")


def invalidate(state):
    state["export"] = None
    if "plan" in state:
        state["plan"]["ruling"] = None


def strategy_action(state, action, data, view):
    """Apply a single reviewed change to the bid terms or commercial assumptions."""
    plan = {**DEFAULT_PLAN, **state.get("plan", {})}
    plan["needs_lead"] = True
    revision = plan["revision"]
    training = next(r for r in state["rows"] if r["id"] == "4.3")
    if action == "budget":
        for key, low, high in (("labor", 40, 180), ("freight", 50, 500), ("reserve", 0, 5000)):
            value = data.get(key)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"Choose a whole dollar {key} value from {low} to {high}.")
            plan[key] = value
        summary = f"Repriced crew at USD {plan['labor']}/h, freight at USD {plan['freight']}/site and reserve at USD {plan['reserve']}."
    elif action == "advance":
        hours = data.get("hours")
        if type(hours) is not int or hours not in (4, 12, 24, 48) or plan["elapsed"] + hours > 168:
            raise ValueError("Advance the sample clock by up to one week in total.")
        plan["elapsed"] += hours
        summary = f"Advanced the review clock by {hours} hours."
    elif action == "bulletin" and revision == "original":
        plan["revision"] = "pending"
        training["approved"] = False
        summary = "Registered Bulletin 02. Deadline and §4.3 conflict with the original RFP."
    elif action == "resolve" and revision == "pending":
        choice = data.get("choice")
        if choice not in ("adopted", "clarified"):
            raise ValueError("Choose the signed bulletin or a client clarification.")
        plan["revision"] = choice
        training["source"] = TERMS[choice] + ", p. 1"
        if choice == "adopted":
            training.update(clause="All twelve hotels must receive 90 minutes of staff training before handover. Attendance must be recorded.",
                            refs=[], answer="")
            for row in state["rows"]:
                if "TRAIN" in row["refs"]:
                    row["refs"].remove("TRAIN")
                    row["approved"] = False
        summary = f"Confirmed {TERMS[choice]}. The training owner must approve §4.3 again."
    elif action == "workshop" and revision == "adopted" and not plan["workshop"]:
        plan["workshop"] = True
        training.update(refs=["TRAIN90"], answer=SUPPLEMENT["text"], approved=False)
        summary = "Attached the extended workshop order for all twelve hotels."
    elif action == "extension" and revision == "adopted" and not plan["extension"]:
        plan["extension"] = True
        summary = "Recorded signed extension E-02. The client granted 48 additional hours."
    elif action == "ruling":
        lead, note, decision = data.get("lead"), data.get("note"), data.get("decision")
        if lead not in LEADS or decision not in ("bid", "decline"):
            raise ValueError("Select a valid committee lead and decision.")
        if not isinstance(note, str) or not 8 <= len(note.strip()) <= 500:
            raise ValueError("Record an assessment of 8–500 characters.")
        if decision == "bid" and view["issues"]:
            raise ValueError("Resolve all blockers before authorizing the bid.")
        plan["ruling"] = {"lead": lead, "decision": decision, "note": note.strip(),
                          "score": view["score"], "at": view["now"]}
        summary = f"{lead} " + ("authorized the bid." if decision == "bid" else "recorded a no-bid decision.")
    else:
        raise ValueError("That action is unavailable under the current terms.")
    if action != "ruling":
        plan["ruling"] = None
    state.update(plan=plan, export=None)
    return summary


def act(state, action, data):
    if not isinstance(data, dict):
        raise ValueError("Invalid request.")
    view = report(state)
    if action in ("budget", "advance", "bulletin", "resolve", "workshop", "extension", "ruling"):
        return strategy_action(state, action, data, view["strategy"])
    if action == "export":
        if not view["ready"]:
            raise ValueError("Clear all requirements and commercial checks before exporting.")
        kind = data.get("kind")
        state["export"] = {"kind": kind, "content": export(view["rows"], kind)}
        return "Exported reviewed " + ("proposal" if kind == "txt" else "compliance matrix")
    if action == "import":
        clauses = mandatory(data.get("text"))
        if any(r["id"].startswith("A") for r in state["rows"]):
            raise ValueError("This bid already has an addendum. Reset to start a new review.")
        for index, clause in enumerate(clauses, 1):
            state["rows"].append({
                "id": f"A{index}", "title": f"Addendum item {index}", "source": "Imported addendum",
                "clause": clause, "refs": [], "answer": "", "owner": OWNERS[0], "approved": False,
            })
        invalidate(state)
        return f"Added {len(clauses)} obligations for review"
    key = data.get("id")
    row = next((r for r in state["rows"] if r["id"] == key), None)
    current = next((r for r in view["rows"] if r["id"] == key), None)
    if not row:
        raise ValueError("Choose a valid requirement.")
    if action == "partner" and key == COVERAGE:
        signed = data.get("signed")
        if type(signed) is not bool or signed == state["partner"]:
            raise ValueError("Check the agreement status.")
        state["partner"] = signed
        row["refs"] = ["MAP", "PARTNER"] if signed else ["MAP"]
        row["answer"] = " ".join(SOURCES[ref]["text"].split(" Valid only")[0] for ref in row["refs"])
        if not signed:
            for other in state["rows"]:
                if "PARTNER" in other["refs"]:
                    other["refs"].remove("PARTNER")
                    other["approved"] = False
        summary = "Attached signed agreement" if signed else "Withdrew partner agreement"
    elif action == "save":
        text, owner = data.get("answer"), data.get("owner")
        if not isinstance(text, str) or not text.strip() or len(text) > 2500:
            raise ValueError("Enter a response of 1–2,500 characters.")
        if owner not in OWNERS:
            raise ValueError("Choose a reviewer.")
        if key.startswith("A"):
            if data.get("ref") not in view["options"]:
                raise ValueError("Choose evidence that supports this response.")
            row["refs"] = [data["ref"]]
        row.update(answer=text.strip(), owner=owner)
        summary = f"Saved response for {owner}"
    elif action == "assign" and data.get("owner") in OWNERS:
        row["owner"] = data["owner"]
        summary = f"Assigned review to {row['owner']}"
    elif action == "approve":
        if not current["ready"] or row["approved"]:
            raise ValueError("Resolve coverage, evidence and response gaps before approval.")
        summary = "Approved response"
    elif action == "reopen" and row["approved"]:
        summary = "Reopened review"
    else:
        raise ValueError("Check the action and reload this bid.")
    invalidate(state)
    row["approved"] = action == "approve"
    return f"§{key} • {summary}"
