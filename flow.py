"""Small, synchronous workflow graph with serializable checkpoints. Standard library only."""
from copy import deepcopy
from dataclasses import dataclass
import json


@dataclass(frozen=True)
class Step:
    run: object
    exits: tuple
    choose: object
    wait: bool


class Graph:
    """A node receives (state, event) and returns a patch. An event unlocks one wait."""

    def __init__(self, name, entry):
        self.name, self.entry, self.steps = name, entry, {}

    def node(self, key, run, *exits, choose=None, wait=False):
        if not isinstance(key,str) or not key or key in self.steps:
            raise ValueError("Duplicate or empty node name.")
        if not callable(run) or (choose is not None and not callable(choose)):
            raise ValueError("Steps and routers must be callable.")
        if any(not isinstance(target,str) or not target for target in exits):
            raise ValueError("Each destination needs a name.")
        if (len(exits)>1) != (choose is not None):
            raise ValueError("A branch must specify both its destinations and its router.")
        self.steps[key] = Step(run, exits, choose, wait)
        return self

    def describe(self):
        """Expose topology without leaking stored state or callable objects."""
        return [{"name":key,"exits":list(step.exits),"wait":step.wait}
                for key,step in self.steps.items()]

    def start(self, state, *, limit=32):
        return self._walk(self.entry, deepcopy(state), None, limit)

    def resume(self, checkpoint, event, *, limit=32):
        if not isinstance(checkpoint,dict) or not isinstance(checkpoint.get("state"),dict):
            raise ValueError("Expected a checkpoint with an object state.")
        key = checkpoint.get("cursor")
        if checkpoint.get("graph")!=self.name or not isinstance(key,str) or key not in self.steps or not self.steps[key].wait:
            raise ValueError("Expected an open checkpoint for this graph.")
        if not isinstance(event,dict):
            raise ValueError("Resume with one event.")
        return self._walk(key, deepcopy(checkpoint["state"]), deepcopy(event), limit)

    def _walk(self, key, state, event, limit):
        if type(limit) is not int or limit<1:
            raise ValueError("Step budget must be a positive integer.")
        if not isinstance(state,dict):
            raise ValueError("Graph state must be an object.")
        trace = []
        while key is not None:
            if key not in self.steps:
                raise ValueError(f"Unknown destination {key}.")
            step = self.steps[key]
            if step.wait and event is None:
                break
            if len(trace)>=limit:
                raise ValueError("Step budget exceeded.")
            patch = step.run(deepcopy(state),event)
            if not isinstance(patch,dict):
                raise TypeError(f"{key} must return a state patch.")
            state.update(patch)
            if step.wait:
                event = None
            target = step.choose(deepcopy(state)) if step.choose is not None else next(iter(step.exits),None)
            if step.exits and target not in step.exits:
                raise ValueError(f"Invalid route after {key}.")
            trace.append({"node":key,"next":target})
            key = target
        result = dict(graph=self.name,state=state,cursor=key,trace=trace)
        json.dumps(result,allow_nan=False)
        return result
