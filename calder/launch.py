"""Launch a saved, project-scoped definition against current business records."""
from . import storage

from . import designer, operations, providers, target_eval, teams, telemetry, usage


def _sources(result):
    # Keep the original numbering, even for answer sources that were not cited.
    return [{k: doc[k] for k in ("id", "title", "text")} for doc in result.get("sources", [])]


def _graph(run, brief=False):
    status = run["status"]
    info = dict(id=run["id"], kind="designer", target=run.get("origin", {}).get("target", ""),
                source=run["source"], name=run["spec"]["name"], question=run["question"],
                created=run["created"], ms=run["ms"], usage=run["usage"],
                status="failed" if status == "stopped" else status)
    if not brief:
        nodes = {n["id"]: n for n in run["spec"]["nodes"]}
        steps = []
        for event in run["events"]:
            node = nodes[event["id"]]
            out = run["outputs"][node["id"]]
            title = node.get("label") or designer.supervisor.TOOLS[node["kind"]][0]
            summary = out.get("status") or out.get("method") or node["kind"]
            if "hits" in out:
                summary += " · " + str(len(out["hits"])) + " matches"
            steps.append(dict(title=title, summary=summary, ms=event["ms"]))
        info.update(answer=run["answer"], sources=_sources(run), cited=run["cited"], steps=steps,
                    message=run.get("error", ""))
    return info


def _pick(row, *keys):
    return {k: row[k] for k in keys if k in row}


def _trace(info, version, config, spans):
    # This is a read-only projection. Do not transfer a workflow checkpoint
    # (including its full case, notes or private instructions) into the viewer.
    return dict({k: v for k, v in info.items() if k != "steps"},
                isAgent=True, isWorkflow=True, workflowKind=info["kind"], origin=info["name"],
                version=version, config=config, duration=info["ms"], result=info["answer"],
                error=info["message"] if info["status"] == "failed" else "", spans=spans)


def _model_call(uid, parent, row, outputs):
    call = dict(id=uid, parents=[parent], kind="model", name=row["model"], attempts=1,
                inputs=_pick(row, "profile", "model", "policy"), outputs=outputs, status=row["status"], ms=row["ms"])
    if row["status"] == "error":
        call["error"] = "Model request failed."
    return call


def _graph_trace(info, run):
    spec = run["spec"]
    nodes = {n["id"]: n for n in spec["nodes"]}
    spans = []
    by_node = {}
    for event, step in zip(run["events"], info["steps"]):
        uid = event["id"]
        node, out = nodes[uid], run["outputs"][uid]
        role = designer.supervisor.TOOLS[node["kind"]][0]
        outputs = _pick(out, "method", "tasks", "source", "models", "preferred", "facts", "revision",
                        "ranked", "reasons", "answer", "cited", "status", "error",
                        "strategy", "writer", "critic", "route", "agreed_refs")
        if "notes" in out:
            outputs["note_count"] = len(out["notes"])
        if "hits" in out:
            outputs["hits"] = [_pick(hit, "id", "title", "score") for hit in out["hits"]]
        if "sources" in out:
            outputs["sources"] = [d["id"] for d in out["sources"]]
        span = dict(id=uid, key=uid, kind="agent", agent=role, name=step["title"].strip() or role,
                    summary=step["summary"], parents=node["after"], inputs=dict(question=run["question"],
                    capability=node["kind"], after=node["after"]), outputs=outputs, calls=[],
                    start_ms=event["start"], ms=event["ms"], attempts=1, status="ok", resumable=False,
                    reused=event["reused"])
        if out.get("error"):
            span.update(status="error", error=out["error"])
        by_node[uid] = span
        spans.append(span)
    for i, row in enumerate(run["calls"], 1):
        uid = row["node"]
        response = _pick(row.get("response", {}), "model", "profile", "content", "usage", "cost_usd")
        call = _model_call(f"{uid}.model.{i}", uid, row, response)
        call["start_ms"] = row["start"]
        if uid in by_node:
            by_node[uid]["calls"].append(call)
        else:
            # A failed node may record a request but no node completion event.
            # Keep that measured request without inventing a duration for the node.
            call.update(parents=[p for p in nodes[uid]["after"] if p in by_node],
                        key=uid, agent=designer.supervisor.TOOLS[nodes[uid]["kind"]][0],
                        calls=[], resumable=False, summary=call.get("error") or row["status"])
            spans.append(call)
    config = _pick(spec, "name", "limit", "minimum", "hops", "adaptive", "models", "reasoning", "evidence", "limits")
    return _trace(info, run["version"], config, spans)


def _team_trace(info, state, rows):
    # The scheduler logs each visit independently, including repeat visits.
    # Only active durations are measured, not offsets across waits and reviews.
    ledger = {r["ordinal"]: r for r in rows}
    spans = []
    for i, (log, step) in enumerate(zip(state["history"], info["steps"]), 1):
        uid = str(i)
        calls = []
        for j, tool in enumerate(log["tools"], 1):
            inputs = dict(question=info["question"]) if tool["name"] in ("search", "graph", "memory") else {}
            calls.append(dict(id=f"{uid}.tool.{j}", name=tool["name"], kind="tool", parents=[uid],
                              inputs=inputs, outputs=dict(ids=tool["ids"]), attempts=1, ms=tool["ms"],
                              status="ok", summary=", ".join(tool["ids"]) or "No results"))
        # Older single-call journals have no explicit ordinal. A team agent
        # only requests a model after it has selected some evidence.
        ordinal = log.get("call_ordinal", 0)
        row = ledger.get(ordinal)
        if (row and log.get("agent") == row["role"] and log.get("profile") == row["profile"]
                and any(t["ids"] for t in log["tools"])):
            ledger.pop(ordinal)
            outputs = dict(usage=dict(prompt_tokens=row["prompt"], completion_tokens=row["completion"],
                                      total_tokens=row["total"]), cost_usd=row["cost_usd"])
            call = _model_call(f"{uid}.model", uid, row, outputs)
            call["summary"] = f'{row["total"]} tokens' if row["total"] is not None else row["status"]
            calls.append(call)
        inputs = _pick(log, "team", "depth", "visit", "kind", "profile")
        inputs["question"] = info["question"]
        outputs = _pick(log, "answer", "supported", "cited", "scores", "rule", "matched", "target",
                        "child", "seconds", "decision", "status")
        summary = step["summary"]
        if "matched" in log:
            summary = f'{log["rule"]} {"matched" if log["matched"] else "did not match"} → {log["target"]}'
        span = dict(id=uid, key=log.get("node", ""), name=step["title"], agent=step["title"],
                    kind="agent" if "agent" in log else "route", parents=[str(i-1)] if i > 1 else [],
                    inputs=inputs, outputs=outputs, calls=calls, at=log["at"], ms=log["ms"],
                    attempts=1, status="ok", summary=summary, resumable=False)
        if log.get("error"):
            span.update(status="error", error=log["error"])
        spans.append(span)
    return _trace(info, state["version"], _pick(state["root"], "name", "limit"), spans)


def _team(db, owner, project, key, row, brief, trace):
    created, status, payload = row
    state = teams.unpack(payload)
    origin = state.get("origin", {})
    result = state["result"] if status == "finished" else {}
    history = state["history"]
    message = ""
    if status == "finished" and result:
        status = "answered" if result["supported"] else "abstained"
    elif status in ("ready", "running"):
        status = "running"
    elif status == "review":
        message = "Open Team workflows to review this step and continue."
    elif status == "sleeping":
        message = "A timed wait is scheduled. Follow this run in Team workflows."
    else:
        message = "Run cancelled." if status == "cancelled" else "The team did not return an answer."
        if history:
            message = history[-1].get("error") or message
        status = "failed"
    rows = []
    if state["calls"]:
        usage_rows = db.execute(
            """SELECT ordinal,role,profile,model,prompt,completion,total,cost_usd,status,ms
               FROM calder_usage WHERE owner=%s AND project=%s AND engine='team' AND run=%s
               ORDER BY ordinal""", (owner, project, key))
        columns = [field.name for field in usage_rows.description]
        rows = [dict(zip(columns, r)) for r in usage_rows]
    info = dict(id=key, kind=origin.get("kind", "flow"), target=origin.get("target", ""),
                name=state["root"]["name"], source=state["source"], question=state["question"],
                status=status, created=created, usage=usage.report(rows), ms=sum(s["ms"] for s in history))
    if not brief:
        steps = []
        for log in history:
            title = log.get("agent") or log.get("label") or "Team step"
            tools = ", ".join(t["name"] for t in log["tools"])
            summary = log.get("error") or tools or log.get("child") or log.get("rule") or log["status"]
            steps.append(dict(title=title, summary=summary, ms=log["ms"]))
        info.update(answer=result.get("answer", ""), sources=_sources(result),
                    cited=result.get("cited", []), steps=steps, message=message)
    return _team_trace(info, state, rows) if trace else info


def _read(db, owner, project, key, brief=False, trace=False):
    row = db.execute("""SELECT created,status,payload FROM calder_team_runs
                        WHERE owner=%s AND project=%s AND id=%s""", (owner, project, key)).fetchone()
    if row:
        return _team(db, owner, project, key, row, brief, trace)
    run = designer.read(db, owner, project, key)["run"]
    info = _graph(run, brief)
    return _graph_trace(info, run) if trace else info


def handle(lab, owner, body):
    project = body.get("project")
    if not isinstance(project, str) or project not in lab.projects:
        raise ValueError("Select an available project.")
    operations.guard(owner, dict(action="read", project=project))
    action = body.get("action")
    with storage.connect(lab.database, owner=owner) as db, operations.bind(owner):
        if action == "index":
            return dict(targets=target_eval.targets(db, owner, project), profile_revision=providers.revision())
        if action == "history":
            keys = db.execute("""SELECT id,created FROM calder_team_runs WHERE owner=%s AND project=%s
                                 UNION ALL SELECT id,created FROM designer_runs WHERE owner=%s AND project=%s
                                 ORDER BY created DESC LIMIT 50""", (owner, project, owner, project)).fetchall()
            return dict(runs=[_read(db, owner, project, r[0], brief=True) for r in keys])
        if action in ("status", "trace"):
            info = _read(db, owner, project, teams.text(body.get("id"), 24), trace=action == "trace")
            if body.get("target") and info["target"] != body["target"]:
                raise ValueError("Run unavailable for this target.")
            return info
        if action != "run":
            raise ValueError("Choose a supported launch action.")

        # Only the question comes from the caller. Resolve instructions, tools,
        # routing and all assigned profiles from the immutable saved version.
        target, spec, _ = target_eval.get_target(db, owner, project, body.get("target"))
        if target["live_reason"]:
            raise ValueError(target["live_reason"])
        revision = providers.revision()
        if body.get("profile_revision") != revision:
            raise ValueError("Refresh the model profiles before starting a run.")
        remote = any(not p["local"] for p in target_eval.selected_profiles(target))
        if remote and body.get("allow_remote") is not True:
            raise ValueError("Confirm remote model use before starting this run.")
        request = dict(project=project, question=body.get("question"), spec=spec, source="project",
                       profile_revision=revision, allow_remote=remote)
        origin = dict(kind=target["kind"], target=target["id"])
        if target["kind"] == "designer":
            with telemetry.measure(lab.database, owner, project, "designer"):
                run = designer.handle(lab, owner, dict(request, action="execute"), telemetry.event, origin=origin)
                telemetry.event(dict(type="result", run=run))
                return _graph(run)
        job = teams.start(lab, db, owner, project, request, origin=origin)
        return _read(db, owner, project, job["id"])
