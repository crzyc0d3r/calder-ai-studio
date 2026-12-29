# Make a workflow pause for approval

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · InvoiceIQ → Builder → Workflows

A workflow defines what happens next. A small purchase can proceed immediately. A larger purchase needs a reviewer’s decision. This guide shows how to write that rule in Python using Calder’s [workflow engine](../flow.py).

**Prefer the browser?** Build a [team workflow](../calder/teams.md) to route a request between specialists. To see why an answer cited a document, use the [trace viewer](viewer.md).

## Try a custom approval rule

From the project folder, run `python`. You need no database or model for this example. Enter the code after `>>>` or `...`, pressing Enter on a blank `...` line to end a definition. The unmarked lines show what Python should print.

| Purchase | What happens |
| --- | --- |
| USD 50.00 | The workflow accepts it immediately. |
| USD 75.00 | The workflow pauses at **Review**. A decision of `False` declines the purchase. |

Amounts are in cents. The **state** holds the purchase details. An **event** carries the reviewer’s decision. A **checkpoint** holds everything the engine needs to resume the purchase later.

```pycon
>>> import json
>>> from flow import Graph
>>> def assess(state, event):
...     return {"needs_review": state["cents"] > 5000}
...
>>> def decide(state, event):
...     if type(event.get("approve")) is not bool:
...         raise ValueError("A reviewer must supply a Boolean decision.")
...     return {"approved": event["approve"]}
...
>>> def finish(state, event):
...     return {"status": "accepted" if state.get("approved", True) else "declined"}
...
>>> purchase = (Graph("purchase/1", "Assess")
...     .node("Assess", assess, "Review", "Finish",
...           choose=lambda s: "Review" if s["needs_review"] else "Finish")
...     .node("Review", decide, "Finish", wait=True)
...     .node("Finish", finish))
>>> purchase.start({"cents": 5000})["state"]["status"]
'accepted'
>>> checkpoint = purchase.start({"cents": 7500})
>>> checkpoint["cursor"]
'Review'
>>> saved = json.dumps(checkpoint)
>>> result = purchase.resume(json.loads(saved), {"approve": False})
>>> result["state"]["status"]
'declined'
>>> result["cursor"] is None
True
>>> [step["node"] for step in result["trace"]]
['Review', 'Finish']

```

**Change one thing.** Try `purchase.resume(json.loads(saved), {"approve": True})["state"]["status"]`. The result is `'accepted'`. This example only changes data in memory.

## Read a checkpoint

| Field | Meaning |
| --- | --- |
| `graph` | Which workflow version created this checkpoint |
| `state` | Current values such as amount and approval |
| `cursor` | The next step waiting for an event, or `None` when finished |
| `trace` | Steps executed during this call. Resuming the example shows Review and Finish because Assess already ran. |

## Execution rules

- **Steps.** A node is one Python function. It receives a copy of the state and returns a dictionary of changes. A change replaces the entire value at that key, including any nested data. Use string keys, finite numbers and values JSON can store.
- **Branching.** Declare each possible next step after the node function. For multiple exits, `choose` reads the updated state and returns one declared destination. A node without exits ends the workflow.
- **Waiting.** A waiting node consumes one dictionary event. Call `resume` again for the next wait. Both `start` and `resume` default to 32 executed steps per call. Pass `limit=` to bound loops.
- **Saving.** Store checkpoints on the server and version the graph name when the state format changes. The engine allows the same checkpoint to be resumed twice. Before changing real records, check the current revision and guard against repeated submissions.

## How the products use it

[workflows.py](../workflows.py) checks the case, waits for an action and checks the rules again. Each app validates its own actions. Even a completed case can wait for a demo reset.

A question follows a separate [read-only chain](chains.md) in [research.py](../research.py). It searches for passages while checking the current case. When the sources do not support an answer, the chain can decline to answer. In **Observability → Traces**, open **Decision log** to inspect the saved business checks.

To verify this example, run `python -B -m doctest docs/graph.md`. Run `python -B -m unittest test_graph` to check the engine and available product workflows.
