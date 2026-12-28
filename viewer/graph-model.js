// One read-only adapter for the studio, local trace files and standalone networks.
(function (root) {
  "use strict";

  const MAX_NODES = 1000, MAX_EDGES = 4000;
  const record = v => v !== null && typeof v === "object" && !Array.isArray(v);
  const nonempty = v => typeof v === "string" && v.trim() !== "";
  const assert = (ok, message) => { if (!ok) throw new Error(message); };

  function modes(run) {
    if (Array.isArray(run)) return ["workflow"];
    if (!record(run)) return [];
    const options = [];
    if (Array.isArray(run.spans)) {
      if (run.spans.some(s => s?.kind === "rank" || s?.kind === "policy")) options.push("evidence");
      options.push("steps");
      if (run.spans.some(s => Array.isArray(s?.calls) && s.calls.length)) options.push("tools");
    }
    if (Array.isArray(run.decision?.nodes) ||
        (Array.isArray(run.nodes) && !("edges" in run) && Array.isArray(run.nodes[0]?.exits))) {
      options.push("workflow");
    }
    if (Array.isArray(run.nodes) && Array.isArray(run.edges)) options.push("network");
    return options;
  }

  function id(value, name) {
    assert(nonempty(value) || Number.isFinite(value), name + " needs a nonempty string or numeric ID.");
    return String(value);
  }

  function list(value, name, cap) {
    assert(Array.isArray(value), name + " must be an array.");
    assert(value.length <= cap, name + " exceeds the limit of " + cap + ".");
    return value;
  }

  function build(run, mode = modes(run)[0]) {
    assert(modes(run).includes(mode),
      "Choose an available view. Supply a run with spans, a workflow description, or a network with nodes and edges.");
    const nodes = [], edges = [];
    const byId = new Map();

    function node(key, label, kind, detail, summary, active) {
      assert(nodes.length < MAX_NODES, "A graph can contain at most 1000 nodes.");
      assert(!byId.has(key), "Duplicate node ID “" + key + "”.");
      assert(nonempty(label), "Node “" + key + "” needs a text label.");
      assert(nonempty(kind), "Node “" + key + "” needs a text kind.");
      const item = {id: key, label, kind, detail, summary};
      if (typeof active === "boolean") item.active = active;
      nodes.push(item);
      byId.set(key, item);
    }

    function edge(source, target, label = "", active) {
      assert(edges.length < MAX_EDGES, "A graph can contain at most 4000 edges.");
      for (const key of [source, target]) {
        assert(byId.has(key), "Edge refers to missing node “" + key + "”.");
      }
      assert(typeof label === "string", "Edge labels must be text.");
      const item = {source, target, label};
      if (typeof active === "boolean") item.active = active;
      edges.push(item);
      return item;
    }

    function steps() {
      list(run.spans, "Spans", MAX_NODES).forEach((s, i) => {
        assert(record(s), "Expected an object for step " + (i + 1) + ".");
        const key = id(s.id, "Step " + (i + 1));
        const timing = Number.isFinite(s.ms) ? s.ms + " ms" : "";
        const attempts = s.attempts > 1 ? s.attempts + " attempts" : "";
        const summary = [timing, attempts].filter(Boolean).join(" · ") || s.kind || "Step";
        node(key, s.name, s.kind ?? "tool", s, summary);
      });
      // Resolve all references before auxiliary evidence nodes can be assigned.
      for (const s of run.spans) {
        for (const parent of list(s.parents, "Parents of " + s.id, MAX_EDGES)) {
          edge(id(parent, "Parent of " + s.id), String(s.id), "input");
        }
      }
    }

    function tools() {
      for (const step of run.spans) {
        for (const call of list(step.calls ?? [], "Calls of " + step.id, MAX_NODES)) {
          assert(record(call), "Expected a tool invocation.");
          const key = id(call.id, "Invocation");
          const timing = Number.isFinite(call.ms) ? call.ms + " ms" : "";
          const detail = {...call, parent: step.id};
          node(key, call.name, call.kind ?? "tool", detail,
            [call.status, timing, step.agent || step.name].filter(Boolean).join(" · "));
          edge(String(step.id), key, call.kind === "model" ? "model request" : "calls");
        }
      }
    }

    function evidence() {
      const rank = run.spans.find(s => s.kind === "rank");
      const context = run.spans.find(s => s.kind === "context" || s.name === "Select excerpts");
      const policy = run.spans.find(s => s.kind === "policy");
      const sources = list(run.sources ?? rank?.outputs?.sources ?? [], "Sources", MAX_NODES);
      const checks = list(run.checks ?? policy?.inputs?.checks ?? [], "Checks", MAX_NODES);
      const parser = run.spans.find(s => s.kind === "parser");
      const cited = new Set(list(run.citations ?? parser?.outputs?.citations ?? [], "Citations", MAX_EDGES));
      for (const n of cited) {
        assert(Number.isInteger(n) && n >= 1 && n <= sources.length, "A citation refers to an unavailable source.");
      }
      assert(!sources.length || rank, "Ranked sources require a rank step.");
      assert(!checks.length || policy, "Case checks require a policy step.");
      const unique = key => {
        let candidate = key, next = 2;
        while (byId.has(candidate)) candidate = key + ":" + next++;
        return candidate;
      };
      sources.forEach((source, i) => {
        const n = i + 1;
        assert(record(source), "Expected an object for source " + n + ".");
        const key = unique("source:" + n);
        const title = source.title ?? source.id ?? ("Source " + n);
        assert(nonempty(title) || Number.isFinite(title), "Source " + n + " needs a title or ID.");
        const status = cited.has(n) ? "Cited" : "Ranked";
        const summary = status + (Number.isFinite(source.score) ? " · " + source.score + " score" : "");
        node(key, "[" + n + "] " + title, "source", {...source, rank: n, cited: cited.has(n)}, summary, cited.has(n));
        edge(String(rank.id), key, "rank " + n);
        if (cited.has(n) && context) edge(key, String(context.id), "cited [" + n + "]", true);
      });
      checks.forEach((check, i) => {
        assert(record(check), "Expected an object for check " + (i + 1) + ".");
        const key = unique("check:" + (i + 1));
        node(key, check.name, "check", check, String(check.value ?? check.level ?? "Check"), check.level === "warn");
        edge(key, String(policy.id), "check");
      });
    }

    function workflow() {
      const flow = Array.isArray(run) ? {nodes: run} : run.decision ?? run;
      const definitions = list(flow.nodes, "Workflow nodes", MAX_NODES);
      const exits = new Map();
      for (const step of definitions) {
        assert(record(step) && nonempty(step.name), "Each workflow step needs a name.");
        const destinations = list(step.exits, "Exits of " + step.name, MAX_EDGES);
        const cursor = step.name === flow.cursor;
        const kind = step.wait ? "wait" : "workflow";
        const summary = cursor ? "Current step" : step.wait ? "Wait for an event" :
          destinations.length ? destinations.length + (destinations.length === 1 ? " exit" : " exits") : "End";
        node(step.name, step.name, kind, {...step, cursor}, summary, cursor);
        exits.set(step.name, new Map());
      }
      if (flow.cursor != null) assert(byId.has(flow.cursor), "Workflow cursor points to an unknown step.");
      for (const step of definitions) {
        const targets = exits.get(step.name);
        for (const destination of step.exits) {
          assert(nonempty(destination), "Workflow destinations must be step names.");
          const link = edge(step.name, destination, step.wait ? "resume" : "next", false);
          if (!targets.has(destination)) targets.set(destination, []);
          targets.get(destination).push(link);
        }
      }
      for (const entry of list(flow.trace ?? [], "Workflow trace", MAX_EDGES)) {
        assert(record(entry) && byId.has(entry.node), "Workflow trace contains an unknown step.");
        byId.get(entry.node).active = true;
        if (entry.next == null) continue;
        const links = exits.get(entry.node).get(entry.next);
        assert(links, "Workflow trace contains an undeclared transition from “" + entry.node + "”.");
        byId.get(entry.next).active = true;
        for (const link of links) link.active = true;
      }
    }

    function network() {
      list(run.nodes, "Nodes", MAX_NODES).forEach((item, i) => {
        assert(record(item), "Expected an object for node " + (i + 1) + ".");
        const key = id(item.id, "Node " + (i + 1));
        const summary = typeof item.summary === "string" ? item.summary : "";
        node(key, item.label ?? key, item.kind ?? "node", item, summary, item.active);
      });
      list(run.edges, "Edges", MAX_EDGES).forEach((item, i) => {
        assert(record(item), "Expected an object for edge " + (i + 1) + ".");
        const name = "Edge " + (i + 1);
        edge(id(item.source, name + " source"), id(item.target, name + " target"), item.label, item.active);
      });
    }

    if (mode === "network") network();
    else if (mode === "workflow") workflow();
    else {
      steps();
      if (mode === "evidence") evidence();
      if (mode === "tools") tools();
    }
    assert(nodes.length, "The selected graph contains no nodes.");
    return {nodes, edges};
  }

  const api = Object.freeze({modes, build});
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.GraphModel = api;
})(globalThis);
