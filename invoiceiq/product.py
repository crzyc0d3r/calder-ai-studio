"""Match the vendor's invoice against the purchase order and delivery evidence."""
import re
from decimal import Decimal

NAME = "InvoiceIQ"
DOCS = [
    dict(id="PO",title="PO 507 · item 01",text="Bella Macchine will supply 12 Alto 2 espresso machines at $3,500 each to Calder Coffee. The total authorized purchase is $42,000."),
    dict(id="REC",title="Goods received · §2",text="Count only receipts from the supplier against the active purchase order. Internal stock transfers do not count as deliveries. Hold any invoiced quantity above the number received."),
    dict(id="AP",title="Accounts payable policy · §4",text="Match the vendor, unit price and quantity. A price variance has zero tolerance. Route discrepancies for correction. Reject duplicate invoices by vendor and reference before posting."),
    dict(id="ERP",title="Ledger procedure · p. 2",text="After review, record a debit to equipment and an equal credit to accounts payable. Posting is simulated. Payment requires an independent process.")
]


ORDERS = {
    "507": dict(model="Alto 2", item="espresso machines", ordered=12, rate=350000, accepted=10,
                number="884", invoiced=350000, receipt=201, doc="PO"),
    "508": dict(model="Prima 4", item="grinder sets", ordered=6, rate=90000, accepted=6,
                number="907", invoiced=95000, receipt=301, doc="PO508"),
    "509": dict(model="Banco", item="counter modules", ordered=16, rate=400000, accepted=12,
                number="961", invoiced=400000, receipt=401, doc="PO509"),
}
DOCS.extend([
    dict(id="PO508", title="PO 508 · item 01", text="Bella Macchine supplies six Prima 4 grinder sets at $900 each. The approved order totals $5,400. A $950 invoice rate exceeds the approved unit price by $50."),
    dict(id="PO509", title="PO 509 · item 01", text="Bella Macchine supplies sixteen Banco counter modules at $4,000 each. PO 509 authorizes $64,000 and requires controller approval."),
    dict(id="CM", title="Supplier credit memo · §6", text="A supplier credit memo can offset an overcharge only on a matching order quantity. Its amount must exactly cover the excess price across every billed unit. A new invoice revision supersedes the earlier credit."),
    dict(id="CTRL", title="Controller approval · §7", text="A credit memo or a net invoice of $50,000 or more requires controller clearance before final accounts payable approval. Reopening review, receiving stock or replacing the invoice cancels previous clearance."),
])


def _fresh(po):
    o = ORDERS[po]
    return dict(po=po, ref=o["number"], seen=[o["number"]], units=o["ordered"], price=o["invoiced"],
                received=o["accepted"], ledger=[], flag=False, credit=None, clearance=False,
                receipts=[], revisions=[])


def initial():
    return dict(_fresh("507"), others={})


def _all(state):
    key = state.get("po", "507")
    active = {k:v for k,v in state.items() if k!="others"}
    return {po: active if po==key else state.get("others", {}).get(po, _fresh(po)) for po in ORDERS}


def _review(case):
    po = case.get("po","507")
    o = ORDERS[po]
    n, p, count = case["units"], case["price"], case["received"]
    target, rate = o["ordered"], o["rate"]
    credit = (case.get("credit") or {}).get("amount",0)
    net_price = p - credit//n
    total = n*net_price
    matched = min(count,target,n)
    quantity_hold = (n-matched)*net_price
    price_hold = matched*max(net_price-rate,0)
    issues = []
    if n!=target:
        issues.append("Order quantity differs")
    if n>count:
        issues.append(f"{n-count} units awaiting receipt")
    if net_price!=rate:
        issues.append("Price differs from PO")
    if case["flag"]:
        issues.append("Under investigation")
    needs = bool(credit) or total>=5_000_000
    pending = needs and not issues and not case.get("clearance") and not case["ledger"]
    if pending:
        issues.append("Controller clearance required")
    receipts = case.get("receipts", [])
    if not receipts and count>o["accepted"]:
        receipts=[dict(id=f"GR-{o['receipt']+1}", qty=count-o["accepted"])]
    return dict(total=total,gross=n*p,held=total if case["flag"] else quantity_hold+price_hold,
                quantity_hold=quantity_hold,price_hold=price_hold,issues=issues,
                ready=not issues and not case["ledger"],posted=bool(case["ledger"]),
                po=po,model=o["model"],item=o["item"],ordered=target,rate=rate,po_doc=o["doc"],
                pending=pending,needs=needs,net_price=net_price,credit=credit,
                eligible=n*max(net_price-rate,0) if n==target else 0,
                receipts=[dict(id=f"GR-{o['receipt']}",qty=o["accepted"]),*receipts],
                remaining=target-count, next_receipt=f"GR-{o['receipt']+1+len(receipts)}")


def report(state):
    queue = []
    journals = []
    seen = []
    for po,case in _all(state).items():
        r = _review(case)
        seen += case["seen"]
        queue.append(dict(po=po,ref=case["ref"],model=r["model"],item=r["item"],held=r["held"],
                          quantity_mismatch=case["units"]!=r["ordered"],
                          ready=r["ready"],pending=r["pending"],posted=r["posted"],total=r["total"]))
        journals.extend(dict(row,po=po,ref=case["ref"]) for row in case["ledger"])
    return dict(_review(state), queue=queue, journals=journals, seen=seen,
                held_all=sum(row["held"] for row in queue), posted_all=sum(j["debit"] for j in journals))


def parse_invoice(text, po="507"):
    if not isinstance(text,str) or len(text)>30000:
        raise ValueError("Choose a shorter invoice.")
    fields={}
    for line in text.splitlines():
        name,sep,val=line.partition(":")
        if sep:
            key=name.strip().lower()
            if key in fields:
                raise ValueError("Check for duplicate fields.")
            fields[key]=val.strip()
    if fields.get("vendor","").lower()!="bella macchine" or fields.get("po")!=po:
        raise ValueError(f"The supplier and PO must match Bella Macchine and PO {po}.")
    ref=fields.get("invoice","")
    price=fields.get("unit price","").removeprefix("$")
    units=fields.get("quantity","")
    if not re.fullmatch(r"[0-9]{1,9}",ref) or not re.fullmatch(r"[1-9][0-9]{0,2}",units) or not re.fullmatch(r"(?:[0-9]{1,6}|[0-9]{1,3},[0-9]{3})(?:\.[0-9]{1,2})?",price):
        raise ValueError("Check the invoice number, whole-unit quantity and USD price.")
    cents=int(Decimal(price.replace(",",""))*100)
    if cents<1:
        raise ValueError("Price must be positive.")
    return dict(ref=str(int(ref)),price=cents,units=int(units))


def act(state,action,data):
    current = report(state)
    po = current["po"]
    if action=="select":
        key=data.get("po")
        if not isinstance(key,str) or key not in ORDERS or key==po:
            raise ValueError("Choose another order from the inbox.")
        rows=_all(state)
        new=rows.pop(key)
        state.clear()
        state.update(new,others=rows)
        return f"Opened PO {key} and invoice {state['ref']}."
    if state["ledger"]:
        raise ValueError("The ledger already contains an invoice for this order.")
    if action=="receipt" and current["remaining"]:
        qty=data.get("qty",current["remaining"])
        if type(qty) is not int or qty<1 or qty>current["remaining"]:
            raise ValueError("Confirm only the units on this delivery, up to the open quantity.")
        receipt=current["next_receipt"]
        state.setdefault("receipts",[]).append(dict(id=receipt,qty=qty))
        state["received"]+=qty
        state["clearance"]=False
        return f"PO {po} received {qty} units against {receipt}."
    if action=="flag":
        state.update(flag=not state["flag"],clearance=False)
        return f"PO {po} opened supplier review." if state["flag"] else f"PO {po} resolved supplier review."
    if action=="import":
        invoice=parse_invoice(data.get("text"),po)
        if invoice["ref"] in current["seen"]:
            raise ValueError("Duplicate invoice reference. Use a new revision number.")
        state.setdefault("revisions",[]).append({key:state.get(key) for key in ("ref","units","price","credit","clearance")})
        state["seen"].append(invoice["ref"])
        state.update(invoice,credit=None,clearance=False)
        return f"PO {po} now uses invoice {invoice['ref']}. Prior credits and approvals were archived."
    if action=="credit" and current["eligible"]:
        amount=data.get("amount")
        if type(amount) is not int or amount!=current["eligible"] or data.get("ref")!=state["ref"]:
            raise ValueError("The supplier credit must exactly match the invoice and price difference.")
        code="CM-"+state["ref"]
        state.update(credit=dict(id=code,amount=amount),clearance=False)
        return f"Applied {code} to PO {po} for ${amount/100:,.2f}."
    if action=="clear" and current["pending"]:
        state["clearance"]=True
        return f"Controller cleared PO {po}, invoice {state['ref']} for final AP review."
    if action=="post" and current["ready"]:
        amount=current["total"]
        state["ledger"]=[dict(account="Equipment",debit=amount,credit=0),
                         dict(account="Accounts payable",debit=0,credit=amount)]
        return f"Posted invoice {state['ref']} to sandbox journal JE-{po}."
    raise ValueError("Resolve all differences before approving the invoice.")


def insight(state,report):
    r=report
    def usd(cents):
        return f"${cents/100:,.2f}"
    return [
        dict(name="Match reference",value="PO "+r["po"],level="ok",
             detail=f"Invoice {state['ref']} belongs to Bella Macchine. Checked {len(r['seen'])} references across three orders."),
        dict(name="Verify quantity",value=f"{state['received']} / {r['ordered']} received",
             level="ok" if state["units"]==r["ordered"]==state["received"] else "warn",
             detail=f"{state['units']} billed. Quantity variance holds {usd(r['quantity_hold'])}."),
        dict(name="Reconcile price",value=usd(r["net_price"])+" per unit",
             level="ok" if r["net_price"]==r["rate"] else "warn",
             detail=f"PO rate {usd(r['rate'])}. Credit {usd(r['credit'])}. Price variance on accepted units {usd(r['price_hold'])}."),
        dict(name="Apply holds",value=usd(r["held"]),level="warn" if r["held"] else "ok",
             detail="Supplier investigation holds the entire net amount." if state["flag"] else "Quantity and price differences cover disjoint units."),
        dict(name="Controller review",value=("Cleared" if state.get("clearance") else "Required") if r["needs"] else "Exempt",
             level="warn" if r["pending"] else "info",
             detail="Credits and invoices of $50,000 or more require controller clearance before AP approval."),
        dict(name="Journal",value="JE-"+r["po"] if r["posted"] else "Ready" if r["ready"] else "Blocked",
             level="ok" if r["posted"] else "info" if r["ready"] else "warn",
             detail=". ".join(r["issues"]) or f"Matched net amount {usd(r['total'])}. Portfolio debit total {usd(r['posted_all'])}.")
    ]
