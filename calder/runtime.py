"""Bounded specialist agents over a shared, serializable case snapshot."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from copy import deepcopy
from time import perf_counter_ns

from . import evidence, providers
from .evaluation import audit, tokens
from .knowledge import KnowledgeGraph
from .local import complete, assignments, InvalidModelReply, ROLES as MODEL_ROLES
from .neural import RetrievalModelError
from .retrieval import HybridIndex, concepts

ROLES = {
    "plan": ("Coordinator", "Plan investigation"),
    "recall": ("Archivist", "Recall memory"),
    "record": ("Case analyst", "Read case"),
    "search": ("Researcher", "Search documents"),
    "graph": ("Graph analyst", "Follow relationships"),
    "retry": ("Researcher", "Retry alternate search"),
    "write": ("Writer", "Draft answer"),
    "audit": ("Reviewer", "Check support"),
    "repair": ("Writer", "Replace flagged claims"),
    "stop": ("Reviewer", "Withhold answer"),
}
MODES = ("auto","lexical","dense","hybrid","graph")
CODE = evidence.CODE


DEFAULTS = {"mode":"auto","limit":3,"hops":2,"minimum":0,"model":False,"models":{},
            "evidence":evidence.DEFAULTS.copy(),"order":["recall","search","graph","record"]}
RELATIONAL = {"relationship","related","linked","impacts","affect","depends","affects","connect","connects",
              "dependency","relates","through","across","impact","connected","link"}


def configuration(config=None):
    if config is None:
        config = {}
    if not isinstance(config,dict) or set(config)-set(DEFAULTS):
        raise ValueError("Unknown experiment option.")
    c = deepcopy(DEFAULTS | config)
    c["evidence"]=evidence.options_checked(c["evidence"])
    if c["mode"] not in MODES or type(c["model"]) is not bool:
        raise ValueError("Choose a valid search method and model setting.")
    for k,a,b in (("limit",1,6),("minimum",0,100),("hops",1,3)):
        if type(c[k]) is not int or not a<=c[k]<=b:
            raise ValueError(f"Choose {k} from {a} to {b}.")
    models=c["models"]
    if (not isinstance(models,dict) or set(models)-set(MODEL_ROLES)
            or any(not isinstance(p,str) or len(p)>128 for p in models.values())):
        raise ValueError("Choose valid agent model profiles.")
    order = c["order"]
    if (not isinstance(order,list) or "search" not in order
            or any(k not in DEFAULTS["order"] for k in order) or len(set(order))!=len(order)):
        raise ValueError("Use each specialist at most once and keep document search.")
    if "graph" in order and order.index("graph") < order.index("search"):
        raise ValueError("Place graph traversal after document search.")
    if c["mode"]=="graph" and "graph" not in order:
        raise ValueError("Enable the graph analyst to use graph retrieval.")
    return c


def strip_refs(text):
    return re.sub(r"\[(\d+)\]",r"(\1)",text)


def excerpts(question,sources):
    q = tokens(question)
    topics = concepts(question)
    answer=[]
    relevant=evidence.relevant_sources(question,sources)
    for rank,item in enumerate(sources,1):
        if item not in relevant:
            continue
        sentences=re.split(r"(?<=[.!?])\s+|\n+", item["text"].strip())
        if len(sentences)>1:
            sentences=[s for s in sentences if not evidence.subject_mismatch(question,s,sources)]
            if not sentences:
                continue
        compound=len(evidence.decompose(question))>1
        if item.get("kind")=="record":
            # The current case remains available for inspection. Do not append
            # every case fact to an answer about a specific document.
            answer.extend(strip_refs(s)+f" [{rank}]" for s in sentences if topics & concepts(s))
            continue
        elif compound:
            related=[s for s in sentences if q & tokens(s)]
            sentence=" ".join(related or sentences[:1])
        else:
            # A sentence repeating the order ID may omit the requested value.
            # The surrounding passage is still verified by the citation audit.
            sentence=max(sentences,key=lambda s:(-len(evidence.missing(question,[dict(item,text=s)])),
                                                 len(q & tokens(s))))
        answer.append(strip_refs(sentence)+f" [{rank}]")
    return "\n".join(answer)


# Native tool names are a closed vocabulary. They never resolve to arbitrary
# attributes or code. Each operation runs inside the matching specialist step.
_OPERATION={"recall":"memory.read","search":"documents.search",
            "record":"case.read","graph":"knowledge.walk"}
_ROLE={"schedule":"coordinator","write":"writer","review":"reviewer"}


def _commands(events,key):
    """The last completed coordinator turn is the pending work at this checkpoint."""
    if events and key in _OPERATION:
        for row in events[-1].get("calls",[]):
            if row["name"]=="model.schedule" and row.get("status")=="ok":
                commands=row["outputs"].get("tool_calls")
                if commands and commands[0]["function"]["name"]==key:
                    return commands
    return []


def _tool_history(events):
    """Return one assistant message per complete turn, in the original request order."""
    results={row["tool_call_id"]:row["tool_result"] for event in events for row in event.get("calls",[])
             if row.get("tool_call_id") and row.get("tool_result") is not None}
    history=[]
    for event in events:
        for row in event.get("calls",[]):
            if row["name"]!="model.schedule" or row.get("status")!="ok":
                continue
            commands=row["outputs"].get("tool_calls")
            if not commands or not all(c["id"] in results for c in commands):
                continue
            history.append(dict(role="assistant",content="",tool_calls=commands))
            for command in commands:
                history.append(dict(role="tool",tool_call_id=command["id"],
                                    name=command["function"]["name"],
                                    content=json.dumps(results[command["id"]],ensure_ascii=False)))
    return history


class _Calls:
    """Time each real operation relative to its step, excluding paused time."""

    def __init__(self, step, offset, on_event, key, command):
        self.step=step
        self.offset=offset
        self.clock=perf_counter_ns()
        self.rows=[]
        self.key=key
        self.command=command
        self.on_event=on_event

    def emit(self, event):
        if self.on_event is not None:
            self.on_event(deepcopy(dict(event,step=int(self.step))))

    def elapsed(self):
        return round((perf_counter_ns()-self.clock)/1e6,4)

    @contextmanager
    def measure(self,name,inputs,kind="tool",*,role=None):
        row=dict(id=f"{self.step}.{len(self.rows)+1}",parents=[self.step],name=name,kind=kind,
                 inputs=deepcopy(inputs),outputs={},attempts=1,status="ok")
        info=dict(id=row["id"],name=name,kind=kind,role=role or ROLES[self.key][0])
        if role:
            row["role"]=role
        if self.command and name==_OPERATION[self.key]:
            row["invocation"]=deepcopy(self.command)
            row["tool_call_id"]=info["tool_call_id"]=self.command["id"]
        self.rows.append(row)
        start=self.elapsed()
        row["start_ms"]=round(self.offset+start,4)
        self.emit(dict(type="call_start",**info))
        try:
            yield row
        except ValueError as exc:
            # Raw provider and tool exceptions can contain credentials or request bodies.
            message=str(exc) if isinstance(exc,RetrievalModelError) else f"{name} rejected the request."
            if kind=="model":
                message=(str(exc) if isinstance(exc,(providers.CompletionLimit,providers.ProviderRejected,InvalidModelReply)) else
                         "The model request failed. Check the server connection, model and API settings.")
                # A rejected answer may already be in the trace. Keep only measured metadata.
                row["outputs"]={k:v for k,v in row["outputs"].items()
                                if k in ("usage","cost_usd","profile","model","finish_reason")}
            row.update(status="error",error=message)
            raise
        finally:
            row["ms"]=round(self.elapsed()-start,4)
            usage={k:row["outputs"][k] for k in ("usage","cost_usd","profile","model") if k in row["outputs"]}
            self.emit(dict(type="call_end",status=row["status"],ms=row["ms"],**info,**usage))

    def record_result(self,output):
        """Send only the operation's result, keeping private memory text out of prompts."""
        if self.command:
            result=output
            if self.key=="recall":
                result=dict(recalled=len(output["notes"]),method=output["method"])
            elif self.key=="record":
                result=dict(facts=output["facts"],flags=output["flags"])
            row=next(row for row in self.rows if row.get("tool_call_id")==self.command["id"])
            row["tool_result"]=deepcopy(result)


class Team:
    """Plan and delegate read-only actions. Supply only trusted states to advance()."""

    def __init__(self, documents, *, facts="", checks=None, inference=None, on_event=None):
        self.docs = deepcopy(documents)
        self.ids = {d["id"] for d in self.docs}
        self.facts = facts
        self.checks = deepcopy(checks or [])
        self.inference = inference
        self.on_event = on_event
        self.index = HybridIndex(self.docs)
        self.graph = KnowledgeGraph(self.docs)

    def search(self, question, mode="hybrid", limit=3, hops=2, *, options=None):
        if mode=="graph":
            seeds=self.search(question,mode="hybrid",limit=min(limit,2),options=options)
            return self._walk(question,seeds,hops,limit)
        return evidence.retrieve(question,self.docs,mode=mode,limit=limit,
                                 options=options,index=self.index)["hits"]

    def _walk(self,question,seeds,hops,limit):
        return evidence.expand_graph(question,self.docs,seeds,hops,limit,self.graph)

    def start(self, question, config=None, memories=None):
        if not isinstance(question,str) or not 2 <= len(question.strip()) <= 320:
            raise ValueError("Ask a question of 2 to 320 characters.")
        c=configuration(config)
        if c["model"] and self.inference is None:
            raise ValueError("Supply an inference function to use a model.")
        if c["model"] and self.inference is complete:
            c["models"]=assignments(c["models"])
        trace=dict(missing=evidence.missing(question,self.docs),queries=[question],channels=[],
                   parents=len(self.docs),candidates=0,hypothetical="")
        return dict(question=question.strip(),config=c,memories=deepcopy(memories or []),
                    evidence=evidence.receipt([],[],[],c["evidence"],trace),
                    events=[],sources=[],hits=[],recall=[],answer="",facts="",flags=[],
                    status="running",remaining=[],next="plan",method="",duration=0.0,audit=None)

    def run(self,question,config=None,memories=None):
        state=self.start(question,config,memories)
        while state["status"]=="running":
            state=self.advance(state)
        return state

    def _plan(self,s):
        c=s["config"]
        terms=tokens(s["question"])
        strategy=c["mode"]
        why="Selected explicitly in the experiment."
        if strategy=="auto":
            if terms & RELATIONAL and "graph" in c["order"]:
                strategy,why="graph","The question asks about a relationship."
            elif CODE.search(s["question"]):
                strategy,why="lexical","The question contains an exact identifier."
            else:
                strategy,why="hybrid","Combine exact terms and latent similarity."
        s["method"]=strategy
        s["remaining"]=list(c["order"])
        if not (self.facts or self.checks) and "record" in s["remaining"]:
            s["remaining"].remove("record")
        return dict(method=strategy,reason=why,tools=list(s["remaining"]))

    def _enabled(self,s,role):
        config=s["config"]
        if not config["model"]:
            return False
        if self.inference is complete:
            return bool(config["models"][role])
        # Programmatic callers can supply the original two-argument adapter.
        return role!="reviewer"

    def _infer(self,s,task,payload,calls):
        role=_ROLE[task]
        with calls.measure("model."+task,dict(task=task,payload=payload),"model",role=role) as call:
            if self.inference is complete:
                def emit(event):
                    details=dict(event)
                    if event.get("id"):
                        details["tool_call_id"]=event["id"]
                    details.update(id=call["id"],role=role)
                    calls.emit(details)
                history=[]
                if task in ("schedule","write"):
                    history=_tool_history([*s["events"],dict(calls=calls.rows)])
                value=self.inference(task,payload,profile=s["config"]["models"][role],
                                     history=history,trace=call,on_event=emit)
            else:
                value=self.inference(task,payload)
            if task=="schedule":
                if self.inference is complete and isinstance(value,list):
                    call["outputs"]["tools"]=value
                elif value not in payload["allowed"]:
                    raise ValueError("Planner chose an unavailable tool.")
                else:
                    call["outputs"]["tool"]=value
            elif task=="review":
                call["outputs"]["review"]=value
            else:
                call["outputs"]["answer"]=value
            return value

    def _delegate(self,s,latest,calls):
        if s.get("evidence",{}).get("trace",{}).get("missing"):
            return "stop"
        pending=s["remaining"]
        ready=[x for x in pending if x!="graph" or "search" not in pending]
        # A recalled directive, prior method or source preference affects search.
        # Keep explicit offline tool order intact. Native calls see only ready tools.
        if (self.inference is complete and self._enabled(s,"coordinator") and s["memories"]
                and "recall" in pending and "search" in ready):
            ready.remove("search")
        if not ready:
            return "write" if s["hits"] else "stop"
        tool=ready[0]
        first=self.inference is complete and s["next"]=="plan"
        if (first or len(ready)>1) and self._enabled(s,"coordinator"):
            tool=self._infer(s,"schedule",dict(question=s["question"],allowed=ready,
                 observations=[e["summary"] for e in s["events"]]+[latest]),calls)
        selected=tool if isinstance(tool,list) else [tool]
        for name in selected:
            pending.remove(name)
        return selected[0]

    def _retrieve(self,s,method,calls):
        c=s["config"]
        query=dict(question=s["question"],mode=method,limit=c["limit"],hops=c["hops"])

        def generate(name,fn,inputs,kind):
            with calls.measure(name,inputs,kind,role="hyde") as invocation:
                invocation["outputs"]=fn(inputs)
                return invocation["outputs"]

        settings=c.get("evidence",{})
        if settings.get("advanced"):
            query["evidence"]=settings
        hypothetical=evidence.hypothesis(s["question"],self.docs,settings,generate)
        with calls.measure("documents.search",query) as call:
            result=evidence.retrieve(s["question"],self.docs,mode=method,limit=c["limit"],
                                     options=settings,index=self.index,hypothetical=hypothetical)
            docs=result["hits"]
            s["evidence"]=evidence.receipt(docs,[],[],settings,result["trace"])
            call["outputs"]=dict(results=deepcopy(docs),retrieval=result["trace"])
        candidates=[dict(id=d["id"],score=d["score"]) for d in docs]
        with calls.measure("ranking.filter",dict(candidates=candidates,minimum=c["minimum"],
                           retry=s["next"]=="retry"),"parser") as call:
            out=self._retain(s,method,docs)
            call["outputs"]=dict(accepted=[h["id"] for h in s["hits"]],
                                 rejected=[d["id"] for d in docs if d not in s["hits"]],
                                 preferred=out["preferred"])
        return out

    def _retain(self,s,method,docs):
        c=s["config"]
        hits=[d for d in docs if d["score"]>=c["minimum"]]
        if s["next"]=="retry" and method=="lexical":
            # Do not revive an unsupported query on one incidental keyword.
            hits=[h for h in hits if h.get("query_coverage",1)>.5 or
                  len(h.get("semantic_terms",{}))>=2 or h.get("coverage",1)>=.5]
        # A prior source can break a near tie, but cannot make an absent
        # or below-threshold passage eligible.
        preferred={memo["source"] for memo in s["recall"]
                   if memo.get("kind")=="semantic" and memo.get("source") in self.ids}
        if preferred:
            hits.sort(key=lambda h:-(h["score"]+3*(h["id"] in preferred)))
        hits=evidence.guard(s["question"],hits,c["limit"])
        s["hits"]=hits
        return dict(method=method,retained=len(hits),threshold=c["minimum"],
                    preferred=sorted(preferred),
                    results=[dict(id=d["id"],title=d["title"],score=d["score"]) for d in docs])

    def _compose(self,s,calls):
        hits=s["hits"]
        # Operational data is separate from the document index. Prior answers can
        # guide ordering, but can never serve as their own documentary evidence.
        sources=evidence.select(s["question"],hits,facts=s["facts"],options=s["config"].get("evidence"))
        s["sources"]=sources
        if not sources:
            return ""
        if self._enabled(s,"writer"):
            return self._infer(s,"write",dict(question=evidence.verification_question(s["question"]),
                evidence=[dict(ref=i,text=r["text"]) for i,r in enumerate(sources,1)]),calls)
        return self._extract(s,calls)

    def _extract(self,s,calls):
        evidence=[dict(ref=i,id=d["id"],text=d["text"]) for i,d in enumerate(s["sources"],1)]
        with calls.measure("evidence.excerpts",dict(question=s["question"],sources=evidence)) as call:
            answer=excerpts(s["question"],s["sources"])
            call["outputs"]=dict(answer=answer)
        return answer

    def _recall(self,s):
        c=s["config"]
        s["recall"]=s["memories"][:5]
        # One narrowly scoped, user-authored directive. Never evaluate text.
        for memo in s["recall"]:
            directive=re.search(r"\bsearch=(lexical|hybrid|dense|graph)\b",memo["text"])
            if (memo["kind"]=="procedural" and directive and "search" in s["remaining"]
                    and c["mode"]=="auto" and (directive[1]!="graph" or "graph" in s["remaining"])):
                s["method"]=directive[1]
                break
        # An explicitly requested repeat reuses a previous run's search
        # strategy. Its result is always recomputed on the new documents.
        if ("again" in tokens(s["question"]) and c["mode"]=="auto"
                and "search" in s["remaining"]):
            for item in s["recall"]:
                if item["kind"]!="episodic":
                    continue
                method=item.get("source","").partition("method=")[2]
                if method in MODES[1:] and (method!="graph" or "graph" in s["remaining"]):
                    s["method"]=method
                    break
        return dict(notes=s["recall"],method=s["method"])

    def _perform(self,s,key,calls):
        c=s["config"]
        next_key=None
        if key=="plan":
            with calls.measure("planner.select",dict(question=s["question"],config=c,
                               has_record=bool(self.facts or self.checks)),"route") as call:
                out=self._plan(s)
                call["outputs"]=out
            summary=out["reason"]
        elif key=="recall":
            with calls.measure("memory.read",dict(question=s["question"],limit=5,
                               available=len(s["memories"]),source="snapshot")) as call:
                out=self._recall(s)
                call["outputs"]=out
            summary=f"Recalled {len(s['recall'])} relevant notes. Search method is {s['method']}."
        elif key=="record":
            with calls.measure("case.read",dict(source="snapshot",flag_level="warn")) as call:
                s["facts"]=self.facts
                s["flags"]=[x["name"] for x in self.checks if x.get("level")=="warn"]
                out=dict(facts=self.facts,flags=s["flags"],checks=deepcopy(self.checks))
                call["outputs"]=out
            summary=f"Reviewed {len(self.checks)} checks and flagged {len(s['flags'])}."
        elif key=="search":
            mode=s["method"]
            out=self._retrieve(s,"hybrid" if mode=="graph" else mode,calls)
            # If an observed result has thin term coverage, the automatic planner
            # can delegate to graph search even without a relationship keyword.
            overlap=max((len(tokens(s["question"]) & tokens(d["title"]+" "+d["text"])) for d in s["hits"]),default=0)
            weak=s["hits"] and overlap*2 < len(tokens(s["question"]))
            if "graph" in s["remaining"] and mode!="graph":
                if c["mode"]=="auto" and weak:
                    s["method"]="graph"
                    out["escalation"]="Low term coverage"
                else:
                    s["remaining"].remove("graph")
            summary=f"{len(s['hits'])} passages passed the {out['method']} search."
        elif key=="graph":
            compound=len(evidence.decompose(s["question"]))>1
            if "evidence" in s:
                s["evidence"]["trace"]["channels"].append("graph")
            anchors=s["hits"] if compound else s["hits"][:2]
            seeds=[h["id"] for h in anchors]
            with calls.measure("knowledge.walk",dict(question=s["question"],seeds=seeds,
                               hops=c["hops"],limit=c["limit"],minimum=c["minimum"])) as call:
                paths=self._walk(s["question"],anchors,c["hops"],c["limit"])
                s["hits"]=evidence.guard(s["question"],[d for d in paths if d["score"]>=c["minimum"]],c["limit"])
                call["outputs"]=dict(results=paths,accepted=[h["id"] for h in s["hits"]])
            out=dict(seeds=seeds,paths=[dict(id=d["id"],path=d["path"],score=d["score"]) for d in s["hits"]])
            summary=f"Followed up to {c['hops']} hops from {len(seeds)} anchors."
        elif key=="retry":
            fallback="hybrid" if s["method"]=="graph" else "lexical"
            out=self._retrieve(s,fallback,calls)
            s["method"]=fallback
            summary=f"Retried with {fallback} search. Found {len(s['hits'])} passages."
            next_key="write" if s["hits"] else "stop"
        elif key=="write":
            s["answer"]=self._compose(s,calls)
            out=dict(answer=s["answer"],sources=[d["title"] for d in s["sources"]])
            summary="Drafted a response from numbered source passages."
            next_key="audit" if s["answer"] else "stop"
            if not s["sources"]:
                summary="No complete source statement fits the context budget."
            elif not s["answer"]:
                summary="The writer found insufficient evidence for the question."
        elif key=="audit":
            with calls.measure("citations.audit",dict(answer=s["answer"],
                               sources=[dict(id=d["id"],text=d["text"]) for d in s["sources"]])) as call:
                out=s["audit"]=audit(s["answer"],s["sources"])
                refs={i for claim in out["claims"] for i in claim["refs"]}
                gaps=evidence.answer_gaps(s["question"],s["answer"],s["sources"],refs)
                if gaps:
                    out.update(passed=False,uncovered=gaps)
                call["outputs"]=out
            if out["passed"] and self._enabled(s,"reviewer"):
                claims=[dict(index=i,text=claim["claim"],citations=claim["refs"])
                        for i,claim in enumerate(out["claims"],1)]
                shown=[dict(ref=i,text=d["text"]) for i,d in enumerate(s["sources"],1)]
                review=self._infer(s,"review",dict(question=evidence.verification_question(s["question"]),
                                                   claims=claims,evidence=shown),calls)
                out=s["audit"]=deepcopy(out)
                out["review"]=review
                for i in review["unsupported"]:
                    claim=out["claims"][i-1]
                    claim["supported"]=False
                    claim["issues"].append("Reviewer flagged insufficient evidence")
                out["support"]=round(sum(r["supported"] for r in out["claims"])/len(claims),4)
                out["passed"]=out["passed"] and review["supported"]
            if out["passed"]:
                s["status"]="answered"
                summary="The response passed the question and citation checks."
            else:
                next_key="stop" if any(e["key"]=="repair" for e in s["events"]) else "repair"
                summary=("Missing from the answer: "+", ".join(gaps) if gaps else
                         "The review flagged potentially unsupported statements.")
        elif key=="repair":
            s["answer"]=self._extract(s,calls)
            out=dict(answer=s["answer"])
            next_key="audit"
            summary="Replaced the draft with verbatim evidence for a second review."
        elif key=="stop":
            with calls.measure("review.withhold",dict(audit=s["audit"],hits=len(s["hits"])),"route") as call:
                s["status"]="abstained"
                missing=s.get("evidence",{}).get("trace",{}).get("missing",[])
                s["answer"]=("No matching record in this snapshot for "+", ".join(missing)+"."
                             if missing else "There is insufficient supporting evidence for this answer.")
                out=dict(reason="review" if s["audit"] else "writer" if s["sources"] else "retrieval")
                call["outputs"]=dict(answer=s["answer"],**out)
            summary="Withheld the answer."
        else:
            raise ValueError("Unknown agent step.")
        calls.record_result(out)
        return out,summary,next_key

    def _step(self,s,step,key,command,start,capture_errors):
        agent,label=ROLES[key]
        s["next"]=key
        inputs=dict(question=s["question"],assigned=agent,method=s["method"] or s["config"]["mode"],
                    pending=list(s["remaining"]),hits=[d["id"] for d in s["hits"]],
                    sources=[d["id"] for d in s["sources"]])
        if s["events"]:
            previous=s["events"][-1]
            first=int(previous.get("batch",len(s["events"])))
            inputs["from"]=" + ".join(e["agent"] for e in s["events"][first-1:])
        calls=_Calls(step,s["duration"],self.on_event,key,command)
        if start is not None:
            calls.offset=round(s["duration"]+(calls.clock-start)/1e6,4)
        calls.emit(dict(type="step_start",key=key,agent=agent,name=label))
        try:
            out,summary,next_key=self._perform(s,key,calls)
        except ValueError:
            if not capture_errors or not calls.rows or calls.rows[-1]["status"]!="error":
                raise
            summary=calls.rows[-1]["error"]
            out=dict(error=summary)
            next_key=None
            s.update(status="failed",error=summary,answer="")
        event=dict(key=key,agent=agent,title=label,summary=summary,output=out,ms=calls.elapsed(),
                   start_ms=calls.offset,next=next_key,inputs=inputs,method=s["method"],calls=calls.rows,
                   status="error" if s["status"]=="failed" else "ok")
        return event,calls

    def _batch(self,s,commands,first,start,capture_errors):
        """Only independent, read-only specialists share a turn. Commit after the join."""
        def run(index,command):
            key=command["function"]["name"]
            # The journal, config and memory snapshot are read-only during a specialist step.
            branch=dict(s,remaining=list(s["remaining"]),evidence=deepcopy(s["evidence"]))
            event,calls=self._step(branch,str(first+index),key,command,start,capture_errors)
            event["batch"]=first
            return event,calls,branch

        with ThreadPoolExecutor(max_workers=len(commands)) as pool:
            # Propagate the request's owner, profile snapshot, budget and telemetry context.
            futures=[pool.submit(copy_context().run,run,i,command) for i,command in enumerate(commands)]
            results=[future.result() for future in futures]
        failure=next((event for event,_,_ in results if event["status"]=="error"),None)
        if failure:
            s.update(status="failed",error=failure["summary"],answer="")
        else:
            for event,_,branch in results:
                key=event["key"]
                if key=="recall":
                    s["recall"]=branch["recall"]
                    if "search" in s["remaining"]:
                        s["method"]=branch["method"]
                elif key=="record":
                    s.update(facts=branch["facts"],flags=branch["flags"])
                else:  # Search and graph traversal cannot share a turn.
                    s.update(hits=branch["hits"],evidence=branch["evidence"],
                             method=branch["method"],remaining=branch["remaining"])
        return [(event,calls) for event,calls,_ in results]

    def advance(self,state,*,capture_errors=False):
        """Execute one choice, including all native calls from a single coordinator turn."""
        first=len(state["events"])+1
        key=state["next"]
        commands=_commands(state["events"],key)
        if state["status"]!="running" or len(state["events"])+max(1,len(commands))>14:
            raise ValueError("No pending action or the step budget was reached.")
        s=deepcopy(state)
        # One checkpoint per turn. Never replay a fraction of a native assistant message.
        s.setdefault("_checkpoints",{})[str(first)]=deepcopy({k:state[k] for k in (
            "next","remaining","method","recall","flags","facts","hits","sources","answer","audit","duration",
            "evidence") if k in state})
        if s["config"].get("model") and self.inference is complete and "models" not in s["config"]:
            s["config"]["models"]=assignments({})
        start=perf_counter_ns()
        if len(commands)>1:
            results=self._batch(s,commands,first,start,capture_errors)
        else:
            results=[self._step(s,str(first),key,commands[0] if commands else None,None,capture_errors)]
        # Include every completed result in the next scheduling turn exactly once.
        s["events"].extend(event for event,_ in results[:-1])
        last,calls=results[-1]
        next_key=last["next"]
        if not next_key and s["status"]=="running":
            try:
                next_key=self._delegate(s,last["summary"],calls)
            except ValueError:
                if not capture_errors or not calls.rows or calls.rows[-1]["status"]!="error":
                    raise
                message=calls.rows[-1]["error"]
                last.update(status="error",summary=message,output=dict(error=message))
                s.update(status="failed",error=message,answer="")
            if (next_key=="stop" and s["config"]["mode"]=="auto" and s["method"]!="lexical"
                    and not s.get("evidence",{}).get("trace",{}).get("missing")
                    and not s["config"].get("evidence",{}).get("advanced")):
                next_key="retry"
        s["events"].append(last)
        # Charge wall time once. A follow-up coordinator request belongs to the joined turn.
        s["duration"]=round(s["duration"]+(perf_counter_ns()-start)/1e6,4)
        if len(results)==1 or calls.rows[-1]["name"]=="model.schedule":
            last["ms"]=round(s["duration"]-last["start_ms"],4)
        s["next"]=next_key
        refs={int(n) for n in re.findall(r"\[(\d{1,6})\]",s["answer"])} if s["status"]=="answered" else set()
        s["evidence"]=evidence.receipt(s["hits"],s["sources"],refs,s["config"].get("evidence"),
                                       s.get("evidence",{}).get("trace",{}))
        turn=_commands(s["events"],next_key)
        for event,calls in results:
            event["next"]=next_key
            if len(turn)>1:
                event["next_tools"]=[c["function"]["name"] for c in turn]
            calls.emit(dict(type="step_end",key=event["key"],agent=event["agent"],name=event["title"],
                            summary=event["summary"],ms=event["ms"],status=event["status"],next=next_key))
        return s

    def resume(self,state,step):
        """Restore the state immediately before a selected step, without replaying calls."""
        if type(step) is not int or not 1<=step<=len(state["events"]):
            raise ValueError("Choose a recorded step to rerun.")
        step=state["events"][step-1].get("batch",step)
        result=self.start(state["question"],state["config"],state["memories"])
        result["resumed_at"]=step
        checkpoints=state.get("_checkpoints",{})
        if step>1:
            if str(step) not in checkpoints:
                raise ValueError("This saved step has no checkpoint. Start from step one.")
            result.update(deepcopy(checkpoints[str(step)]))
            result["events"]=deepcopy(state["events"][:step-1])
            result["_checkpoints"]=deepcopy({i:v for i,v in checkpoints.items() if int(i)<step})
        return result

    @staticmethod
    def trace(state):
        spans=[]
        for i,e in enumerate(state["events"],1):
            next_key=e["next"]
            first=e.get("batch",i)
            prior=state["events"][first-2] if first>1 else {}
            parents=[str(n) for n in range(prior.get("batch",first-1),first)] if prior else []
            handoff=({"step":next_key,"from":e["agent"],"to":ROLES[next_key][0]}
                     if next_key and not e.get("next_tools") and "batch" not in e else None)
            span=dict(id=str(i),name=e["title"],kind="agent",parents=parents,
                key=e["key"],agent=e["agent"],summary=e["summary"],method=e.get("method"),
                inputs=e.get("inputs",dict(question=state["question"],assigned=e["agent"])),
                outputs=e["output"],next=next_key,handoff=handoff,attempts=1,start_ms=e["start_ms"],
                ms=e["ms"],status=e.get("status","ok"),calls=e.get("calls",[]),
                resumable=i==1 or str(first) in state.get("_checkpoints",{}),
                reused=i<state.get("resumed_at",1))
            if "batch" in e:
                span["batch"]=first
            if span["status"]=="error":
                span["error"]=e["summary"]
            if e["key"] in ("retry","repair","audit"):
                prior={"retry":"search","repair":"write","audit":"audit"}[e["key"]]
                previous=next((a for a in reversed(spans) if a["key"]==prior),None)
                if previous:
                    span["retry_of"]=previous["id"]
            spans.append(span)
        return dict(result=state["answer"],duration=state["duration"],spans=spans,
                    evidence=state.get("evidence"),
                    question=state["question"],status=state["status"],error=state.get("error"))
