"""Compile application policy into review checkpoints shared by UI and API."""
from flow import Graph

EVIDENCE = "Resolve exception"
REVIEW = "Review proposal"
EXECUTE = "Confirm execution"
CLOSED = "Review outcome"


def gate(slug,state,r):
    if slug=="invoiceiq":
        return CLOSED if r["posted"] else REVIEW if r["ready"] else EVIDENCE
    if slug=="revenueguard":
        if r.get("requires_review"):
            return EVIDENCE
        if state["draft"]:
            return EXECUTE
        return REVIEW if r["count"] else CLOSED
    if slug=="fieldsense":
        if r["phase"]=="booked" and r.get("required") and not r.get("latest"):
            return EVIDENCE
        return {"closed":CLOSED,"escalated":CLOSED,"booked":EXECUTE,"ready":REVIEW}.get(r["phase"],EVIDENCE)
    if slug=="bidforge":
        strategy = r.get("strategy", {})
        if state["export"] or (strategy.get("ruling") or {}).get("decision")=="decline":
            return CLOSED
        if strategy.get("recommendation")=="No bid" or not all(row["ready"] for row in r["rows"]):
            return EVIDENCE
        if strategy.get("issues") and r["reviewed"]==len(r["rows"]):
            return EVIDENCE
        return EXECUTE if r["ready"] else REVIEW
    if slug=="supplypilot":
        if state["stage"]=="complete":
            return CLOSED
        if r.get("incident"):
            return EVIDENCE
        if state["stage"]!="plan":
            return EXECUTE
        return REVIEW if r["recommended"] else EVIDENCE
    raise ValueError("Unconfigured product.")


def workflow(slug,product):
    def assess(ctx,_):
        case=ctx["case"]
        return {"stage":gate(slug,case,product.report(case))}

    def apply(ctx,event):
        case = ctx["case"]
        if event["action"]=="__reset__":
            return {"case":product.initial(),"summary":"Restored the original sample records."}
        summary = product.act(case,event["action"],event["data"])
        return {"case":case,"summary":summary}

    graph = Graph(slug+"/1","Read records")
    graph.node("Read records",lambda ctx,_: {"case":product.initial()},"Check rules")
    graph.node("Check rules",assess,EVIDENCE,REVIEW,EXECUTE,CLOSED,choose=lambda ctx:ctx["stage"])
    for key in (EVIDENCE,REVIEW,EXECUTE,CLOSED):
        graph.node(key,apply,"Check rules",wait=True)
    return graph
