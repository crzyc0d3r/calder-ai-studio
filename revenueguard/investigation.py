"""Build a controller's recommendation from source records. No ledger writes."""
from collections import Counter, defaultdict
import re
import unicodedata

from chain import Tool
from .intake import parse_files


def _key(value):
    """Ignore case and common separator differences, never guess by similarity."""
    return re.sub(r"[\s_.-]+", "", unicodedata.normalize("NFKC", value or "").casefold())


def _usd(value):
    return f"${value // 100:,}.{value % 100:02}"


def _evidence(record):
    parts = [record["kind"].title(), record["order"], record["customer"], record["reference"]]
    if record["amount"] is not None:
        parts.append(_usd(record["amount"]))
    if record["accepted"] is not None:
        parts.append("Confirmed" if record["accepted"] else "Unconfirmed")
    return dict(source=record["source"], text=record.get("quote") or " · ".join(filter(None, parts)))


def _match(records):
    groups = defaultdict(list)
    terms = defaultdict(list)
    references = Counter()
    for item in records:
        key = _key(item["order"])
        customer = _key(item["customer"])
        if item["kind"] in ("invoice", "credit", "receipt"):
            ref = _key(item["reference"])
            if not ref or not isinstance(item["amount"], int) or item["amount"] <= 0:
                raise ValueError(f"Check the reference and positive amount in {item['source']}.")
            references[item["kind"], ref] += 1
        if key:
            groups[key].append(item)
        elif item["kind"] in ("contract", "concern") and customer:
            terms[customer].append(item)
        else:
            raise ValueError(f"Missing a usable order or customer in {item['source']}.")
    if not any(r["kind"] == "work" for r in records):
        raise ValueError("Include work orders and their acceptance status to investigate charges.")
    # Compare numeric components to catch padded identifiers, but never merge
    # two distinct source IDs or apply one order's invoice to the other.
    similar = defaultdict(list)
    for key, items in groups.items():
        shape = re.sub(r"[0-9]+", lambda m: str(int(m.group())), key)
        similar[shape].append((key, items[0]["order"]))
    ambiguous = {key: names for names in similar.values() if len(names) > 1 for key, _ in names}
    matched, used = [], set()
    links = 0
    for key, items in groups.items():
        customers = {_key(r["customer"]) for r in items if r["customer"]}
        applicable = [t for c in sorted(customers) for t in terms.get(c, ())]
        links += len(applicable)
        if links > 2000:
            raise ValueError("Too many overlapping customer terms. Split the evidence by agreement.")
        used.update(customers)
        problems = []
        if key in ambiguous:
            other = next(name for identifier, name in ambiguous[key] if identifier != key)
            problems.append(f"Check a possible match with {other}. Leading zeros differ.")
        if len(customers) > 1:
            problems.append("Customer names disagree for this order.")
        if not customers and terms:
            problems.append("A customer is required to match the agreement.")
        for item in items:
            if references[item["kind"], _key(item["reference"])] > 1:
                problems.append(f"Repeated {item['kind']} reference {item['reference']}.")
        matched.append(dict(records=items + applicable, problems=problems))
    warnings = [f"{term['source']} · No orders matched {term['customer']}."
                for c, group in terms.items() if c not in used for term in group]
    return dict(groups=matched, warnings=warnings)


def _reconcile(group):
    records, problems = group["records"], list(group["problems"])
    by_kind = defaultdict(list)
    for r in records:
        by_kind[r["kind"]].append(r)
    works = by_kind["work"]
    first = (works or records)[0]
    if len(works) != 1:
        problems.append("Conflicting or duplicate work orders." if works else "Missing work order.")
    if first["accepted"] is None and works:
        problems.append("Missing acceptance evidence.")
    rates = {r["amount"] for r in works + by_kind["contract"] if r["amount"] is not None}
    rate = next(iter(rates)) if len(rates) == 1 else None
    if rate is None or rate <= 0:
        problems.append("Rates disagree." if len(rates) > 1 else "Missing a positive rate.")
    if any(r["accepted"] is False for r in by_kind["contract"]):
        problems.append("Agreement has not been confirmed.")
    for kind in ("credit", "waiver"):
        if any(r["accepted"] is not True for r in by_kind[kind]):
            problems.append(f"Unconfirmed {kind}.")
    if len(by_kind["waiver"]) > 1:
        problems.append("Multiple waivers need verification.")
    if any(r["amount"] is not None and r["amount"] != rate for r in by_kind["waiver"]):
        problems.append("Partial or conflicting waiver amount.")
    if any(r["accepted"] is False for r in by_kind["invoice"] + by_kind["receipt"]):
        problems.append("Check the unconfirmed invoice or receipt.")
    for issue in by_kind["concern"]:
        problems.append("Check terms · " + issue["quote"])
    billed = sum(i["amount"] for i in by_kind["invoice"])
    credits = sum(i["amount"] for i in by_kind["credit"] if i["accepted"] is True)
    paid = sum(i["amount"] for i in by_kind["receipt"])
    waived = any(r["accepted"] is True for r in by_kind["waiver"])
    if paid > billed:
        problems.append("Receipts exceed the invoices on file.")
    if rate and billed + credits > rate:
        problems.append("Invoices and credits exceed the agreed rate.")
    if (waived or first["accepted"] is False) and (billed or credits):
        problems.append("Billing activity conflicts with the waiver or acceptance record.")
    amount = 0
    if problems:
        status, reason = "Review", " ".join(dict.fromkeys(problems))
    elif waived:
        status, reason = "Excluded", "Signed waiver removes the fee."
    elif first["accepted"] is False:
        status, reason = "Excluded", "Work has not been accepted."
    elif billed + credits == rate:
        status, reason = "Billed", "Invoices and approved credits cover the fee."
    else:
        amount = rate - billed - credits
        status = "Proposed"
        reason = (f"Accepted fee {_usd(rate)} less {_usd(billed)} invoiced "
                  f"and {_usd(credits)} credited.")
    return dict(order=first["order"], customer=first["customer"], rate=rate,
                billed=billed, credits=credits, paid=paid, amount=amount, status=status,
                reason=reason, evidence=[_evidence(r) for r in records])


def _challenge(rows, concerns):
    index = {_key(row["order"]): row for row in rows}
    for concern in concerns:
        row = index.get(_key(concern["order"]))
        if row is None:
            raise ValueError("The reviewer cited an unknown order. Check the source files.")
        row.update(status="Review", amount=0, reason=row["reason"] + " Reviewer · " + concern["reason"])
    return rows


def summarize(case):
    rows = case["rows"]
    case["total"] = sum(row["amount"] for row in rows if row["status"] == "Proposed")
    # Never include unverified amounts in the account-level balances.
    verified = [r for r in rows if r["status"] not in ("Review", "Dismissed")]
    case["billed"] = sum(r["billed"] for r in verified)
    case["paid"] = sum(r["paid"] for r in verified)
    case["open_amount"] = case["billed"] - case["paid"]
    case["can_approve"] = (case["status"] == "Draft" and case["total"] > 0
                          and not case["warnings"] and not any(r["status"] == "Review" for r in rows))
    return case


def decide(case, action, order, note):
    if case["status"] != "Draft":
        raise ValueError("Already approved. Start a new evidence revision to reopen the investigation.")
    if action == "approve":
        if not summarize(case)["can_approve"]:
            raise ValueError("Resolve outstanding questions and retain a positive proposal before approval.")
        case["status"] = "Approved"
    elif action in ("dismiss", "restore"):
        row = next((r for r in case["rows"] if r["order"] == order), None)
        if row is None:
            raise ValueError("Select an order in this investigation.")
        if action == "dismiss" and row["status"] in ("Review", "Proposed"):
            row["original"] = {k: row[k] for k in ("status", "amount", "reason")}
            row.update(status="Dismissed", amount=0, reason=note)
        elif action == "restore" and row["status"] == "Dismissed":
            row.update(row.pop("original"))
        else:
            raise ValueError("That decision is unavailable for this order.")
    else:
        raise ValueError("Unknown investigation decision.")
    return summarize(case)



def investigate(files, analyst=None):
    """Chain stages retain timings and tool names, never raw files or model prompts."""
    def intake(_, call):
        packet = call("Read files", lambda _: parse_files(files), {"count": len(files)})
        return dict(**packet, detail=f"{len(packet['records'])} records · {len(packet['documents'])} text sections")

    def extract(packet, call):
        records, documents = packet["records"], packet["documents"]
        if documents and analyst is None:
            raise ValueError("Choose a model to interpret documents, or upload only CSV and XLSX records.")
        facts = []
        warnings = []
        if documents:
            orders = [dict(order=r["order"], customer=r["customer"]) for r in records if r["kind"] == "work"]
            facts = call("Extract and verify citations", lambda _: analyst.extract(documents, orders),
                         dict(sections=len(documents), orders=len(orders)), kind="model")
            cited = {f["source"] for f in facts}
            warnings = [f"{doc['source']} · No verified terms. Check this source before approval."
                        for doc in documents if doc["source"] not in cited]
        return dict(records=records + facts, documents=documents, warnings=warnings,
                    detail=f"{len(facts)} cited facts extracted" if documents else "Structured evidence only")

    def match(packet, call):
        matches = call("Match orders and check references", _match, packet["records"])
        return dict(groups=matches["groups"], documents=packet["documents"],
                    warnings=packet["warnings"] + matches["warnings"],
                    detail=f"{len(matches['groups'])} distinct order references")

    def reconcile(packet, call):
        rows = call("Calculate residuals in cents", lambda groups: [_reconcile(g) for g in groups],
                    packet["groups"])
        count = sum(r["status"] == "Proposed" for r in rows)
        return dict(rows=rows, documents=packet["documents"], warnings=packet["warnings"],
                    detail=f"{count} potential corrections before review")

    def challenge(packet, call):
        rows = packet["rows"]
        # An order already on hold cannot be released by a model. Ask for a
        # second opinion only on the decisions the controller could accept.
        candidates = [row for row in rows if row["status"] != "Review"]
        method = "rules only"
        if analyst and candidates:
            concerns = call("Check for contradictory evidence",
                            lambda _: analyst.challenge(candidates, packet["documents"]),
                            dict(orders=len(candidates)), kind="model")
            _challenge(candidates, concerns)
            method = f"model checked {len(candidates)} decisions"
        elif analyst:
            method = "all orders already on hold · model review skipped"
        review = sum(r["status"] == "Review" for r in rows)
        return dict(rows=rows, warnings=packet["warnings"],
                    detail=f"{review} orders on hold · {method}")

    def controller(packet, call):
        priority = {"Review": 0, "Proposed": 1, "Billed": 2, "Excluded": 3}
        packet["rows"].sort(key=lambda r: (priority[r["status"]], -r["amount"], _key(r["order"])))
        case = call("Check approval requirements", summarize,
                    dict(rows=packet["rows"], warnings=packet["warnings"], status="Draft"))
        return dict(**case, detail=f"{_usd(case['total'])} proposed · human approval required")

    def stage(name, fn):
        return Tool(name, fn, with_calls=True)

    flow = (stage("Evidence intake", intake) | stage("Contract analyst", extract)
            | stage("Order matching", match) | stage("Reconciliation", reconcile)
            | stage("Independent checks", challenge) | stage("Controller review", controller))
    run = flow.invoke({})
    result = {k: v for k, v in run["result"].items() if k != "detail"}
    result["trace"] = [
        dict(name=s["name"], ms=s["ms"], detail=s["outputs"]["detail"],
             calls=[dict(name=c["name"], ms=c["ms"], kind=c["kind"]) for c in s["calls"]])
        for s in run["spans"]]
    return result
