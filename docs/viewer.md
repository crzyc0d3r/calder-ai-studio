# Graph viewer

The **Messages**, **Trace** and **Sequence** views share one selected event. Click a tool call to inspect its arguments, the returned value and any captured failure. The **Tool calls** graph adds nested invocations to the execution steps. This option appears when the trace contains nested calls.

Open `viewer/trace.html` in a browser and choose `viewer/example.json`. This trace was produced by the fulfillment example in the chain engine guide. To inspect a purchase paused for approval, open `viewer/workflow.json`. Both work offline. The browser reads the selected file locally.

When running a product, [open Observability → Traces → Graph](http://127.0.0.1:48850/lab/?view=observability&panel=traces&tab=network). Choose an app in the top bar. The graph uses the current case or the snapshot selected in **Observability → Runs**. Rerunning a query updates the graph. Exploring a graph leaves the case untouched.

## Choose what to inspect

| Graph data | What you see |
| --- | --- |
| Evidence network | Execution steps, retrieved sources and business checks. Dashed lines connect evidence to the chain. A highlighted link from a source to the excerpts indicates a citation. |
| Execution steps | The steps that actually ran and their dependencies. A branch that never executed is absent. |
| Workflow | Every declared transition, including return paths. Teal edges show the last transition when a recorded checkpoint is available. |
| Network | Your own labeled nodes and directed edges, loaded from a JSON file. |

## Choose a layout

- **Force** uses attraction along edges, repulsion between nodes, collision handling and damping. Dragging a node pins it. Select **Unpin** to let it move again. Large graphs settle before rendering. To keep dragging responsive, graphs with more than 180 nodes skip live physics during a drag.
- **Layered** puts dependencies in successive columns. Edges can point back to earlier columns when the workflow contains a loop.
- **Radial** groups nodes by hop count from a highly connected node in each component. Edge direction has no effect on the hop count.
- **Circle** keeps the input order and spaces nodes evenly on a ring.

Select any node to read its data or follow an incoming or outgoing link. **Find a node** searches labels, IDs and kinds. **Isolate neighbors** shows one hop around your selection. **Show all** returns to the complete graph. Changing layouts retains the selected node and clears manual positioning.

Drag the background to pan. Pinch, use the mouse wheel or press **+** and **−** to zoom. With the plot focused, use the arrow keys to pan and **0** to fit. Press **Enter** on a focused node to inspect it. **Escape** exits expanded mode. The percentage button fits the graph. The reset arrow restores the layout and removes pins.

**SVG** exports the displayed network with its manual positions, including nodes outside the current zoom window. The export includes visible labels and node summaries. Treat it and exported JSON as case data. Crowded labels can be hidden at small scales. Zoom in or use search for the full names.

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
