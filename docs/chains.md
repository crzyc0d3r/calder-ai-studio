# Build and test a chain

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → Builder → Chains

A **chain** is a recipe for answering one question. You decide which records to search, how to narrow the results and how to write the answer. Calder records each step so you can see why the answer changed. Use a [team workflow](../calder/teams.md) when you want several named specialists to hand work to each other.

## Get an answer from two records

1. Choose **Builder → Chains** for RevenueGuard. Set **Chain writer** to the offline option so you can inspect the original text without making a model call.
2. Under **Retrieve evidence**, keep **Max sources** at 3. Under **Compose the answer**, set **Max passages for the writer** to 3. Start without filters or a trial note.
3. Select **Open in Playground**. Enter the question below and choose **Run chain**.

> When is the installation fee at Hotel 12 waived, and how much is proposed for Hotel 12 in Oakland?

On the original hotel records, look for the countersigned amendment requirement in `W12` and the \$1,200.00 proposal in `WO-812`. The first explains a rule. The second shows what the current order proposes. Read the citations to check both parts.

**Why are there two limits?** Search can retrieve up to six sources. The writer can see up to three numbered passages. Filters and the space available for evidence can reduce that further. Older presets can still have a limit of one. Compare **Retrieved**, **Available to cite** and **Cited** under the answer. If the selected passages leave part of the question unanswered, the chain can withhold the answer.

![Chain editor with branches for reading the case and searching records](screens/chains.png)

## Try two runs against the same records

The order of the filters matters. Use the original RevenueGuard case, default BM25 search and an offline writer for both runs.

1. In **Builder → Chains → Processing order**, select **Best match only** and choose **Add step**. Then add **Official records only**.
2. Under **Additional source**, paste this one-line trial note.

   `Signed waiver for unbilled work. How does the signed waiver affect unbilled work?`

3. Choose **Open in Playground**. Ask *How does the signed waiver affect unbilled work?* and select **Run chain**. The note matches first. The next filter removes it, leaving no evidence. Expect **Evidence needed**.
4. Return to **Builder → Chains**. Move **Official records only** above **Best match only**. Keep the same note, question and case. Run the chain again. Removing the note first leaves the official waiver eligible.
5. Choose **Inspect trace → Compare** and select the earlier run. Check that the case revisions match. In **Communication**, inspect the filter outputs to see where the note disappeared. **Timeline** shows durations. **Decision log** shows business checks. [Read the trace](viewer.md) to inspect a tool or replay a saved step.

## Reuse a chain

- Change related-term matching, ranking, the minimum score or up to four ordered filters. An offline response template must include both `{facts}` and `{evidence}`. A model writer gets the question and numbered excerpts. Calder shows the case record separately.
- Choose **Save preset** to keep settings in this browser. Presets can include trial text. Applying the draft to Playground or Evaluate also sets the product’s **Ask agent** chain for the same project in that tab. Trial notes stay in Playground.
- Choose **Use in Evaluate** to compare the draft with project agents on a [fixed set of questions](../calder/experiments.md#compare-project-agents-and-the-ask-chain). Check the chain writer and evidence settings before running.

## Build a fulfillment check

**Optional Python example.** The [chain engine](../chain.py) requires Python 3.11 or later and uses the standard library. Open a Python shell in the repository root. Enter the code after `>>>` or `...`. The other lines show expected output.

An order can exist even when the warehouse has no stock. This chain reads the order, checks the item and its stock in parallel, then chooses one response. Expect a pick instruction for `PO-507` and a restock instruction for `PO-510`.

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

In the same shell, save `run` to a new file. Choose another name if `order.json` already exists.

```python
import json
from pathlib import Path
Path("order.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
```

Open [viewer/trace.html](../viewer/trace.html) from your local copy in a browser. Choose `order.json` or try [viewer/example.json](../viewer/example.json). The viewer reads the file on your device. It highlights the longest step in a timing chart. Use the graph above it to trace the inputs back to the original order. A trace includes full inputs and outputs. Keep sensitive information out of examples and exports.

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

A chain accepts a JSON value. Its result includes the executed steps, their dependencies and measured timings. You can combine these operations to create custom tools, branch decisions and nested pipelines.

| Stage | What the engine does |
| --- | --- |
| `a \| b` | Passes the output of `a` into `b`. Reusing the pipeline creates an independent run. |
| `Tool` | Calls a registered Python function with a copy of the input. Configure one to three attempts for transient timeout and connection errors. Use retries only on operations safe to repeat. |
| `Parallel` | Runs two to eight named branches on a thread pool. It merges results by branch name in declaration order. The recorded start offsets show actual scheduling. |
| `Route` | Evaluates the selector on a copy and gives the original payload to the chosen path. Unknown destinations raise an error. |
| `Template` | Accepts explicitly named fields. Missing placeholders, attribute access and format expressions are rejected. |
| `Parser` | Checks or reshapes the last result. A validation exception stops the run. |

Each completed invocation records the wall time in `duration` in milliseconds. Every step has an `id`, upstream `parents`, a `name` and `kind`, its `inputs` and `outputs`, an `attempts` count, a `start_ms` offset and elapsed `ms`. Concurrent work and scheduling overhead mean the sum of step times can differ from the full duration. The viewer accepts a JSON file up to 10 MB and 1,000 steps.

Run `python -B -m unittest test_chain` to check the engine, including nested concurrent branches, isolation, routing, retry behavior and tracing.
