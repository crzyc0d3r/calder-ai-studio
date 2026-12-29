"""Owner-scoped endpoint definitions and destination-bound server credentials."""
import json
import math
import re
from secrets import token_hex
from threading import RLock

from . import storage
from .endpoints import destination, endpoint

RATES = ("input_per_million", "output_per_million")
_DEFAULTS = dict(credential="", url_mode="base", output_mode="schema",
                 auth_header="Authorization", auth_scheme="bearer", max_tokens_field="max_tokens", stream_usage=True,
                 input_per_million=None, output_per_million=None)
_REQUIRED = {"label", "provider", "model", "base_url"}
CEREBRAS = "https://api.cerebras.ai/v1"


def _text(value, maximum=512):
    return isinstance(value, str) and 0 < len(value) <= maximum and value.strip() == value and value.isprintable()


_sessions = {}
_key_lock = RLock()
_RESERVED = {"host", "connection", "proxy", "cookie", "set-cookie", "transfer-encoding", "te",
             "trailer", "upgrade", "keep-alive", "expect", "origin", "referer", "user-agent",
             "accept", "forwarded", "via", "range", "x-http-method-override", "x-original-url",
             "x-rewrite-url", "x-http-method", "x-method-override"}


def auth_fields(row):
    name = row.get("auth_header", "Authorization")
    scheme = row.get("auth_scheme", "bearer")
    if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9-]{0,79}", name)
            or name.lower() in _RESERVED
            or name.lower().startswith(("content-", "proxy-", "x-forwarded-", "sec-", "accept-"))
            or scheme not in ("bearer", "raw")
            or (scheme == "bearer" and name.lower() != "authorization")):
        raise ValueError("Choose Authorization with Bearer or a valid API key header with a raw value.")
    return name, scheme


def _target(row):
    return destination(row["base_url"], row.get("url_mode", "base"))


def _check_secret(value):
    if not _text(value, 8192) or not value.isascii():
        raise ValueError("Enter a single-line API key without surrounding spaces.")
    return value


def _credential_transport(row):
    address, local = endpoint(row["base_url"], row.get("url_mode", "base"))
    if not local and address.scheme != "https":
        raise ValueError("Use HTTPS for API keys sent outside the local computer.")


def _bindings():
    """A client can pick a binding but can never supply an environment variable name."""
    result = {}
    try:
        extra = json.loads(storage._get("CALDER_MODEL_KEYS_JSON") or "{}")
        if not isinstance(extra, dict):
            raise ValueError()
        cerebras = storage._get("CEREBRAS_API_KEY", "")
        if cerebras:
            if "cerebras" in extra:
                raise ValueError()
            extra["cerebras"] = dict(label="Cerebras", base_url=CEREBRAS, api_key=cerebras)
        for uid, entry in extra.items():
            if (not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", uid) or not isinstance(entry, dict)
                    or set(entry) - {"label", "base_url", "api_key", "url_mode", "auth_header", "auth_scheme"}
                    or not _text(entry.get("label", uid), 100)):
                raise ValueError()
            _credential_transport(entry)
            name, scheme = auth_fields(entry)
            result[uid] = dict(label=entry.get("label", uid), base_url=entry["base_url"],
                               url_mode=entry.get("url_mode", "base"), auth_header=name,
                               auth_scheme=scheme, api_key=_check_secret(entry["api_key"]))
    except (KeyError, ValueError, TypeError, RecursionError):
        raise ValueError("Check the server credential bindings in CALDER_MODEL_KEYS_JSON.") from None
    return result


def credentials():
    return [dict(id=uid, configured=True, **{k:v for k,v in entry.items() if k != "api_key"})
            for uid, entry in _bindings().items()]


def _binding(row):
    uid = row["credential"]
    item = _bindings().get(uid) if isinstance(uid, str) else None
    if not item or _target(item) != _target(row):
        raise ValueError("Select a credential configured for this exact Chat Completions URL.")
    return item


def _scope(owner, uid):
    return owner.database, str(owner), uid


def _signature(row):
    return _target(row), *auth_fields(row)


def session_key(owner, uid, row):
    with _key_lock:
        item = _sessions.get(_scope(owner, uid))
        return item[1] if item and item[0] == _signature(row) else ""


def pending_key(owner, uid, row, body):
    """Validate before committing the profile. Publish the key only after the commit succeeds."""
    if not row or row.get("credential") != "@session":
        if "api_key" in body:
            raise ValueError("Select a temporary API key before entering a value.")
        return None
    secret = body.get("api_key", session_key(owner, uid, row))
    return _signature(row), _check_secret(secret)


def publish_key(owner, uid, item):
    with _key_lock:
        if item:
            _sessions[_scope(owner, uid)] = item
        else:
            _sessions.pop(_scope(owner, uid), None)


def authorization(profile):
    from .operations import current_owner
    uid = profile.get("credential")
    if profile.get("key_env"):
        secret = storage._get(profile["key_env"], "")
    elif uid == "@session":
        secret = session_key(current_owner(), profile["id"], profile)
        if not secret:
            raise ValueError("Re-enter the temporary API key for this endpoint in Settings → Models.")
    elif uid:
        profile = _binding(profile)
        secret = profile["api_key"]
    else:
        return "", {}
    if not secret:
        raise ValueError("The server is missing the selected provider's API key.")
    header, scheme = auth_fields(profile)
    return secret, {header: ("Bearer " if scheme == "bearer" else "") + _check_secret(secret)}


def definition(fields):
    if not isinstance(fields, dict) or not _REQUIRED <= fields.keys() or fields.keys() - _REQUIRED - _DEFAULTS.keys():
        raise ValueError("Supply a label, provider, model ID and API base URL.")
    row = {**_DEFAULTS, **fields}
    if not all(_text(row[k]) for k in ("label", "provider", "model")):
        raise ValueError("Choose a nonempty label, provider and model ID without surrounding whitespace.")
    endpoint(row["base_url"], row["url_mode"])
    if row["url_mode"] == "base" and "?" not in row["base_url"]:
        row["base_url"] = row["base_url"].rstrip("/")
    if row["output_mode"] not in ("schema", "json", "prompt"):
        raise ValueError("Choose a supported structured output mode.")
    auth_fields(row)
    if (type(row["stream_usage"]) is not bool
            or row["max_tokens_field"] not in ("max_tokens", "max_completion_tokens")):
        raise ValueError("Choose the token limit field and usage setting for this server.")
    for name in RATES:
        cost = row[name]
        if cost is not None and (type(cost) not in (float, int) or not 0 <= cost <= 1e9 or not math.isfinite(cost)):
            raise ValueError("Enter a nonnegative price per million tokens or leave it blank.")
    uid = row["credential"]
    if uid == "@session":
        _credential_transport(row)
    elif uid != "":
        row["auth_header"], row["auth_scheme"] = auth_fields(_binding(row))
    return row


def attach(owner, db):
    data = db.execute("SELECT discover,profiles FROM calder_model_catalog WHERE owner=%s", (str(owner),)).fetchone()
    owner.model_discovery, owner.manual_profiles = data or (None, {})


def save(owner, db, action, body):
    uid = body.get("profile", "")
    profiles = owner.manual_profiles.copy()
    discover = owner.model_discovery
    if action == "model_discovery_save":
        if type(body.get("discover")) is not bool:
            raise ValueError("Choose whether to discover models.")
        discover = body["discover"]
        uid = ""
    else:
        if not isinstance(uid, str) or (uid or action == "model_profile_remove") and uid not in owner.manual_profiles:
            raise ValueError("Choose an existing manual profile.")
        if action == "model_profile_remove":
            del profiles[uid]
        else:
            uid = uid or "manual-" + token_hex(12)
            profiles[uid] = definition(body.get("definition"))
    pending = pending_key(owner, uid, profiles.get(uid), body)
    db.execute("""INSERT INTO calder_model_catalog(owner,discover,profiles)
                  VALUES (%s,%s,%s::jsonb) ON CONFLICT(owner) DO UPDATE SET
                  discover=excluded.discover,profiles=excluded.profiles""",
               (str(owner), discover, json.dumps(profiles, allow_nan=False)))
    return uid, profiles, discover, pending
