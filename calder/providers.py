"""Server-owned model profiles and bounded Chat Completions streaming."""
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import math
import os
import re
from urllib.parse import urlsplit

from . import lmstudio


_LIMIT = 2_000_000
_PRICES = ("input_per_million", "output_per_million")
_PUBLIC = ("id", "label", "provider", "model", "local", *_PRICES)
_FIELDS = set(_PUBLIC) - {"local"} | {"base_url", "key_env"}
_FINISH = {"stop", "length", "content_filter", "tool_calls"}
_THOUGHT = re.compile(r"<(/?)(think|analysis|thinking|reasoning|thought)(?:\s[^>]*)?>", re.I)


class CompletionLimit(ValueError):
    """A safe, fixed message for a response cut off before it was complete."""
    def __init__(self):
        super().__init__("The model reached its token limit before finishing. "
                         "Reduce reasoning effort on the model server or ask a shorter question.")


def completion_limit(profile, answer_tokens):
    """LM Studio counts reasoning and final output against the same generation limit."""
    if profile == "lmstudio" and lmstudio.reasoning_enabled():
        return answer_tokens + 2048
    return answer_tokens


def _endpoint(url):
    if not isinstance(url, str) or re.search(r"[\s\\?#\x00-\x1f]", url):
        raise ValueError()
    endpoint = urlsplit(url)
    host = endpoint.hostname
    if not host or "@" in endpoint.netloc or endpoint.port == 0:
        raise ValueError()
    try:
        local = ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if endpoint.scheme != "https" and not (local and endpoint.scheme == "http"):
        raise ValueError()
    return endpoint, local


def _profiles():
    rows = []
    lm_profile = None
    chat_model = lmstudio.models().chat
    if chat_model:
        lm_profile = dict(id="lmstudio", provider="LM Studio", model=chat_model, label=chat_model,
                          base_url=lmstudio.endpoint().geturl(), input_per_million=0, output_per_million=0)
        rows.append(lm_profile)
    ollama = os.getenv("CALDER_OLLAMA_MODEL", "").strip()
    if ollama:
        rows.append(dict(id="ollama", provider="Ollama", model=ollama, label=ollama,
                         base_url="http://127.0.0.1:11434/v1", input_per_million=0, output_per_million=0))
    profiles = {}
    try:
        extra = json.loads(os.environ.get("CALDER_PROVIDERS_JSON") or "[]")
        if not isinstance(extra, list):
            raise ValueError()
        for row in rows + extra:
            if not isinstance(row, dict) or set(row) - _FIELDS:
                raise ValueError()
            if any(not isinstance(row[k], str) or not row[k].strip() or len(row[k]) > 512
                   for k in ("id", "label", "provider", "model")):
                raise ValueError()
            key = row["id"]
            if key in profiles or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,79}", key):
                raise ValueError()
            # The built-in connection has a fixed API path and validated IP policy.
            if row is lm_profile:
                endpoint, local = urlsplit(row["base_url"]), lmstudio.current().local
            else:
                endpoint, local = _endpoint(row["base_url"])
            if row.get("key_env") and not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", row["key_env"]):
                raise ValueError()
            for price in _PRICES:
                value = row.get(price)
                if value is not None and (type(value) not in (int, float) or
                                          not math.isfinite(value) or not 0 <= value <= 1e9):
                    raise ValueError()
            profiles[key] = dict(row, endpoint=endpoint, local=local)
            # Derived only for the built-in connection. Never accept this flag
            # in custom profile JSON or promote a network model to local.
            if row is lm_profile and lmstudio.trusted_lan():
                profiles[key]["trusted_lan"] = True
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise ValueError("Invalid model profile. Check CALDER_PROVIDERS_JSON and model names.") from None
    return profiles


def catalog():
    """Expose model metadata and chat confirmation policy without addresses or keys."""
    result = []
    for profile in _profiles().values():
        item = {k: profile.get(k) for k in _PUBLIC}
        if profile.get("trusted_lan"):
            item["trusted_lan"] = True
        result.append(item)
    return result


def revision():
    """Bind the browser's choices to the actual destinations and rates, never to API keys."""
    rows = [{k: p[k] for k in _FIELDS if k in p} for p in _profiles().values()]
    if not lmstudio.current().local:
        rows.append(dict(destination=lmstudio.endpoint().geturl(), embedding=lmstudio.models().embedding))
    return sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def check_selection(body):
    """Block stale browser choices before running or continuing a model-backed job."""
    config = body.get("config") or {}
    if not isinstance(config, dict) or not (config.get("model") or body.get("parent")):
        return
    if "profile_revision" not in body and all(p["local"] for p in catalog()):
        return
    if body.get("profile_revision") != revision():
        raise ValueError("Model profiles changed. Refresh the page and review your model choices.")


def _cost(profile, usage):
    if any(profile.get(k) is None for k in _PRICES):
        return None
    if not {"prompt_tokens", "completion_tokens"} <= usage.keys():
        return None
    return (usage["prompt_tokens"] * profile[_PRICES[0]] +
            usage["completion_tokens"] * profile[_PRICES[1]]) / 1_000_000


class _Visible:
    """Hold incomplete markup and credential prefixes across token boundaries."""
    def __init__(self, key):
        self.key = key
        self.pending = ""
        self.hidden = []

    def feed(self, chunk, final=False):
        text = self.pending + chunk
        self.pending = ""
        parts = []
        while text:
            pos = text.find("<")
            if pos == -1:
                pos = len(text)
            if not self.hidden:
                parts.append(text[:pos])
            text = text[pos:]
            if not text:
                break
            end = text.find(">") + 1
            if not end:
                if not final:
                    self.pending = text
                elif not self.hidden and not re.match(r"</?(?:think|analysis|reason|thought|\|channel)", text, re.I):
                    parts.append(text)
                break
            token, text = text[:end], text[end:]
            match = _THOUGHT.fullmatch(token)
            if match:
                name = match[2].lower()
                if match[1]:
                    if not self.hidden or self.hidden.pop() != name:
                        raise ValueError()
                else:
                    self.hidden.append(name)
            elif token in ("<|channel>", "<|channel|>"):
                self.hidden.append("channel")
            elif token in ("<channel|>", "<|end|>") and self.hidden and self.hidden[-1] == "channel":
                self.hidden.pop()
            elif not self.hidden:
                parts.append(token)
        if final and self.hidden:
            raise ValueError()
        visible = "".join(parts)
        if self.key:
            if self.key in visible:
                raise ValueError()
            if not final:
                for n in range(min(len(visible), len(self.key)-1), 0, -1):
                    if visible.endswith(self.key[:n]):
                        self.pending = visible[-n:] + self.pending
                        return visible[:-n]
        return visible


def _packets(response):
    """Read server-sent events incrementally, including the final usage-only packet."""
    if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError()
        yield json.loads(raw)
        return
    left, data, finished = _LIMIT, [], False
    while True:
        line = response.readline(left + 1)
        left -= len(line)
        if left < 0:
            raise ValueError()
        if line.startswith(b"data:"):
            data.append(line[5:].strip())
        elif not line.strip() and data:
            raw = b"\n".join(data)
            data.clear()
            if raw == b"[DONE]":
                return
            packet = json.loads(raw)
            finished |= any(c.get("finish_reason") for c in packet.get("choices", []))
            yield packet
        if not line:
            if not finished:
                raise ValueError()
            return


def _completion(response, profile, key, on_event):
    visible = _Visible(key)
    parts, calls, filters, usage = [], {}, {}, {}
    finish = None

    def send(kind, **fields):
        if on_event:
            on_event(dict(type=kind, profile=profile["id"], **fields))

    def text(value):
        if value:
            parts.append(value)
            send("delta", text=value)

    for packet in _packets(response):
        if "error" in packet:
            raise ValueError()
        counts = packet.get("usage")
        if isinstance(counts, dict):
            usage.update({k: counts[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                          if type(counts.get(k)) is int and 0 <= counts[k] <= 2**53 - 1})
        for choice in packet.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            reason = choice.get("finish_reason")
            if reason in _FINISH:
                finish = reason
            message = choice.get("delta") or choice.get("message") or {}
            text(visible.feed(message.get("content") or ""))
            for pos, piece in enumerate(message.get("tool_calls") or []):
                index = piece.get("index", pos)
                if type(index) is not int or not 0 <= index < 32 or piece.get("type", "function") != "function":
                    raise ValueError()
                if index not in calls:
                    calls[index] = dict(id="", type="function", function=dict(name="", arguments=""))
                    filters[index] = _Visible(key)
                row = calls[index]
                fn = piece.get("function") or {}
                name, call_id = fn.get("name") or "", piece.get("id") or ""
                if call_id:
                    row["id"] = call_id
                row["function"]["name"] += name
                if key and (key in row["id"] or key in row["function"]["name"]):
                    raise ValueError()
                args = filters[index].feed(fn.get("arguments") or "")
                row["function"]["arguments"] += args
                if call_id or name or args:
                    send("tool_delta", index=index, id=row["id"], name=name, arguments=args)
    # A length stop may leave only reasoning, incomplete markup or even a
    # syntactically valid prefix of a tool call. Never dispatch that prefix.
    if finish == "length":
        return dict(profile=profile["id"], model=profile["model"], usage=usage,
                    cost_usd=_cost(profile, usage)), finish
    text(visible.feed("", final=True))
    for index, row in calls.items():
        fn = row["function"]
        if not isinstance(row["id"], str) or not row["id"] or not fn["name"]:
            raise ValueError()
        tail = filters[index].feed("", final=True)
        if tail:
            fn["arguments"] += tail
            send("tool_delta", index=index, id=row["id"], name="", arguments=tail)
    content = "".join(parts)
    if not content.strip() and not calls:
        raise ValueError()
    return dict(content=content, tool_calls=[calls[i] for i in sorted(calls)], usage=usage,
                profile=profile["id"], model=profile["model"], cost_usd=_cost(profile, usage)), finish


def chat(profile, messages, *, tools=None, response_format=None, on_event=None,
         trace=None, max_tokens=None, tool_choice=None, temperature=0):
    """Apply the request policy on every model path, including nested specialist calls."""
    from . import operations, telemetry
    from .supervisor import current_budget
    selected = _profiles().get(profile) if isinstance(profile, str) else None
    if not selected:
        raise ValueError("Select an available model profile.")
    if max_tokens is None:
        max_tokens = completion_limit(profile, 640)
    budget = current_budget.get()
    options = {k:v for k,v in dict(tools=tools, response_format=response_format,
                                   temperature=temperature, tool_choice=tool_choice).items() if v is not None}
    if budget:
        ticket = budget.reserve(selected, messages, options, max_tokens)
    response = None
    try:
        with operations.model_call(operations.current_owner(), profile):
            def forward(event):
                telemetry.event(event)
                if on_event:
                    on_event(event)
            response = _send(profile, messages, tools, response_format, forward, trace, max_tokens,
                             tool_choice, temperature, budget)
        return response
    finally:
        if budget:
            budget.finish(ticket, response)


def _send(profile, messages, tools, response_format, on_event, trace, max_tokens,
          tool_choice, temperature, budget):
    selected = _profiles().get(profile) if isinstance(profile, str) else None
    if not selected:
        raise ValueError("Select an available model profile.")
    key = os.environ.get(selected["key_env"], "") if selected.get("key_env") else ""
    if selected.get("key_env") and not key:
        raise ValueError("The server is missing the selected provider's API key.")
    body = dict(model=selected["model"], messages=messages, temperature=temperature, max_tokens=max_tokens,
                stream=True, stream_options={"include_usage": True})
    for name, value in (("tools", tools), ("response_format", response_format), ("tool_choice", tool_choice)):
        if value is not None:
            body[name] = value
    endpoint = selected["endpoint"]
    client = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
    conn = client(endpoint.hostname, endpoint.port, timeout=120 if not budget else max(1,budget.limits["seconds"]-budget.elapsed()/1000))
    try:
        raw = json.dumps(body, allow_nan=False, ensure_ascii=False)
        if key and (key in raw or re.search(r"[\r\n]", key)):
            raise ValueError()
        if trace is not None:
            trace.setdefault("inputs", {})["request"] = deepcopy(body)
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
        if key:
            headers["Authorization"] = "Bearer " + key
        conn.request("POST", endpoint.path.rstrip("/") + "/chat/completions", raw.encode(), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError()
        result, finish = _completion(response, selected, key, on_event)
        if trace is not None:
            out = trace.setdefault("outputs", {})
            out.update(deepcopy(result))
            if finish:
                out["finish_reason"] = finish
        if finish == "length":
            raise CompletionLimit()
        return result
    except CompletionLimit:
        raise
    except (HTTPException, OSError, TypeError, ValueError, LookupError, AttributeError, OverflowError, RecursionError):
        raise ValueError("Model request failed. Check the selected server, model and response format.") from None
    finally:
        conn.close()
