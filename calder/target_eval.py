"""Select saved Designer versions and run them against frozen evaluation suites."""
import json
from time import perf_counter_ns

from . import evidence, lmstudio, operations, providers, supervisor, teams
from .judging import judge
from .runtime import configuration


def _specs(db, owner, project, uid=None):
    """Match the scope of the builder. Never accept a client-supplied definition."""
    operations.guard(owner, dict(action="read", project=project))
    for table, kind, limit in (("calder_team_specs", "kind", 200), ("designer_versions", "'designer'", 50)):
        sql = f"SELECT id, {kind}, name, created, spec FROM {table} WHERE owner=%s AND project=%s"
        if uid is None:
            yield from db.execute(sql + " ORDER BY created DESC LIMIT %s", (owner, project, limit))
        else:
            yield from db.execute(sql + " AND id=%s", (owner, project, uid))


def _resolve(db, owner, project, row):
    uid, kind, name, created, raw = row
    target = dict(id=uid, kind=kind, name=name, version=created, profiles=[], reason="", live_reason="")
    unavailable = ""
    if kind == "designer":
        root, _ = supervisor.validate(json.loads(raw))
        items = {}
        profiles = supervisor.profile_ids(root)
        primary = lmstudio.primary_id() if root["evidence"]["hyde"] else ""
        if primary:
            profiles.add(primary)
        enabled = [k for k in ("hyde", "neural", "cross_encoder") if root["evidence"][k]]
        if enabled:
            caps = evidence.capabilities()
            if any(not caps[k] for k in enabled):
                unavailable = "Enable the local retrieval models saved in this graph."
            if "hyde" in enabled and not primary and lmstudio.chat_profiles():
                unavailable = "Choose a primary chat model in Settings → Models to use HyDE."
    else:
        if kind == "agent":
            root = teams.flow(dict(name=name, nodes=[dict(id="answer", kind="agent", ref=uid, yes="end")]))
        else:
            root = teams.flow(json.loads(raw))
        items = teams.snapshot(db, owner, project, root)
        agents = [item["spec"] for item in items.values() if item["kind"] == "agent"]
        profiles = {a["model"] for a in agents if a["model"]}
        flows = [root] + [item["spec"] for item in items.values() if item["kind"] == "flow"]
        if any("mcp" in a["tools"] for a in agents):
            unavailable = "Run MCP tools in Team workflows."
        elif operations.restricted(owner, project) and any("record" in a["tools"] for a in agents):
            unavailable = "Case summaries are unavailable for restricted projects."
        elif any(n["kind"] in ("review", "wait") for f in flows for n in f["nodes"]):
            target["reason"] = "Frozen suites cannot pause for a review or timed wait."
        elif any("memory" in a["tools"] for a in agents):
            target["reason"] = "Frozen suites cannot use live memory."
    target["profiles"] = sorted(profiles)
    if any(providers.resolve(key) is None for key in profiles):
        unavailable = "A saved model is unavailable. Save a new version with an available profile."
    if unavailable:
        target["reason"] = target["live_reason"] = unavailable
    return target, root, items


def targets(db, owner, project):
    """Metadata only. Do not send prompts, credentials or tool arguments to the picker."""
    return [_resolve(db, owner, project, row)[0] for row in _specs(db, owner, project)]


def get_target(db, owner, project, uid):
    """Resolve an owned, immutable ID and pin the versions of every dependency."""
    row = next(_specs(db, owner, project, teams.text(uid, 24)), None)
    if not row:
        raise ValueError("Choose a saved agent or workflow from this project.")
    return _resolve(db, owner, project, row)


def _capacity(agent):
    # Each retrieval tool uses the saved cutoff. The team writer deduplicates and takes ten.
    return min(10, sum(1 if k == "record" else agent["limit"] for k in agent["tools"]))


def selected_profiles(target):
    """Resolve saved bindings even when a remaining singleton uses its alias in the picker."""
    profiles = [providers.resolve(key) for key in target["profiles"]]
    if any(p is None for p in profiles):
        raise ValueError("A saved model is unavailable. Save a new version with an available profile.")
    return profiles


def prepare(db, owner, project, snapshot, body):
    """Pin the complete graph, then start each question with empty execution state."""
    target, root, items = get_target(db, owner, project, body.get("target"))
    if target["reason"]:
        raise ValueError(target["reason"])
    operations.require(owner, "evaluation")
    operations.require(owner, "run")
    if target["kind"] != "designer":
        teams.policies(owner, project, items)
    revision = providers.revision()
    if target["profiles"] and body.get("profile_revision") != revision:
        raise ValueError("Model profiles changed. Refresh your selection before evaluating.")
    profiles = selected_profiles(target)
    if profiles or any(root.get("evidence", {}).get(k) for k in ("neural", "cross_encoder")):
        operations.require(owner, "model")
    if any(not p["local"] for p in profiles) and body.get("allow_remote") is not True:
        raise ValueError("Explicitly allow remote model use for this evaluation.")
    frozen = operations.case(owner, project, snapshot)
    if len(frozen["docs"]) != len(snapshot["docs"]):
        raise ValueError("The suite contains sources outside the current access policy.")
    config = configuration(dict(model=bool(profiles)))
    config["profiles"] = target["profiles"]
    if target["kind"] == "designer":
        config.update({key: root[key] for key in ("limit", "minimum", "hops", "evidence", "models", "reasoning")})
        from . import usage
        config["latency"]=usage.route_latency(db,owner,project,root)
    else:
        config["limit"] = max(_capacity(s["spec"]) for s in items.values() if s["kind"] == "agent")

    def evaluate(case):
        with operations.bind(owner):
            if target["kind"] == "designer":
                return _graph(frozen, root, case, config, revision)
            return _execute(db, owner, project, frozen, root, items, case, config, target["kind"], revision)

    return target, ", ".join(p["model"] for p in profiles), config, evaluate


def _execute(db, owner, project, frozen, root, items, case, config, mode, revision):
    # Only the question reaches the team. Labels are applied after the graph terminates.
    state = dict(question=case["question"], source="suite", version=frozen.get("version"),
                 items=items, case=frozen, current=root["nodes"][0]["id"], stack=[],
                 flow="root", root=root, history=[], result={}, visits={}, counts={}, tips="",
                 calls=0, used=0, spent=0, profile=revision, mcp=None)
    started = perf_counter_ns()
    charges, steps, observed = [], [], set()
    status, error, terminal_agent = "ready", "", None
    while status == "ready":
        log = dict(tools=[])
        before = perf_counter_ns()
        try:
            status, _ = teams.step(db, owner, project, state, log, charges)
        except ValueError as exc:
            status = "failed"
            error = str(exc) if isinstance(exc, (supervisor.Stop, providers.CompletionLimit)) else "The saved agent step failed."
        elapsed = round((perf_counter_ns() - before) / 1e6, 4)
        state["history"].append(log)
        tools = [tool["name"] for tool in log["tools"]]
        observed.update(tools)
        if "ref" in log:
            terminal_agent = state["items"][log["ref"]]["spec"]
            if status != "failed" and state["result"].get("sources"):
                observed.add("write")
                if state["result"].get("supported") or state["result"]["answer"] == "Claim verification failed.":
                    observed.add("audit")
        summary = ", ".join(tools) or log.get("child") or log.get("rule") or status
        if "target" in log:
            summary += " → " + log["target"]
        steps.append(dict(key=log.get("kind", "step"), agent=log.get("agent", state["root"]["name"]),
                          title=log.get("label", "Team step"), summary=summary, ms=elapsed,
                          node=log.get("node"), tools=log["tools"], profile=log.get("profile", "")))
    elapsed = round((perf_counter_ns() - started) / 1e6, 4)
    result = state["result"] if status == "finished" else {}
    if not result and not error:
        error = "The workflow ended without a final agent response."
    sources = result.get("sources", [])
    offered = [s["id"] for s in sources]
    budget = sum(1800 if tool == "record" else 4700 for tool in terminal_agent["tools"]) if terminal_agent else 0
    receipt = dict(retrieved=offered, offered=offered, cited=result.get("cited", []),
                   used=sum(len(s["text"]) for s in sources), budget=budget,
                   trace=dict(steps=[s["tools"] for s in steps], source="Final agent"))
    outcome = "failed" if error else "answered" if result["supported"] else "abstained"
    response = dict(status=outcome, error=error, method=mode, answer=result.get("answer", ""),
                    hits=sources, sources=sources, evidence=receipt)
    cutoff = _capacity(terminal_agent) if terminal_agent else config["limit"]
    return _score(case, dict(config, limit=cutoff), response, elapsed, steps, charges, observed)


def _graph(frozen, spec, case, config, revision):
    """Use the saved graph, including its own budgets, on a clean workspace per question."""
    if revision != providers.revision():
        raise ValueError("Model profiles changed. Refresh your selection before evaluating.")
    # No live notes, learned routes, prior checkpoints or feedback enter the benchmark.
    working = dict(notes=[], patterns=[], preferred="", latency=config.get("latency",{}))
    run = supervisor.run(case["question"], frozen, spec, working)
    nodes = {n["id"]: n for n in spec["nodes"]}
    steps, observed = [], set()
    merged = {}
    for event in run["events"]:
        uid, kind = event["id"], event["kind"]
        out = run["outputs"][uid]
        if not out.get("error"):
            observed.add(kind)
        if kind == "reconcile":
            merged = out
        if kind == "verify" and out.get("reviews"):
            observed.add("audit")
        role, label = supervisor.TOOLS[kind]
        summary = out.get("status") or out.get("method") or label
        if out.get("error"):
            summary = "The specialist could not complete this step."
        steps.append(dict(node=uid, key=kind, agent=role, title=nodes[uid].get("label") or label,
                          summary=summary, ms=event["ms"]))
    ranked = merged.get("ranked", [])
    hits = [dict(id=uid, score=merged["scores"][uid]) for uid in ranked]
    sources = run["sources"]
    proposals = [{k: p[k] for k in ("agent", "method", "ids")} for p in merged.get("proposals", [])]
    receipt = dict(retrieved=ranked, offered=[s["id"] for s in sources], cited=run["cited"],
                   used=sum(len(s["text"]) for s in sources), budget=spec["evidence"]["budget"],
                   trace=dict(proposals=proposals, method=run["method"]))
    status = run["status"] if run["status"] in ("answered", "abstained") else "failed"
    response = dict(method="designer", status=status, answer=run["answer"], sources=sources,
                    evidence=receipt, hits=hits, error="The saved graph failed or reached its execution budget.")
    retries = sum(m["kind"] in ("revision request", "replan") for m in run["messages"])
    return _score(case, config, response, run["ms"], steps, run["rows"], observed, retries)


def _score(case, config, response, elapsed, steps, charges, observed, retries=0):
    from .experiments import _row

    # Saved workflows have no built-in team plan. Credit only actual tool invocations.
    judgment = judge(dict(case, required_tools=[]), response)
    judgment["retries"] = retries
    required = set(case.get("required_tools", []))
    if required:
        judgment["tools"] = len(required & observed) / len(required)
        if required - observed:
            judgment["issues"].append("Missing required tools " + ", ".join(sorted(required - observed)))
            judgment["completed"] = False
    if response["answer"] == "Claim verification failed.":
        judgment["issues"].append("The final agent could not verify its claims.")
        judgment["completed"] = False
    return _row(case, config, response, elapsed, judgment, steps, charges)
