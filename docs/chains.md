# Custom chain engine and trace viewer

Use Python 3.11 or later. The runtime lives in `chain.py` and uses only the standard library. A chain accepts a JSON value. Its result includes a list of executed steps, their dependencies and the time spent in each one.

## Build a fulfillment check

A matching order is insufficient when the warehouse has no stock. Run the two checks concurrently, then pick exactly one response.

```pycon
>>> from chain import Tool, Parallel, Route, Template, Parser
>>> inventory = {"Alto": 4, "Vela": 0}
>>> orders = {"PO-507": "Alto", "PO-510": "Vela"}
>>> requested = Tool("Read order", lambda ref: orders[ref])
>>> checks = Parallel(
...     machine=Tool("Identify item", lambda sku: sku),
...     available=Tool("Check depot", lambda sku: inventory[sku], attempts=2))
>>> route = Route("Allocate", lambda d: "ready" if d["available"] else "hold",
...     ready=Template("Pick list", "Pick one {machine} from {available} available.", ("machine", "available")),
...     hold=Tool("Escalate", lambda d: "Restock " + d["machine"] + "."))
>>> plan = requested | checks | route | Parser("Pack result", lambda text: {"instruction": text})
>>> run = plan.invoke("PO-507")
>>> run["result"]
{'instruction': 'Pick one Alto from 4 available.'}
>>> [span["name"] for span in run["spans"]]
['Read order', 'Identify item', 'Check depot', 'Allocate', 'Pick list', 'Pack result']
>>> plan.invoke("PO-510")["result"]
{'instruction': 'Restock Vela.'}
>>> run["spans"][3]["parents"] == [s["id"] for s in run["spans"][1:3]]
True

```

## Inspect your own chain

Save the result from the example with the following two lines.

```python
import json
from pathlib import Path
Path("order.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
```

Open `viewer/trace.html` in your browser and choose `order.json`. You can also load the included `viewer/example.json`. The viewer reads the file on your device. It shows a waterfall of measured timings, selects the longest step and lets you follow dependencies back to the original request. A trace contains the full inputs and outputs. Keep sensitive data out of examples and exports.

Use the graph above the timeline to inspect dependencies. See `viewer/trace.html` and the graph viewer guide for layouts and supported file formats.

## Trace a nested call

Set `with_calls=True` to receive a second argument that wraps a registered function. Each invocation records the actual arguments, returned value, attempt, elapsed time and parent step. An optional callback receives events during execution. Parallel branches can interleave, so group events using their IDs.

```pycon
>>> events = []
>>> def lookup(ref, call):
...     return call("Read order", orders.get, ref)
>>> recorded = Tool("Find item", lookup, with_calls=True).invoke("PO-507", on_event=events.append)
>>> [e["type"] for e in events]
['start', 'call_start', 'call_end', 'end']
>>> recorded["spans"][0]["calls"][0]["outputs"]
'Alto'

```

A transient error can generate a `retry` event. The saved step retains its attempt log. A terminal exception emits an `error` event and propagates to the caller. Keep callback work light because the runtime waits for the observer.

## Runtime contract

| Stage | What the engine does |
| --- | --- |
| `a \| b` | Gives the output of a to b. Reusing the pipeline creates an independent run. |
| `Tool` | Calls a registered Python function with a copy of the input. Configure one to three attempts for transient timeout and connection errors. Use retries only on operations safe to repeat. |
| `Parallel` | Runs two to eight named branches on a thread pool. It merges results by branch name in declaration order. The recorded start offsets show actual scheduling. |
| `Route` | Evaluates the selector on a copy and gives the original payload to the chosen path. Unknown destinations raise an error. |
| `Template` | Accepts explicitly named fields. Missing placeholders, attribute access and format expressions are rejected. |
| `Parser` | Checks or reshapes the last result. A validation exception stops the run. |

Each completed invocation records the wall time in `duration` in milliseconds. Every step has an `id`, upstream `parents`, a `name` and `kind`, its `inputs` and `outputs`, an `attempts` count, a `start_ms` offset and elapsed `ms`. Concurrent work and scheduling overhead mean the sum of step times can differ from the full duration. The viewer accepts a JSON file up to 10 MB and 1,000 steps.

Run `python -B -S -m unittest test_chain` to check the engine, including nested concurrent branches, isolation, routing, retry behavior and tracing.
