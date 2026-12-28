"""Reconcile signed work against customer invoices, credits and site-specific terms."""
import sqlite3
import csv
import io
import re
from decimal import Decimal

NAME = "RevenueGuard"
DOCS = [
    dict(id="MSA",title="Service agreement §3 · p. 7",text="Calder Coffee may bill Meridian Hotels $1,200 per installation after site acceptance. Match the signed work order and hotel number to the customer invoice. Equipment has a separate price."),
    dict(id="W12",title="Waiver W-12 · p. 1",text="The installation fee at Hotel 12 is waived only when the countersigned amendment is on file. There is no change to other properties."),
    dict(id="FIN",title="Finance review §6 · p. 18",text="Subtract invoices already issued. Apply approved credits to the remaining balance. Exclude dismissed items. A reviewer approves a billing correction only once and records the reference in the customer subledger."),
    dict(id="ACCEPT",title="Acceptance register · p. 2",text="All twelve installations have signed handover records. Work orders WO-801 through WO-812 map to Meridian properties 01 through 12.")
]
SITES = ["Palo Alto","Berkeley","San Mateo","Sausalito","San Rafael","San Jose","Fremont","Santa Clara","Redwood City","Sunnyvale","San Francisco","Oakland"]
DOCS.extend([
    dict(id="RC-1",title="Controllership · §8",text="An imported credit or retracted acceptance requires a controller review before a new billing proposal can post. Reconcile supporting evidence first. A revised import voids the controller decision."),
    dict(id="CASH",title="Collections · §3",text="Record receipts against the correction reference. Partial settlement is allowed. A receipt cannot exceed the open amount. Use a unique receipt reference to prevent a second application.")
])


def initial():
    return dict(waiver=False, dismissed=[], draft=None, postings=[], credits={},
                orders=[dict(site=i,city=city,work=f"WO-{800+i}",rate=120000,accepted=True)
                        for i,city in enumerate(SITES,1)],
                invoices=[dict(site=i,ref=f"INV-{560+i}",cents=120000) for i in (1,3,5,8)])


def report(state):
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE lines(site INTEGER, cents INTEGER, ref TEXT)")
        conn.executemany("INSERT INTO lines VALUES(:site,:cents,:ref)", state["invoices"]+state["postings"])
        billed = {site:(amount,refs) for site,amount,refs in conn.execute(
            "SELECT site,sum(cents),group_concat(ref,', ') FROM lines GROUP BY site")}
    conn.close()
    rows = []
    for work in state["orders"]:
        site = work["site"]
        amount,ref = billed.get(site,(0,None))
        credit = state["credits"].get(str(site),0)
        due = max(0,work["rate"]-amount-credit)
        if not work["accepted"]:
            status = "Unsigned"
        elif state["waiver"] and site==12:
            status = "Waived"
        elif not due and not amount and credit:
            status = "Credited"
        elif not due:
            status = "Corrected" if ref and "COR-" in ref else "Billed"
        elif site in state["dismissed"]:
            status = "Dismissed"
        else:
            status = "Unbilled"
        rows.append(dict(**work,invoiced=amount,reference=ref,credit=credit,status=status,
                         due=due if status=="Unbilled" else 0))
    batches={}
    for line in state["postings"]:
        batch=batches.setdefault(line["ref"],dict(cents=0,sites=[],paid=0))
        batch["cents"]+=line["cents"]
        batch["sites"].append(line["site"])
    for receipt in state.get("receipts",[]):
        batches[receipt["batch"]]["paid"]+=receipt["amount"]
    exceptions=[r for r in rows if r["credit"] or r["status"] in ("Unsigned","Waived","Dismissed")]
    return dict(rows=rows,total=sum(r["due"] for r in rows),count=sum(r["due"]>0 for r in rows),
                issued=sum(r["invoiced"] for r in rows),posted=sum(r["cents"] for r in state["postings"]),
                signed=sum(r["accepted"] for r in rows),exceptions=exceptions,batches=batches,
                paid=sum(b["paid"] for b in batches.values()),credit=sum(r["credit"] for r in rows),
                requires_review=bool(state.get("imports") and not state.get("reviewed")))


def insight(state,report):
    r=report
    return [
        dict(name="Confirm acceptance",value=f"{r['signed']} of 12",level="ok" if r["signed"]==12 else "warn",
             detail="Only signed work orders can be billed. A withdrawn signature removes the property from proposals."),
        dict(name="Match invoice lines",value=f"${r['issued']/100:,.2f}",level="info",
             detail="Invoice references and earlier corrections are grouped by property in SQL."),
        dict(name="Apply credits and waivers",value="1 exception" if len(r["exceptions"])==1 else f"{len(r['exceptions'])} exceptions",level="warn" if r["requires_review"] else "ok",
             detail=f"Credits total ${r['credit']/100:,.2f}. "+("Oakland is waived." if state["waiver"] else "No waiver on file.")),
        dict(name="Route correction",value=f"${r['total']/100:,.2f}",level="warn" if r["count"] else "ok",
             detail="Controller approval required." if r["requires_review"] else
                    ("1 property in the current proposal." if r["count"]==1 else f"{r['count']} properties in the current proposal.")),
        dict(name="Settle receivables",value=f"${(r['posted']-r['paid'])/100:,.2f} open",level="info",
             detail=f"Collected ${r['paid']/100:,.2f} against {len(r['batches'])} correction batches.")
    ]


def amount_cents(text):
    if not isinstance(text,str) or not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?",text):
        raise ValueError("Enter a nonnegative dollar amount with at most two decimals.")
    return int(Decimal(text)*100)


def changes(text, state, rows):
    if not isinstance(text,str) or not 1<=len(text)<=12000:
        raise ValueError("Provide one to twelve rows.")
    reader=csv.DictReader(io.StringIO(text.strip()))
    if reader.fieldnames!=["work_order","accepted","credit_usd","reference"]:
        raise ValueError("Use the column headings in the sample.")
    results=[]
    refs={r["reference"] for r in state.get("imports",[])}
    seen=set()
    for item in reader:
        work=item.get("work_order")
        row=next((r for r in rows if r["work"]==work),None)
        if None in item or not row or work in seen or row["invoiced"]:
            raise ValueError("Each work order must be unique, known and uninvoiced.")
        reference=item.get("reference")
        if not isinstance(reference,str) or not re.fullmatch("[A-Z][A-Z0-9-]{2,23}",reference) or reference in refs:
            raise ValueError("Use a unique uppercase adjustment reference per line.")
        amount=amount_cents(item.get("credit_usd"))
        if amount>row["rate"] or item.get("accepted") not in ("yes","no"):
            raise ValueError("Use yes or no for acceptance and a credit no higher than the contract fee.")
        results.append(dict(site=row["site"],credit=amount,accepted=item["accepted"]=="yes",reference=reference))
        seen.add(work)
        refs.add(reference)
    if not results:
        raise ValueError("Include at least one adjustment.")
    return results


def act(state,action,data):
    report_now = report(state)
    rows = report_now["rows"]
    if action=="adjust":
        adjustments=changes(data.get("text"),state,rows)
        for item in adjustments:
            site=item["site"]
            state["orders"][site-1]["accepted"]=item["accepted"]
            state["credits"][str(site)]=item["credit"]
        state.setdefault("imports",[]).extend(adjustments)
        state.update(draft=None,reviewed=False)
        return f"Applied {len(adjustments)} adjustments. A controller must verify them."
    if action=="verify" and report_now["requires_review"]:
        note=data.get("note")
        if not isinstance(note,str) or not 8<=len(note.strip())<=200:
            raise ValueError("Provide a controller note of 8 to 200 characters.")
        state["reviewed"]=True
        state.setdefault("reviews",[]).append(dict(note=note.strip(),through=len(state["imports"])))
        return "Controller checked the imported references and signed off."
    if action=="settle":
        batch=report_now["batches"].get(data.get("batch"))
        ref=data.get("reference")
        amount=amount_cents(data.get("amount"))
        if not batch or not 0<amount<=batch["cents"]-batch["paid"]:
            raise ValueError("Amount must be positive and within this batch's open balance.")
        if not isinstance(ref,str) or not re.fullmatch("[A-Z][A-Z0-9-]{2,23}",ref) or any(r["reference"]==ref for r in state.get("receipts",[])):
            raise ValueError("Enter a unique receipt reference in uppercase.")
        state.setdefault("receipts",[]).append(dict(batch=data["batch"],amount=amount,reference=ref))
        return f"Applied {ref} for ${amount/100:,.2f} to {data['batch']}."
    if action=="waiver":
        if any(p["site"]==12 for p in state["postings"]):
            raise ValueError("A correction has already been issued for Hotel 12.")
        state["waiver"] = not state["waiver"]
        state["draft"] = None
        return ("Applied" if state["waiver"] else "Removed")+" waiver W-12. Recalculated the proposal."
    if action in ("dismiss","restore"):
        site = data.get("site")
        if type(site) is not int or not 1<=site<=12:
            raise ValueError("Choose a valid site.")
        row = rows[site-1]
        if action=="dismiss" and row["status"]=="Unbilled":
            state["dismissed"].append(site)
        elif action=="restore" and row["status"]=="Dismissed":
            state["dismissed"].remove(site)
        else:
            raise ValueError("This row cannot be changed.")
        state["draft"]=None
        return f"Hotel {site:02} "+("dismissed." if action=="dismiss" else "restored.")
    proposal = [dict(site=r["site"],cents=r["due"],ref=f"COR-{901+len(state['postings'])}") for r in rows if r["due"]]
    if action=="draft" and proposal:
        state["draft"] = proposal
        return f"Prepared {len(proposal)} correction lines for review."
    if action=="approve" and report_now["requires_review"]:
        raise ValueError("Review the imported adjustments before posting.")
    if action=="approve" and proposal and state["draft"]==proposal:
        state["postings"].extend(proposal)
        state["draft"]=None
        return f"{proposal[0]['ref']} approved and posted to the sandbox ledger."
    raise ValueError("Review an up-to-date proposal before posting.")
