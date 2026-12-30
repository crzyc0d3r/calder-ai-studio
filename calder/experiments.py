"""Paired, reproducible experiments over a frozen set of sources and labels."""
import math
from collections import Counter
from functools import partial
from random import Random
from statistics import mean
from time import perf_counter_ns

from .judging import judge
from .local import complete, assignments, render_claims, InvalidModelReply
from .neural import RetrievalModelError
from . import evidence, providers, usage
from .runtime import Team, configuration, MODES, strip_refs

METRICS = ("recall","precision","mrr","abstention","faithfulness","relevance",
           "completeness","hallucination","unsupported","false_answer","reference_conflict",
           "planning","tools","completed")


def fraction(rows, key):
    values=[row[key] for row in rows if row.get(key) is not None]
    return round(mean(values),5) if values else None


def wilson(hits, total):
    """95% Wilson score interval for the observed binary completion count."""
    if not total:
        return None
    p=hits/total
    z=1.95996398454
    d=1+z*z/total
    center=(p+z*z/(2*total))/d
    margin=z*math.sqrt((p*(1-p)+z*z/(4*total))/total)/d
    return [round(max(0,center-margin),5),round(min(1,center+margin),5)]


def summarize(rows):
    summary={key:fraction(rows,key) for key in METRICS}
    summary["samples"]={key:sum(r.get(key) is not None for r in rows) for key in METRICS}
    summary["slices"]=[]
    for kind in sorted({r.get("kind","custom") for r in rows}):
        subset=[r for r in rows if r.get("kind","custom")==kind]
        summary["slices"].append(dict(kind=kind,total=len(subset),passed=sum(r["completed"] for r in subset),
            false_answer=fraction(subset,"false_answer"),unsupported=fraction(subset,"unsupported"),
            hallucination=fraction(subset,"hallucination"),reference_conflict=fraction(subset,"reference_conflict")))
    times=sorted(r["ms"] for r in rows)
    wins=sum(r["completed"] for r in rows)
    prices=[(r.get("usage") or {}).get("cost_usd") for r in rows]
    cost=round(math.fsum(prices)/wins,10) if wins and None not in prices else None
    summary.update(total=len(rows),passed=wins,interval=wilson(wins,len(rows)),usd_per_pass=cost,
                   p95=times[math.ceil(.95*len(rows))-1],mean_ms=round(mean(times),4),
                   retries=sum(r["retries"] for r in rows),
                   failures=dict(Counter(r["stage"] for r in rows if not r["completed"])))
    return summary


def evaluate_one(engine, case, config):
    # Gold labels are deliberately kept out of retrieval, tool scheduling and writing.
    started=perf_counter_ns()
    state=engine.start(case["question"],config)
    while state["status"]=="running":
        # Keep the failing step and its usage in the report instead of losing
        # earlier calls or treating a provider failure as an abstention.
        state=engine.advance(state,capture_errors=True)
    elapsed=round((perf_counter_ns()-started)/1e6,4)
    # Exact-reference rejection occurs before retrieval. Do not penalize the
    # team for skipping a search or claim that it ran an unobserved tool.
    rejected=(state["evidence"]["trace"].get("missing") and
              [e["key"] for e in state["events"]]==["plan","stop"])
    judgment=judge(case,dict(state,events=[]) if rejected else state)
    steps=[{k:e[k] for k in ("key","agent","title","summary","ms")} for e in state["events"]]
    return _row(case,config,state,elapsed,judgment,steps,usage.measured(state["events"],default_role="agent"))


def _chain_one(snapshot,case,config):
    """Run the real chain on the same immutable evidence, without agent memory or labels."""
    from research import investigate
    started=perf_counter_ns()
    spans=[]
    def observe(event):
        if event["type"] in ("end","error"):
            spans.append(event["span"])
    try:
        result=investigate("evaluation",case["question"],snapshot,config,on_event=observe)
    except ValueError as exc:
        if not any(s["status"]=="error" for s in spans):
            raise
        # Failed chain calls still incur usage. Keep only measured metadata,
        # never raw exceptions, model prompts or unfinished claims.
        elapsed=round((perf_counter_ns()-started)/1e6,4)
        state=dict(method="chain",answer="",status="failed",hits=[],sources=[],
                   evidence=evidence.receipt([],[],[],config["evidence"],{}),
                   error=str(exc) if isinstance(exc,(providers.CompletionLimit,providers.ProviderRejected,InvalidModelReply,RetrievalModelError)) else
                       "The chain could not finish a step. Inspect the trace and model settings.")
        steps=[dict(key=s["kind"],agent="Chain",title=s["name"],ms=s["ms"],
                    summary=s["status"],span_id=s["id"]) for s in spans]
        return _row(case,config,state,elapsed,judge(case,state),steps,usage.measured(spans))
    elapsed=round((perf_counter_ns()-started)/1e6,4)
    spans=result["spans"]
    offered=[c["outputs"] for s in spans if s["kind"]=="context" for c in s["calls"]
             if c["name"]=="Extract passage" and c["status"]=="ok"]
    ranked=next(s["outputs"]["sources"] for s in spans if s["kind"]=="rank")
    # The case banner is a separately rendered record. Only the numbered
    # passages form the answer under review. Brackets in source text are literal.
    if config["model"]:
        cited=render_claims(dict(claims=result.get("claims",[])))
    else:
        cited="\n".join(strip_refs(d["text"])+f" [{i}]" for i,d in enumerate(offered,1))
    state=dict(method="chain",answer=result["answer"],status=result["status"],hits=ranked,
               sources=offered,evidence=result["evidence"])
    judgment=judge(dict(case,required_tools=[]),dict(state,answer=cited))
    steps=[]
    observed=set()
    for span in spans:
        calls=[c["name"] for c in span["calls"] if c["status"]=="ok"]
        steps.append(dict(key=span["kind"],agent="Chain",title=span["name"],ms=span["ms"],
                          summary=", ".join(calls) or span["status"],span_id=span["id"]))
        if span["status"]=="ok":
            observed.add(span["kind"])
    # A fixed chain has no agent planner. Only credit a required tool when
    # the operation or its direct chain equivalent actually completed.
    if "parser" in observed:
        observed.add("audit")
    if ("model" if config["model"] else "prompt") in observed:
        observed.add("write")
    required=set(case.get("required_tools",[]))
    if required:
        judgment["tools"]=len(required & observed)/len(required)
        if required-observed:
            judgment["issues"].append("Missing required tools "+", ".join(sorted(required-observed)))
            judgment["completed"]=False
    judgment["retries"]=sum(max(0,s["attempts"]-1) for s in spans)
    return _row(case,config,state,elapsed,judgment,steps,usage.measured(spans))


def _row(case,config,state,elapsed,judgment,steps,metrics):
    ids=[r["id"] for r in state["hits"]]
    target=set(case["expected"])
    positions=[i for i,key in enumerate(ids,1) if key in target]
    missing=sorted(target-set(ids))
    offered=state["evidence"]["offered"]
    citations=state["evidence"]["cited"]
    issues=[issue for issue in judgment["issues"] if not (missing and issue.startswith("Retrieval missed "))]
    failed=state["status"]=="failed"
    if failed:
        stage="Execution error"
        judgment=dict(judgment,completed=False)
        issues=[state.get("error") or "The run failed before producing an answer."]
    elif judgment["completed"]:
        stage="Passed"
    elif not target and ids:
        stage="Abstention"
        issues.insert(0,"No evidence was expected. Search returned "+", ".join(ids)+".")
    elif missing:
        stage="Retrieval"
        issues.insert(0,"Required sources outside the cutoff: "+", ".join(missing)+".")
    elif judgment["tools"] is not None and judgment["tools"]<1:
        stage="Tool selection"
    elif target-set(offered):
        stage="Source selection"
        issues.insert(0,"Outside the writer context: "+", ".join(sorted(target-set(offered)))+".")
    elif state["status"]=="abstained" or judgment["hallucination"]:
        stage="Grounding"
    elif target-set(citations):
        stage="Citation"
        issues.insert(0,"Available to the writer but uncited: "+", ".join(sorted(target-set(citations)))+".")
    else:
        stage="Answer"
    claims=judgment["claims"]
    return dict(judgment,usage_rows=metrics,issues=list(dict.fromkeys(issues)),stage=stage,ms=elapsed,
                false_answer=int(state["status"]=="answered") if not target and not failed else None,
                unsupported=int(any(not claim["supported"] for claim in claims)) if claims else None,
                reference_conflict=(int(any(claim["reference_conflict"] for claim in claims))
                                    if claims and case.get("reference") else None),
                question=case["question"],kind=case["kind"],case=case["id"],
                actual=ids,expected=case["expected"],citations=citations,answer=state["answer"],
                offered=offered,evidence=state["evidence"],
                status=state["status"],method=state["method"],
                hits=[{k:h[k] for k in ("id","score","terms","semantic_terms","coverage",
                      "query_coverage","path","explanation") if k in h} for h in state["hits"]],
                steps=steps,
                recall=len(positions)/len(target) if target and not failed else None,
                precision=len(positions)/config["limit"] if target and not failed else None,
                mrr=(1/positions[0] if positions else 0) if target and not failed else None,
                abstention=None if target or failed else int(state["status"]=="abstained"))


def _methods(snapshot,body):
    """Validate every planned method and provider before the first inference."""
    modes=body.get("modes",list(MODES[1:]))
    if (not isinstance(modes,list) or not modes or any(m not in MODES for m in modes)
            or len(set(modes))!=len(modes)):
        raise ValueError("Choose distinct retrieval methods.")
    settings=body.get("config",{})
    if not isinstance(settings,dict) or "mode" in settings:
        raise ValueError("Choose a valid experiment configuration.")
    configs=[configuration(dict(settings,mode=m)) for m in modes]
    chain=body.get("chain",False)
    profile=body.get("chain_profile","")
    if type(chain) is not bool or not isinstance(profile,str) or len(profile)>128:
        raise ValueError("Choose a valid chain comparison and profile.")
    if profile and not chain:
        raise ValueError("Enable the Ask chain to use its writer.")
    if "chain_config" in body and (not chain or not isinstance(body["chain_config"],dict)):
        raise ValueError("Include the Ask chain to evaluate a Builder configuration.")
    alternatives=body.get("compare_models",[])
    if (not isinstance(alternatives,list) or len(alternatives)>3
            or any(not isinstance(p,str) or not p for p in alternatives)
            or len(set(alternatives))!=len(alternatives)):
        raise ValueError("Choose up to three distinct additional writer profiles.")
    if alternatives and not configs[0]["model"]:
        raise ValueError("Enable model inference to compare writer profiles.")
    model=""
    if configs[0]["model"] or profile:
        # The chain writer can be the only role with a model assigned.
        chosen=assignments(configs[0].get("models",{})) if configs[0]["model"] else {}
        keys=dict.fromkeys((*chosen.values(),profile,*alternatives))
        selected={key:providers.resolve(key) for key in keys if key}
        if profile and selected[profile] is None:
            raise ValueError("Choose a configured chain writer.")
        if chosen.get("writer") in alternatives or any(selected[key] is None for key in alternatives):
            raise ValueError("Choose configured alternatives different from the original writer.")
        if any(p is None for p in selected.values()):
            raise ValueError("Choose configured agent models.")
        active=selected.values()
        remote=any(not p["local"] for p in active)
        if remote and body.get("allow_remote") is not True:
            raise ValueError("Confirm the remote model assignment before running this evaluation.")
        if profile or remote:
            providers.check_selection(dict(body,config=dict(model=True)))
        model=", ".join(p["model"] for p in active)
        for config in configs:
            config["models"]=chosen.copy()
    options=configs[0]["evidence"]
    started=perf_counter_ns()
    team=Team(snapshot["docs"],facts=snapshot["facts"],checks=snapshot["checks"],inference=complete)
    build=round((perf_counter_ns()-started)/1e6,4)
    methods=[(cfg["mode"],cfg,partial(evaluate_one,team,config=cfg)) for cfg in configs]
    if chain:
        from research import configuration as chain_config
        first=configs[0]
        draft=body.get("chain_config")
        if draft is None:
            draft=dict(mode="hybrid" if modes[0]=="auto" else modes[0],
                       limit=first["limit"],passages=min(3,first["limit"]),
                       minimum=first["minimum"],evidence=options)
        # Use the same validator as interactive runs. Inference is always
        # authorized by the explicit selection above, never by draft fields.
        cfg=chain_config(dict(draft,model=bool(profile),profile=profile))
        if cfg["note"]:
            raise ValueError("Frozen evaluations cannot include trial notes.")
        frozen=dict(version=snapshot.get("version"),facts=snapshot["facts"],
                    checks=snapshot["checks"],docs=snapshot["docs"])
        methods.append(("chain",cfg,partial(_chain_one,frozen,config=cfg)))
    for writer in alternatives:
        cfg=configuration(dict(configs[0],models=dict(chosen,writer=writer)))
        methods.append(("writer@"+writer,cfg,partial(evaluate_one,team,config=cfg)))
    return model,build,methods


def _execution(rows):
    active=sum(r["usage"]["calls"]>0 for r in rows)
    return dict(total=len(rows),with_calls=active,no_calls=len(rows)-active,
                failed=sum(r["status"]=="failed" for r in rows))


def run_experiment(snapshot,cases,body,*,saved=None,on_event=None):
    selected=body.get("scope","reviewed" if any(c.get("review") for c in cases) else "draft")
    if selected not in ("draft","reviewed"):
        raise ValueError("Choose a label group.")
    rows=[row for row in cases if bool(row.get("review"))==(selected=="reviewed")]
    if not rows:
        raise ValueError("No questions in this label group.")
    available=len(rows)
    offset=body.get("offset",0)
    count=body.get("count",available)
    if (type(offset) is not int or not 0<=offset<available or
            type(count) is not int or not 1<=count<=200):
        raise ValueError("Choose a starting question in this group and a positive count up to 200.")
    rows=rows[offset:offset+count]
    if saved is not None:
        target,model,config,evaluate=saved
        methods=[(target["kind"],config,evaluate)]
        build=0
    else:
        if body.get("target","")!="":
            raise ValueError("Choose a saved agent or team in this project.")
        model,build,methods=_methods(snapshot,body)

    total=len(rows)*len(methods)
    results=[]
    calls=[]
    done=0
    stopped=False
    for mode,config,evaluate in methods:
        ids=dict.fromkeys([*config.get("profiles",[]),*config.get("models",{}).values(),config.get("profile")])
        settings=[row for key in ids if key and (row:=providers.resolve(key))]
        details=[]
        first=len(calls)
        for row in rows:
            detail=evaluate(row)
            metrics=detail.pop("usage_rows")
            calls.extend(metrics)
            detail["usage"]=usage.report(metrics)
            details.append(detail)
            done+=1
            if on_event:
                keep=on_event(dict(type="progress",done=done,total=total,calls=len(calls),mode=mode))
                if keep is False and done<total:
                    stopped=True
                    break
        results.append(dict(mode=mode,config=config,model_settings=settings,summary=summarize(details),rows=details,
                            usage=usage.report(calls[first:]),execution=_execution(details)))
        if stopped:
            break
    out=dict(scope=selected,provisional=selected=="draft",model=model,usage_rows=calls,usage=usage.report(calls),
             status="stopped" if stopped else "completed",planned=total,
             execution=_execution([row for result in results for row in result["rows"]]),
             questions=len(results[0]["rows"]),offset=offset,available=available,build_ms=build,methods=results)
    if saved is not None:
        out["target"]=target
    elif "chain_config" in body:
        out["builder_chain"]=True
    return out


def compare(old,new):
    """Pair only identical tests. Callers also enforce matching evidence snapshots."""
    before={r["case"]:r for r in old["rows"]}
    pairs=[(before[r["case"]],r) for r in new["rows"] if r["case"] in before]
    if not pairs:
        raise ValueError("No unchanged questions and labels in common. Run the same suite twice.")
    previous,current=zip(*pairs)
    def trace(row):
        return {k:row.get(k) for k in ("answer","actual","offered","citations","steps","issues","ms")}
    changes=[dict(question=b["question"],case=b["case"],before=a["stage"],after=b["stage"],
                  baseline=trace(a),candidate=trace(b),gained=bool(b["completed"])) for a,b in pairs if a["completed"]!=b["completed"]]
    diff=[int(b["completed"])-int(a["completed"]) for a,b in pairs]
    n=len(diff)
    rng=Random(386)
    samples=sorted(sum(rng.choices(diff,k=n))/n for _ in range(2000))
    gains=diff.count(1)
    losses=diff.count(-1)
    discordant=gains+losses
    p=min(1,2*sum(math.comb(discordant,i) for i in range(min(gains,losses)+1))/2**discordant)
    return dict(pairs=n,excluded=[len(old["rows"])-n,len(new["rows"])-n],gains=gains,losses=losses,
                before=summarize(previous),after=summarize(current),changes=changes,
                interval=[round(samples[49],5),round(samples[1949],5)] if discordant and n>1 else None,
                p=p,delta=round(mean(diff),5))
