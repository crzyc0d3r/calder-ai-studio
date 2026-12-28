# Building a workflow

[flow.py](../flow.py) runs synchronous Python functions in a named graph. Each run returns a checkpoint containing the graph name, current state, next waiting node (`cursor`) and the steps executed on this call (`trace`). A null cursor means execution has finished.

## Try a custom approval rule

From the project root, open Python and try this example. A purchase of $50 or less proceeds automatically. A larger purchase pauses until a reviewer decides.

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

## Execution rules

- A node receives a copy of the state and returns a dictionary. The engine updates top-level keys, replacing any nested values at those keys. Use string keys, finite numbers and JSON-native values for durable checkpoints.
- List all possible exits after the node function. A branch with multiple exits needs a `choose` function that reads the updated state and returns one declared destination. Omit exits to finish.
- A waiting node consumes one dictionary event. Another waiting node requires a fresh call to `resume`. Both entry points have a default budget of 32 executed steps per call. Pass `limit=` to bound loops.
- Keep checkpoints on the trusted side of the application. Version the graph name when changing state shape. Enforce revision checks and replay protection around writes. A saved checkpoint can be resumed more than once.

## How the products use it

[workflows.py](../workflows.py) checks the current case, pauses for an action and checks the rules again. The product validates that action. Even a completed case has a waiting node so the sample can be reset.

[research.py](../research.py) builds a separate [read-only chain](chains.md). It scores passages in parallel with checks on the current record. A matching passage provides an excerpt. When no source clears the filters, the chain abstains. Review the cited passage before relying on it. The decision log in [Observability → Traces](http://127.0.0.1:48850/lab/?view=observability&panel=traces&tab=checks) shows the checkpoint associated with each snapshot.

Run `python -B -m unittest test_graph` for the engine and available products. Run `python -B -m doctest docs/graph.md` to check the example.
