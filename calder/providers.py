"""Server-owned model profiles and bounded Chat Completions streaming."""
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from time import monotonic
import json
import math
import re
from urllib.parse import urlsplit

from . import endpoints, lmstudio, model_profiles, output_formats, storage


_LIMIT = 2_000_000
_PRICES = model_profiles.RATES
_PUBLIC = ("id", "label", "provider", "model", "local", *_PRICES)
_RANGES = {
    "temperature": (0, 2), "top_k": (0, 100000), "top_p": (0, 1), "min_p": (0, 1),
    "repetition_penalty": (0, 2), "frequency_penalty": (-2, 2), "presence_penalty": (-2, 2),
    "seed": (0, 2147483647), "max_tokens": (1, 131072),
}
_DEFAULTS = dict(reasoning_effort="default", reasoning_tokens=2048, parallel_tools="auto",
                 tool_choice="auto", writer_mode="claims", stream=True, omit_temperature=False,
                 **dict.fromkeys(_RANGES))
_EFFORTS = ("none", "on", "minimal", "low", "medium", "high", "xhigh", "max")
_FIELDS = (set(_PUBLIC) - {"local"}) | set(_DEFAULTS) | {
    "base_url", "key_env", "url_mode", "auth_header", "auth_scheme", "output_mode",
    "max_tokens_field", "stream_usage", "reasoning_options", "reasoning_default"}


def _checked(values, options):
    if not isinstance(values, dict) or set(values) - _DEFAULTS.keys():
        raise ValueError("Invalid model settings.")
    config = {**_DEFAULTS, **values}
    for field, (low, high) in _RANGES.items():
        value = config[field]
        if value is None:
            continue
        integral = field in ("seed", "top_k", "max_tokens")
        if (type(value) not in ((int,) if integral else (int, float)) or not low <= value <= high
                or field in ("top_p", "repetition_penalty") and value == 0):
            raise ValueError(f"Choose a supported value for {field} or leave it blank.")
    if type(config["stream"]) is not bool or type(config["omit_temperature"]) is not bool:
        raise ValueError("Choose valid streaming and temperature settings.")
    if config["omit_temperature"] and config["temperature"] is not None:
        raise ValueError("Clear the temperature override before omitting temperature.")
    effort = config["reasoning_effort"]
    if (effort != "default" and effort not in (options or _EFFORTS)
            or effort == "on" and not options
            or type(config["reasoning_tokens"]) is not int or not 0 <= config["reasoning_tokens"] <= 32768
            or config["parallel_tools"] not in ("auto", "parallel", "serial")
            or config["tool_choice"] not in ("auto", "required")
            or config["writer_mode"] not in ("claims", "quote")):
        raise ValueError("Choose supported reasoning, tool and writing settings for this model.")
    return config


def _identity(row):
    key = row["id"]
    target = [row["base_url"], row["model"], "lmstudio" if _studio_id(key) else key]
    if row.get("url_mode") == "exact":
        target.append("exact")
    return sha256(json.dumps(target).encode()).hexdigest()


def _studio_id(key):
    return re.fullmatch(r"lmstudio(?:-[0-9a-f]{24})?", key)


def attach(owner, db):
    model_profiles.attach(owner, db)
    owner.model_preferences = dict(db.execute(
        "SELECT identity_key,settings FROM calder_model_preferences WHERE owner=%s", (str(owner),)))


def settings_revision(owner):
    """Manual edits depend only on stored settings, even if a server goes offline."""
    state = (owner.lmstudio_revision, owner.model_discovery, owner.manual_profiles, owner.model_preferences)
    return sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()


def configure(owner, body):
    from . import operations
    operations.require(owner, "admin")
    operations.require(owner, "model")
    lmstudio.attach(owner)
    with operations.bind(owner), storage.connect(owner.database, owner=owner) as db:
        storage.lock(db, "lmstudio", str(owner))
        version = db.execute("SELECT revision FROM lmstudio_settings WHERE owner=%s", (str(owner),)).fetchone()
        attach(owner, db)
        action = body["action"]
        key = body.get("profile")
        manual = isinstance(key, str) and key in owner.manual_profiles
        live = action == "model_policy_save" and not manual
        outdated = (body.get("profile_revision") != revision() if live
                    else body.get("settings_revision") != settings_revision(owner))
        if (version[0] if version else 0) != owner.lmstudio_revision or outdated:
            raise ValueError("Model profiles changed. Refresh Settings and try again.")
        profiles = owner.manual_profiles
        preferences = owner.model_preferences.copy()
        if action != "model_policy_save":
            previous = owner.manual_profiles.get(key) if manual else None
            key, profiles, discover, pending = model_profiles.save(owner, db, action, body)
            if previous and (action == "model_profile_remove" or
                             _identity(dict(previous,id=key)) != _identity(dict(profiles[key],id=key))):
                old = _identity(dict(previous,id=key))
                db.execute("DELETE FROM calder_model_preferences WHERE owner=%s AND identity_key=%s",
                           (str(owner), old))
                preferences.pop(old, None)
            operations._event(db, owner, action, key)
        if action in ("model_policy_save", "model_profile_save"):
            row = _selected(key) if live else dict(profiles[key], id=key)
            if not row:
                raise ValueError("Choose an available model profile.")
            config = _checked(body.get("policy"), row.get("reasoning_options"))
            identity = _identity(row)
            db.execute("""INSERT INTO calder_model_preferences(owner,identity_key,settings)
                          VALUES (%s,%s,%s::jsonb) ON CONFLICT(owner,identity_key)
                          DO UPDATE SET settings=excluded.settings""", (str(owner), identity, json.dumps(config)))
            if action == "model_policy_save":
                operations._event(db, owner, action, row["id"])
            preferences[identity] = config
    owner.model_preferences = preferences
    if action != "model_policy_save":
        owner.manual_profiles, owner.model_discovery = profiles, discover
        owner.lmstudio_models = None
    if action in ("model_profile_save", "model_profile_remove"):
        model_profiles.publish_key(owner, key, pending)
    if action in ("model_profile_remove", "model_discovery_save"):
        return {"ok": True}
    return {"ok": True, "profile": key}


def test_profile(owner, body):
    """Exercise the saved endpoint through the same client as a run, with no project data."""
    from . import operations
    operations.require(owner, "admin")
    operations.require(owner, "model")
    lmstudio.attach(owner)
    with operations.bind(owner):
        key = body.get("profile")
        if not isinstance(key, str) or key not in getattr(owner, "manual_profiles", {}):
            raise ValueError("Choose a saved manual profile.")
        if body.get("profile_revision") != revision():
            raise ValueError("Model profiles changed. Refresh Settings and try again.")
        row = _selected(key)
        if not row["local"] and body.get("allow_remote") is not True:
            raise ValueError("Confirm the remote test before sending a request.")
        start = monotonic()
        reply = chat(key, [{"role": "user", "content": "Reply only with OK."}],
                     max_tokens=min(512, _token_limit(row, 64)))
        if not reply.get("content", "").strip():
            raise ValueError("The endpoint returned no text. Check reasoning and token settings.")
        return dict(ok=True, ms=round(1000 * (monotonic() - start)), model=row["model"])


def _cerebras():
    names = (storage._get("CALDER_CEREBRAS_MODELS") or "").split(",")
    for model in dict.fromkeys(name.strip() for name in names if name.strip()):
        rates = {}
        for field in _PRICES:
            value = storage._get("CALDER_CEREBRAS_" + field.upper())
            if value:
                rates[field] = float(value)
        yield dict(id="cerebras-" + sha256(model.encode()).hexdigest()[:20], model=model, label=model,
                   provider="Cerebras", base_url=model_profiles.CEREBRAS, key_env="CEREBRAS_API_KEY",
                   max_tokens_field="max_completion_tokens", stream_usage=False, **rates)


_FINISH = {"stop", "length", "content_filter", "tool_calls"}
_THOUGHT = re.compile(r"<(/?)(think|analysis|thinking|reasoning|thought)(?:\s[^>]*)?>", re.I)


class ProviderRejected(ValueError):
    """Expose an actionable status without forwarding a service's response body."""
    def __init__(self,status):
        message={
            400:"Check the model's reasoning, tool and output format settings.",
            401:"Check the provider API key on the server.",
            403:"Check the provider account's access to this model.",
            404:"Check the model ID and provider endpoint.",
            429:"Provider rate or quota limit reached."
        }.get(status,"Check the provider's availability and model settings.")
        super().__init__(f"Model request rejected (HTTP {status}). {message}")


class CompletionLimit(ValueError):
    """A safe, fixed message for a response cut off before it was complete."""
    def __init__(self):
        super().__init__("The model reached its token limit before finishing. "
                         "Reduce reasoning effort on the model server or ask a shorter question.")


def completion_limit(profile, answer_tokens):
    """Reserve space for reasoning only when requested or advertised by the endpoint."""
    return _token_limit(_selected(profile) or {}, answer_tokens)


def _token_limit(row, answer_tokens):
    config = row.get("policy", _DEFAULTS)
    effort = config["reasoning_effort"]
    enabled = row.get("reasoning_default", False) if effort == "default" else effort != "none"
    return (config.get("max_tokens") or answer_tokens) + (config["reasoning_tokens"] if enabled else 0)


def _profiles():
    from .operations import current_owner
    saved = getattr(current_owner(), "model_preferences", {})
    chats = lmstudio.chat_profiles()
    rows = [dict(item, provider="LM Studio", base_url=lmstudio.endpoint().geturl(),
                 label="Server primary" if item["id"] == "lmstudio" and len(chats)>1 else item["model"],
                 input_per_million=0, output_per_million=0) for item in chats]
    ollama = (storage._get("CALDER_OLLAMA_MODEL") or "").strip()
    if ollama:
        rows.append(dict(id="ollama", provider="Ollama", model=ollama, label=ollama,
                         base_url="http://127.0.0.1:11434/v1", input_per_million=0, output_per_million=0))
    profiles = {}
    try:
        extra = json.loads(storage._get("CALDER_PROVIDERS_JSON") or "[]")
        if not isinstance(extra, list):
            raise ValueError()
        for index, row in enumerate([*rows, *_cerebras(), *extra]):
            if not isinstance(row, dict) or set(row) - _FIELDS:
                raise ValueError()
            if any(not isinstance(row[k], str) or not row[k].strip() or len(row[k]) > 512
                   for k in ("id", "label", "provider", "model")):
                raise ValueError()
            key = row["id"]
            if key in profiles or not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,79}", key):
                raise ValueError()
            studio = index < len(chats)
            if studio:
                endpoint, local = urlsplit(row["base_url"]), lmstudio.current().local
            else:
                if _studio_id(key) or key.startswith("manual-"):
                    raise ValueError()
                endpoint, local = endpoints.endpoint(row["base_url"], row.get("url_mode", "base"))
                if endpoint.scheme != "https" and (not local or endpoint.hostname == "host.docker.internal"):
                    raise ValueError()
                model_profiles.auth_fields(row)
                if row.get("output_mode", "schema") not in ("schema", "json", "prompt"):
                    raise ValueError()
            if row.get("key_env") and not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", row["key_env"]):
                raise ValueError()
            for price in _PRICES:
                value = row.get(price)
                if value is not None and (type(value) not in (int, float) or
                                          not math.isfinite(value) or not 0 <= value <= 1e9):
                    raise ValueError()
            levels = row.get("reasoning_options", [])
            if (not isinstance(levels, list) or any(v not in _EFFORTS for v in levels)
                    or type(row.get("reasoning_default", False)) is not bool
                    or type(row.get("stream_usage", True)) is not bool
                    or row.get("max_tokens_field", "max_tokens") not in ("max_tokens", "max_completion_tokens")):
                raise ValueError()
            defaults = _checked({k:row[k] for k in _DEFAULTS if k in row}, levels)
            config = {**defaults, **saved.get(_identity(row), {})}
            profiles[key] = dict(row, endpoint=endpoint, local=local, policy=config)
            # A new server version can withdraw an effort option. Keep the
            # settings page accessible so the owner can choose a supported one.
            if levels and config["reasoning_effort"] not in ("default", *levels):
                profiles[key]["policy_error"] = "Select a supported reasoning effort in Settings."
            if studio and lmstudio.trusted_lan():
                profiles[key]["trusted_lan"] = True
            if studio and key == lmstudio.primary_id():
                profiles[key]["primary"] = True
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise ValueError("Invalid model profile. Check CALDER_PROVIDERS_JSON, Cerebras rates and model settings.") from None
    for key, definition in getattr(current_owner(), "manual_profiles", {}).items():
        endpoint, local = endpoints.endpoint(definition["base_url"], definition.get("url_mode", "base"))
        row = dict(definition, id=key, endpoint=endpoint, local=local)
        row["policy"] = _checked(saved.get(_identity(row), {}), [])
        profiles[key] = row
    return profiles


def _selected(key):
    if not isinstance(key, str):
        return None
    rows = _profiles()
    primary = rows.get("lmstudio")
    if key not in rows and primary and key == lmstudio.instance_id(primary["model"]):
        return dict(primary, id=key, label=primary["model"])
    return rows.get(key)


def _public(profile):
    item = {k: profile.get(k) for k in _PUBLIC}
    if profile["id"] == "lmstudio":
        item["instance_id"] = lmstudio.instance_id(profile["model"])
    for field in ("policy", "policy_error", "trusted_lan", "primary", "reasoning_default", "reasoning_options"):
        if field in profile:
            item[field] = profile[field]
    return item


def resolve(key):
    row = _selected(key)
    return _public(row) if row else None


def writer_signature(key):
    """Allow sampling variants while preventing a duplicate alias from voting twice."""
    row = _selected(key)
    if not row:
        raise ValueError("Choose an available participant model.")
    cfg = row["policy"]
    fields = (*sorted(_RANGES), "reasoning_effort", "reasoning_tokens", "omit_temperature", "writer_mode")
    target = endpoints.destination(row["base_url"], row.get("url_mode", "base"))
    return (target, row["model"], *(cfg[k] for k in fields))


def policy(profile):
    return dict((_selected(profile) or {}).get("policy", _DEFAULTS))


def default_local():
    local = [row for row in catalog() if row["local"]]
    return next((row["id"] for row in local if row.get("primary")), local[0]["id"] if len(local)==1 else "")


def catalog():
    return [_public(row) for row in _profiles().values()]


def revision():
    """Bind the browser's choices to the actual destinations and rates, never to API keys."""
    rows = [{k: p[k] for k in _FIELDS | {"policy", "credential"} if k in p} for p in _profiles().values()]
    rows.append(dict(discover=lmstudio.discovery()))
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


def _packets(response, max_tokens):
    """Read server-sent events incrementally, including the final usage-only packet."""
    if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError()
        yield json.loads(raw)
        return
    # SSE repeats the model, identifiers and metadata on every token. Limit
    # individual events separately so a long, valid stream can still finish.
    left, data, finished = _LIMIT + min(max_tokens, 163840) * 512, [], False
    event_bytes = 0
    while True:
        line = response.readline(min(_LIMIT, left) + 1)
        left -= len(line)
        event_bytes += len(line)
        if left < 0 or event_bytes > _LIMIT:
            raise ValueError()
        if not line.strip():
            event_bytes = 0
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


def _completion(response, profile, key, on_event, max_tokens):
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

    for packet in _packets(response, max_tokens):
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
    selected = _selected(profile)
    if not selected:
        raise ValueError("Select an available model profile.")
    if selected.get("policy_error"):
        raise ValueError(selected["policy_error"])
    if max_tokens is None:
        max_tokens = _token_limit(selected, 640)
    config = selected["policy"]
    if config["omit_temperature"]:
        temperature = None
    elif config["temperature"] is not None:
        temperature = config["temperature"]
    if tools and tool_choice is None and config["tool_choice"] == "required":
        tool_choice = "required"
    original = response_format
    messages, response_format = output_formats.prepare(selected.get("output_mode", "schema"), messages, response_format)
    budget = current_budget.get()
    options = {k:v for k,v in dict(tools=tools, response_format=response_format,
                                   temperature=temperature, tool_choice=tool_choice).items() if v is not None}
    if budget:
        if original and original is not response_format and original.get("type") == "json_schema":
            options["schema_name"] = original["json_schema"].get("name")
        ticket = budget.reserve(selected, messages, options, max_tokens)
    response = None
    try:
        with operations.model_call(operations.current_owner(), profile):
            def forward(event):
                telemetry.event(event)
                if on_event:
                    on_event(event)
            response = _send(selected, messages, tools, response_format, forward, trace, max_tokens,
                             tool_choice, temperature, budget)
        return response
    finally:
        if budget:
            budget.finish(ticket, response)


def _send(selected, messages, tools, response_format, on_event, trace, max_tokens,
          tool_choice, temperature, budget):
    # Use the same destination and policy that were used for format selection and budgeting.
    key, auth = model_profiles.authorization(selected)
    config = selected["policy"]
    body = dict(model=selected["model"], messages=messages, stream=config["stream"])
    if temperature is not None:
        body["temperature"] = temperature
    for field in _RANGES.keys() - {"temperature", "max_tokens"}:
        if config[field] is not None:
            body[field] = config[field]
    body[selected.get("max_tokens_field", "max_tokens")] = max_tokens
    if config["stream"] and selected.get("stream_usage", True):
        body["stream_options"] = {"include_usage": True}
    if config["reasoning_effort"] != "default":
        effort = config["reasoning_effort"]
        # LM Studio discovery reports a binary "on" option. Its Chat
        # Completions endpoint accepts a positive effort level instead.
        body["reasoning_effort"] = "medium" if _studio_id(selected["id"]) and effort == "on" else effort
    if tools and config["parallel_tools"] != "auto":
        body["parallel_tool_calls"] = config["parallel_tools"] == "parallel"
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
        accept = "text/event-stream, application/json" if config["stream"] else "application/json"
        headers = {"Content-Type": "application/json", "Accept": accept}
        headers.update(auth)
        target = endpoints.request_target(endpoint, selected.get("url_mode", "base"))
        conn.request("POST", target, raw.encode(), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderRejected(response.status)
        result, finish = _completion(response, selected, key, on_event, max_tokens)
        if trace is not None:
            out = trace.setdefault("outputs", {})
            out.update(deepcopy(result))
            if finish:
                out["finish_reason"] = finish
        if finish == "length":
            raise CompletionLimit()
        return result
    except (CompletionLimit, ProviderRejected):
        raise
    except (HTTPException, OSError, TypeError, ValueError, LookupError, AttributeError, OverflowError, RecursionError):
        raise ValueError("Model request failed. Check the selected server, model and response format.") from None
    finally:
        conn.close()
