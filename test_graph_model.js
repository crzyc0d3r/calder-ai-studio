"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const {build, modes} = require("./viewer/graph-model.js");

function span(id, name, kind, parents = []) {
  return {id, name, kind, parents, ms: 0.25, attempts: 1};
}

function evidenceRun() {
  const sources = [
    {id: "A", title: "Dispatch policy", text: "Reserve both machines.", score: 78},
    {id: "B", title: "Freight", text: "Rates apply.", score: 44},
  ];
  const checks = [
    {name: "Spare units", level: "ok", value: "2", detail: "Both are available."},
    {name: "Limit", level: "warn", value: "$330", detail: "Review required."},
  ];
  return {
    spans: [
      span("1", "Read question", "input"),
      span("2.search", "Find", "search", ["1"]),
      {...span("2.rank", "Rerank", "rank", ["2.search"]), outputs: {sources}},
      span("2.record", "Load", "record", ["1"]),
      {...span("2.policy", "Verify", "policy", ["2.record"]), inputs: {checks}},
      span("3.route", "Gate", "route", ["2.rank", "2.policy"]),
      span("3.context", "Select excerpts", "context", ["3.route"]),
      {...span("3.parser", "Check citations", "parser", ["3.context"]), outputs: {citations: [1]}},
    ],
    sources, checks, citations: [1],
    decision: {
      nodes: [
        {name: "Read", exits: ["Check"], wait: false},
        {name: "Check", exits: ["Hold", "Post"], wait: false},
        {name: "Hold", exits: ["Check"], wait: true},
        {name: "Post", exits: [], wait: true},
      ],
      cursor: "Hold",
      trace: [{node: "Read", next: "Check"}, {node: "Check", next: "Hold"}],
    },
  };
}

function validGraph(graph) {
  const seen = new Set();
  for (const node of graph.nodes) {
    assert.equal(typeof node.id, "string");
    assert.ok(!seen.has(node.id));
    seen.add(node.id);
    assert.equal(typeof node.label, "string");
    assert.equal(typeof node.kind, "string");
    assert.equal(typeof node.summary, "string");
    assert.equal(typeof node.detail, "object");
    assert.ok(node.detail);
  }
  for (const link of graph.edges) {
    assert.ok(seen.has(link.source) && seen.has(link.target));
    assert.equal(typeof link.label, "string");
  }
  return graph;
}

test("classic script and CommonJS expose the same two methods", () => {
  const browser = {};
  vm.runInNewContext(fs.readFileSync(require.resolve("./viewer/graph-model.js"), "utf8"), browser);
  assert.deepEqual(Object.keys(browser.GraphModel).sort(), ["build", "modes"]);
  const data = evidenceRun();
  assert.equal(JSON.stringify(browser.GraphModel.build(data)), JSON.stringify(build(data)));
});

test("studio runs include evidence first and preserve ordered view choices", () => {
  const run = evidenceRun();
  assert.deepEqual(modes(run), ["evidence", "steps", "workflow"]);
  assert.deepEqual(modes({...run, nodes: [], edges: []}), ["evidence", "steps", "workflow", "network"]);
  assert.deepEqual(build(run), build(run, "evidence"));
  assert.deepEqual(modes(null), []);
  assert.deepEqual(modes({}), []);
  assert.throws(() => build({}), /available view/);
  assert.throws(() => build(run, "other"), /available view/);
});

test("engine files follow actual fan-out and fan-in parents without auxiliary nodes", () => {
  const trace = JSON.parse(fs.readFileSync(require.resolve("./viewer/example.json"), "utf8"));
  assert.deepEqual(modes(trace), ["steps"]);
  const {nodes, edges} = validGraph(build(trace));
  assert.deepEqual(nodes.map(n => n.id), trace.spans.map(s => s.id));
  assert.deepEqual(nodes.map(n => n.kind), trace.spans.map(s => s.kind));
  assert.deepEqual(edges.map(e => [e.source, e.target]), trace.spans.flatMap(s => s.parents.map(p => [p, s.id])));
});

test("cited and uncited sources, policy checks and execution steps stay distinct", () => {
  const data = evidenceRun();
  const before = JSON.stringify(data);
  const {nodes, edges} = validGraph(build(data));
  const source = nodes.filter(n => n.kind === "source");
  const checks = nodes.filter(n => n.kind === "check");
  assert.equal(nodes.length, data.spans.length + 4);
  assert.equal(source.length, 2);
  assert.equal(source[0].detail.text, data.sources[0].text);
  assert.deepEqual(source.map(n => n.active), [true, false]);
  assert.deepEqual(checks.map(n => n.active), [false, true]);
  assert.deepEqual(edges.filter(x => x.source === "2.rank" && x.target !== "3.route").map(x => x.target),
                   source.map(n => n.id));
  assert.deepEqual(edges.filter(x => x.target === "3.context").map(x => x.source), ["3.route", source[0].id]);
  for (const check of checks) assert.ok(edges.some(e => e.source === check.id && e.target === "2.policy"));
  assert.equal(JSON.stringify(data), before);
  delete data.sources;
  delete data.citations;
  delete data.checks;
  assert.deepEqual(build(data), {nodes, edges});
});

test("a withheld answer keeps only the recorded path and checks", () => {
  const data = evidenceRun();
  data.spans.splice(-2, 2, span("3.stop", "Withhold answer", "stop", ["3.route"]));
  data.sources = data.citations = [];
  data.spans[2].outputs.sources = [];
  const {nodes, edges} = validGraph(build(data));
  assert.ok(nodes.some(n => n.kind === "stop"));
  assert.ok(nodes.some(n => n.kind === "check"));
  assert.ok(nodes.every(n => !["context","source","parser"].includes(n.kind)));
  assert.ok(edges.some(e => e.source === "3.route" && e.target === "3.stop"));
});

test("workflow preserves cycles, dormant exits, cursor, and visited transitions", () => {
  const data = evidenceRun();
  const {nodes, edges} = validGraph(build(data, "workflow"));
  assert.deepEqual(nodes.map(n => n.kind), ["workflow", "workflow", "wait", "wait"]);
  assert.deepEqual(nodes.map(n => n.active), [true, true, true, false]);
  assert.equal(nodes.find(n => n.detail.cursor).id, "Hold");
  assert.deepEqual(edges.map(e => [e.source, e.target, e.active]), [
    ["Read","Check",true], ["Check","Hold",true], ["Check","Post",false], ["Hold","Check",false],
  ]);
  const plain = data.decision.nodes;
  assert.deepEqual(modes(plain), ["workflow"]);
  assert.deepEqual(build(plain), build({nodes:plain}));
  assert.ok(build(plain).edges.every(e => !e.active));
  assert.deepEqual(build(data.decision), {nodes,edges});
});

test("special IDs are opaque, numeric IDs normalize and loops are retained", () => {
  const ids = ["constructor", "__proto__", "toString", "a/b", "x:y", "a b", "雪", 0];
  const data = {
    nodes: ids.map(id => ({id, label: String(id)})),
    edges: ids.map((source,i) => ({source, target: i ? ids[i-1] : source})),
  };
  data.nodes[0].kind = "customer";
  data.edges[0].label = "self";
  assert.deepEqual(modes(data), ["network"]);
  const {nodes, edges} = validGraph(build(data));
  assert.equal(nodes[0].kind, "customer");
  assert.equal(nodes.at(-1).id, "0");
  assert.equal(edges[0].label, "self");
  assert.equal(edges[1].label, "");
  assert.equal(edges.length, ids.length);
});

test("generated IDs avoid collisions with recorded span IDs", () => {
  const data = evidenceRun();
  data.spans.push(span("source:1", "Other", "tool"), span("check:2", "More", "tool"));
  validGraph(build(data));
  data.spans[0].parents = ["source:2"];
  assert.throws(() => build(data), /missing node/);
});

test("rejects duplicates, broken references, malformed graph entries and bad citations", () => {
  const data = evidenceRun();
  data.citations = [3];
  assert.throws(() => build(data), /citation/);
  data.decision.cursor = "absent";
  assert.throws(() => build(data,"workflow"), /cursor/);
  data.decision.cursor = "Hold";
  data.decision.trace[0].next = "Post";
  assert.throws(() => build(data,"workflow"), /transition/);
  assert.throws(() => build([{name:"A", exits:["B"]}]), /missing node/);
  assert.throws(() => build({spans:[null]}), /step 1/);
  assert.throws(() => build({spans:[span("a","A","tool", "oops")]}), /Parents/);
  assert.throws(() => build({nodes:[{id:0}, {id:"0"}], edges:[]}), /Duplicate/);
  assert.throws(() => build({nodes:[{id:""}], edges:[]}), /nonempty/);
  assert.throws(() => build({nodes:[{id:1}], edges:[{source:1,target:2}]}), /missing node/);
  assert.throws(() => build({nodes:[], edges:[]}), /no nodes/);
});

test("caps apply to imported and generated networks including auxiliary nodes", () => {
  const nodes = Array.from({length:1000}, (_,id) => ({id}));
  const edges = Array.from({length:4000}, (_,i) => ({source:i%1000,target:(i+1)%1000}));
  validGraph(build({nodes,edges}));
  assert.throws(() => build({nodes:[...nodes,{id:1000}],edges}), /1000/);
  assert.throws(() => build({nodes,edges:[...edges,edges[0]]}), /4000/);
  const data = evidenceRun();
  data.sources = Array(1000).fill(data.sources[0]);
  assert.throws(() => build(data), /1000/);
  assert.throws(() => build([{name:"A",exits:Array(4001).fill("A")}]), /4000/);
});

test("tool graphs keep parent calls separate and resolve every execution edge", () => {
  const a = span("1", "Plan", "agent");
  const b = span("2", "Search", "agent", ["1"]);
  b.calls = [
    {id:"2.1",name:"documents.search",kind:"tool",ms:0.09,inputs:{mode:"dense"},outputs:{results:[]}},
    {id:"2.2",name:"model.schedule",kind:"model",ms:0.14,status:"error"},
  ];
  const trace = {spans:[a,b]};
  assert.deepEqual(modes(trace), ["steps","tools"]);
  const graph = build(trace, "tools");
  assert.equal(graph.nodes.length, 4);
  assert.equal(graph.nodes[2].detail.inputs.mode, "dense");
  assert.equal(graph.nodes[2].detail.parent, "2");
  assert.equal(graph.nodes[3].detail.status, "error");
  assert.deepEqual(graph.edges.map(e=>[e.source,e.target]), [["1","2"],["2","2.1"],["2","2.2"]]);
  assert.equal(build(trace,"steps").nodes.length,2);
  b.calls[0].id = "1";
  assert.throws(()=>build(trace,"tools"),/Duplicate/);
});
