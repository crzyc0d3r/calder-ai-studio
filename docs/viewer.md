# Read a trace and explore its graph

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · BidForge → Playground → Product Ask chain

A **trace** records what happened during a run. Use it to answer three questions. Which records did Calder find? Which ones reached the writer? Which ones did the answer cite?

## Follow one answer

1. In **BidForge → Playground**, run the product chain with the question *Can we guarantee four-hour service at all hotels?* Choose **Run chain → Inspect trace**.
2. Open **Communication → Messages**. Select **Apply ranking rules** and expand the returned candidates. Look for each document’s score and the reason Calder kept or dropped it.
3. Switch to **Sequence**. A solid arrow shows a request and a dashed arrow shows the result. Select an arrow to inspect the data. Use **Trace** to see nested calls and relative timing. All three views keep the same event selected. Click a tool call for its arguments, returned value or error.
4. Switch to **Graph → Evidence network** and select a source. Check whether its path leads to a citation. For traces with nested calls, choose **Tool calls** and select **Inspect exchange** on a call to return to the conversation.

**What to look for.** In the initial case, two hotels fall outside the service area. Check that the response about service coverage cites the relevant record. A high search score alone cannot establish that the answer used it.

![A saved SupplyPilot run showing the investigation steps and their recorded exchanges](screens/trace.png)

## Inspect a saved run or start a new one

Open **Observability → Traces → Graph** and choose a project. The graph uses the current case or the copy of the records attached to the run you opened in **Observability → Runs**.

| Action | What happens |
| --- | --- |
| Explore the graph or choose **Replay** | Inspect recorded events without changing the case or calling a model. |
| **Run project agents** from a chain trace | Run the project agents against the same question, eligible documents, trial passages, facts and checks. Inspect `documents.search` to see the returned records. |
| **Rerun from step** on an eligible agent trace | Reuse earlier results and run the remaining steps on a new branch. This can incur model charges. |
| **Export** | Save the trace as JSON. It can contain whole documents, prompts, tool inputs and model replies. Use synthetic data and check the file before sharing. |

## Choose what to inspect

| Graph data | What you see |
| --- | --- |
| Evidence network | Steps, retrieved sources and business checks. Dashed lines connect evidence to the chain. A highlighted link from a source to the excerpts marks a citation. |
| Execution steps | Only steps that ran, with their dependencies. |
| Tool calls | Steps plus nested calls, when the trace has them. |
| Workflow | Every possible transition, including loops. Teal edges show the last transition when a saved checkpoint is available. |
| Network | Your own labeled nodes and arrows from a JSON file. |

## Choose a layout

The data stays the same when you switch layouts. Calder keeps your selection and clears manual positions.

| Layout | Use it to see |
| --- | --- |
| Force | Clusters. Linked nodes pull together while other nodes repel each other. Collision handling and damping help them settle. Drag a node to pin it and choose **Unpin** to release it. Larger graphs settle before drawing. Above 180 nodes, movement pauses during dragging. |
| Layered | Dependencies from left to right. A backward arrow can indicate a loop. |
| Radial | How many links separate each node from a highly connected node in its group, ignoring arrow direction. |
| Circle | Nodes in input order, evenly spaced around a ring. |

**Find a node** searches names, IDs and kinds. Select one to inspect its data or follow a link. **Isolate neighbors** keeps just that node and its direct connections. **Show all** brings the rest back.

Drag the background to pan. Pinch, use the mouse wheel or press **+** and **−** to zoom. With the plot focused, use the arrow keys to pan and **0** to fit. Press **Enter** on a focused node to inspect it. **Escape** exits expanded mode. The percentage button fits the graph. The reset arrow restores the layout and removes pins.

**SVG** exports the displayed network with its manual positions, including nodes outside the current zoom window. The export includes visible labels and node summaries. Treat it and exported JSON as case data. Crowded labels can be hidden at small scales. Zoom in or use search for the full names.

## Open a file without running Calder

Open [viewer/trace.html](../viewer/trace.html) from your local copy of the repository. Select **Open a JSON file** and choose [example.json](../viewer/example.json) for the [fulfillment chain](chains.md#build-a-fulfillment-check) or [workflow.json](../viewer/workflow.json) for a purchase paused for approval. Both examples run offline. The file stays in your browser.

## Supply your own data

The importer accepts the result of `chain.invoke(...)`, a Studio trace, the list returned by `Graph.describe()`, or a workflow object containing `nodes` and optionally `trace` and `cursor`. For an independent network, save JSON in this format.

```json
{
  "nodes": [
    {"id": "order", "label": "Purchase order"},
    {"id": "receipt", "label": "Goods received"},
    {"id": "review", "label": "Review variance", "kind": "route"}
  ],
  "edges": [
    {"source": "order", "target": "review", "label": "ordered"},
    {"source": "receipt", "target": "review", "label": "received"}
  ]
}
```

Each ID must be unique after conversion to text. An edge must reference existing nodes. Files are limited to 10 MB, 1,000 nodes and 4,000 edges. The viewer uses native browser APIs and SVG. Running the optional layout and model tests requires a local Node.js runtime with the built-in test runner.

```sh
node --test test_graph_layout.js test_graph_model.js
```
