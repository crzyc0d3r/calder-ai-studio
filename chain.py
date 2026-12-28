"""Small composable data pipelines with parallel tools, branching and measured traces.

A stage takes one JSON value and returns the next. Pipelines are reusable and
per-run execution data stays on the stack. The | operator composes stages.
"""
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from string import Formatter
from threading import Lock
from time import perf_counter_ns
import json


def elapsed(start, end):
    return round((end-start)/1e6, 4)


class _SubscriberError(RuntimeError):
    """A lost event sink must never retry a successfully executed tool."""


@dataclass
class Run:
    value: object
    spans: list = field(default_factory=list)
    parents: tuple = ()
    origin_ns: int = field(default_factory=perf_counter_ns)
    on_event: Callable | None = None
    event_lock: object = field(default_factory=Lock)

    def emit(self, event, payload, **details):
        if self.on_event is not None:
            # Concurrent branches share the sink. A subscriber must never mutate
            # an in-flight request, a stored span or the result of another call.
            with self.event_lock:
                try:
                    self.on_event(deepcopy(dict(payload, type=event, **details)))
                except Exception as exc:
                    raise _SubscriberError from exc


class Runnable:
    def __or__(self, other):
        if not isinstance(other, Runnable):
            raise TypeError("Compose two runnable stages.")
        return Sequence(self, other)

    def invoke(self, value, *, on_event=None):
        """Stream measured events to an optional callback in execution order.

        The returned graph remains in declaration order for stable comparisons.
        """
        start = perf_counter_ns()
        json.dumps(value,allow_nan=False)
        result = Run(deepcopy(value), origin_ns=start, on_event=on_event)
        try:
            self.execute(result, "")
        except _SubscriberError as exc:
            raise exc.__cause__ from None
        return {"result":result.value, "spans":result.spans,
                "duration":round((perf_counter_ns()-start)/1e6,4)}


class Sequence(Runnable):
    def __init__(self, *items):
        self.steps = tuple(child for item in items for child in
                           (item.steps if isinstance(item,Sequence) else (item,)))

    def execute(self, frame, prefix):
        for index, step in enumerate(self.steps):
            step.execute(frame, f"{prefix}{index+1}.")


def _perform(frame, fn, request, *args, nested=False):
    """Run one JSON call. Mark a failure before propagating the original exception."""
    if nested:
        frame.emit("call_start", request)
    try:
        output = fn(deepcopy(request["inputs"]), *args)
        json.dumps(output, allow_nan=False)
        request.update(status="ok", outputs=deepcopy(output))
        return output
    except Exception as exc:
        request.update(status="error", error=str(exc)[:300] or type(exc).__name__,
                       error_type=type(exc).__name__, outputs=None)
        raise
    finally:
        request["ms"] = round(elapsed(frame.origin_ns, perf_counter_ns()) - request["start_ms"], 4)
        if nested:
            frame.emit("call_end" if request["status"] == "ok" else "call_error", request)


class Calls:
    """Record actual registered tool requests inside one stage attempt."""
    def __init__(self, frame, span, attempt):
        self.frame, self.span, self.attempt = frame, span, attempt

    def __call__(self, name, fn, inputs, *, kind="tool"):
        json.dumps(inputs, allow_nan=False)
        calls = self.span["calls"]
        parent = self.span["id"]
        request = dict(id=f"{parent}/call/{len(calls)+1}", parent=parent,
                       name=name, kind=kind, attempt=self.attempt, inputs=deepcopy(inputs),
                       start_ms=elapsed(self.frame.origin_ns, perf_counter_ns()), status="running")
        calls.append(request)
        return _perform(self.frame, fn, request, nested=True)


class Tool(Runnable):
    """A registered capability. Enable with_calls for fn(input, call)."""
    def __init__(self, name, fn, kind="tool", *, attempts=1, with_calls=False):
        if not name or not callable(fn) or type(attempts) is not int or not 1<=attempts<=3:
            raise ValueError("Provide a name, a callable and one to three attempts.")
        self.name, self.fn, self.kind, self.attempts = name,fn,kind,attempts
        self.with_calls = with_calls

    def execute(self, frame, prefix):
        key = prefix.rstrip(".") or "1"
        start = perf_counter_ns()
        identity = dict(id=key, parents=list(frame.parents), name=self.name, kind=self.kind)
        span = dict(identity, inputs=frame.value, attempt_log=[], calls=[],
                    start_ms=elapsed(frame.origin_ns, start))
        for attempt in range(1, self.attempts+1):
            request = dict(attempt=attempt, inputs=frame.value, status="running",
                           start_ms=elapsed(frame.origin_ns, perf_counter_ns()))
            span["attempt_log"].append(request)
            frame.emit("start", request, **identity)
            extra = (Calls(frame, span, attempt),) if self.with_calls else ()
            try:
                output = _perform(frame, self.fn, request, *extra)
            except _SubscriberError:
                raise
            except Exception as exc:
                if isinstance(exc, (TimeoutError, ConnectionError)) and attempt < self.attempts:
                    frame.emit("retry", request, **identity)
                    continue
                span.update(status="error", attempts=attempt, outputs=None,
                            error=request["error"], error_type=request["error_type"],
                            ms=elapsed(start, perf_counter_ns()))
                frame.emit("error", request, **identity, span=span)
                raise
            span.update(status="ok", attempts=attempt, outputs=request["outputs"],
                        ms=elapsed(start, perf_counter_ns()))
            frame.spans.append(span)
            frame.emit("end", request, **identity, span=span)
            frame.value, frame.parents = output, (key,)
            return


class Parallel(Runnable):
    """Fan out isolated inputs. Merge in declaration order, independent of scheduling."""
    def __init__(self, **branches):
        if not 2<=len(branches)<=8 or not all(isinstance(x,Runnable) for x in branches.values()):
            raise ValueError("Provide two to eight named branches.")
        if any(not name.strip() or "." in name for name in branches):
            raise ValueError("Branch names must be nonempty and contain no dots.")
        self.branches=branches

    def execute(self, frame, prefix):
        def evaluate(item):
            name, branch=item
            child=Run(deepcopy(frame.value), parents=frame.parents, origin_ns=frame.origin_ns,
                      on_event=frame.on_event, event_lock=frame.event_lock)
            branch.execute(child,prefix+name+".")
            return name,child
        merged, parents={},[]
        with ThreadPoolExecutor(max_workers=len(self.branches)) as pool:
            tasks=[pool.submit(copy_context().run,evaluate,item) for item in self.branches.items()]
            for name, child in (task.result() for task in tasks):
                merged[name]=child.value
                frame.spans.extend(child.spans)
                parents.extend(child.parents)
        frame.value,frame.parents=merged,tuple(parents)


class Route(Runnable):
    """Choose a named path. Only the selected path executes."""
    def __init__(self,name,selector,**paths):
        if not callable(selector) or len(paths)<2 or not all(isinstance(x,Runnable) for x in paths.values()):
            raise ValueError("A route requires a selector and at least two paths.")
        self.selector, self.paths, self.name = selector,paths,name

    def execute(self,frame,prefix):
        original=frame.value
        def select(value):
            target = self.selector(value)
            if not isinstance(target,str) or target not in self.paths:
                raise ValueError("Unknown route.")
            return {"selected":target,"choices":list(self.paths)}
        Tool(self.name,select,"route").execute(frame,prefix+"route.")
        target=frame.value["selected"]
        frame.value=original
        self.paths[target].execute(frame,prefix+"path:"+target+".")


class Template(Tool):
    """A prompt with named placeholders only. No field traversal or evaluation."""
    def __init__(self,name,pattern,fields):
        if not isinstance(pattern,str) or len(pattern)>1600:
            raise ValueError("Use at most 1,600 template characters.")
        names=set()
        for _,key,spec,conversion in Formatter().parse(pattern):
            if key is not None:
                if not key.isidentifier() or key not in fields or spec or conversion:
                    raise ValueError("Only the named template variables are allowed.")
                names.add(key)
        if not set(fields)<=names:
            raise ValueError("Include every required template variable.")
        super().__init__(name,lambda values:pattern.format_map(values),"prompt")


class Parser(Tool):
    def __init__(self,name,parse):
        super().__init__(name,parse,"parser")
