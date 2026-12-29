"""Validated LM Studio addresses and per-request model discovery."""
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from ipaddress import ip_address, ip_network
import json
from threading import Lock
from time import monotonic
from typing import NamedTuple
from urllib.parse import urlsplit

from . import storage

_HOSTS = ("localhost", "127.0.0.1", "::1", "host.docker.internal")
_PRIVATE_LAN = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))
_LAN = _PRIVATE_LAN + (ip_network("100.64.0.0/10"),)


class Connection(NamedTuple):
    host: str
    port: int
    scheme: str
    network_embeddings: bool
    chat_model: str = ""

    @property
    def local(self):
        return self.host in _HOSTS

    @property
    def target(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return urlsplit(f"{self.scheme}://{host}:{self.port}/v1")


def connection(host, port, scheme="http", network_embeddings=False, chat_model=""):
    if scheme not in ("http", "https") or type(network_embeddings) is not bool:
        raise ValueError("Choose HTTP or HTTPS and a valid embedding permission.")
    if chat_model != "" and not _valid_name(chat_model):
        raise ValueError("Choose a valid primary chat model.")
    if type(port) not in (str, int) or not (str(port).isascii() and str(port).isdecimal()
            and len(str(port)) <= 5 and 1 <= int(port) <= 65535):
        raise ValueError("Enter a port from 1 to 65535.")
    host = host.strip() if isinstance(host, str) else ""
    if host not in _HOSTS:
        try:
            address = ip_address(host)
        except ValueError:
            raise ValueError("Enter an IP address without a protocol, path or port.") from None
        if (address.is_unspecified or address.is_multicast or address.is_link_local
                or getattr(address, "scope_id", None) or getattr(address, "ipv4_mapped", None)):
            raise ValueError("Choose a reachable LM Studio computer.")
        host = str(address)
        if host not in _HOSTS and not any(address in net for net in _LAN):
            if not address.is_global or address.is_reserved:
                raise ValueError("Choose a private network or public server IP.")
            if scheme != "https":
                raise ValueError("Public IP addresses require HTTPS with a valid certificate.")
    return Connection(host, int(port), scheme, network_embeddings and host not in _HOSTS, chat_model)


def default():
    return connection(storage._get("CALDER_LM_STUDIO_HOST", "127.0.0.1"),
                      storage._get("CALDER_LM_STUDIO_PORT", "1234"),
                      storage._get("CALDER_LM_STUDIO_SCHEME", "http"),
                      storage._get("CALDER_LM_STUDIO_NETWORK_EMBEDDINGS", "0") == "1",
                      storage._get("CALDER_MODEL", "").strip())


def current():
    from .operations import current_owner
    return getattr(current_owner(), "lmstudio", None) or default()


def discovery(owner=None):
    """An explicit owner choice takes priority over saved destinations and server defaults."""
    if owner is None:
        from .operations import current_owner
        owner = current_owner()
    enabled = getattr(owner, "model_discovery", None)
    if type(enabled) is bool:
        return enabled
    return getattr(owner, "lmstudio", None) is not None or storage._get("CALDER_LM_STUDIO_DISCOVER", "0") == "1"


def trusted_lan():
    """Skip repeated chat prompts only for a private connection the operator configured."""
    from .operations import current_owner
    owner = current_owner()
    if getattr(owner, "accounts", None) and not getattr(owner, "lmstudio", None):
        return False
    config = current()
    if config.local:
        return False
    address = ip_address(config.host)
    return any(address in net for net in _PRIVATE_LAN)


class Models(NamedTuple):
    chat: str = ""
    embedding: str = ""


class _Chat(NamedTuple):
    model: str
    reasoning_default: bool = False
    reasoning_options: tuple = ()


class _Selection(NamedTuple):
    chats: tuple = ()
    embedding: str = ""
    chat: str = ""

    def primary_id(self):
        if not self.chat:
            return ""
        return "lmstudio" if len(self.chats) == 1 else instance_id(self.chat)


def instance_id(model):
    """Keep loaded instance names, including slashes and spaces, out of profile IDs."""
    return "lmstudio-" + sha256(model.encode("utf-8")).hexdigest()[:24]


def _valid_name(value):
    return (isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable()
            and value == value.strip())


def _chat(name, row, instance):
    # Metadata applies to the model unless an instance declares its own capabilities.
    reasoning = {}
    for item in (row, instance):
        caps = item.get("capabilities")
        if isinstance(caps, dict) and isinstance(caps.get("reasoning"), dict):
            reasoning.update(caps["reasoning"])
    options = reasoning.get("allowed_options")
    values = {s.lower() for s in options if isinstance(s, str)} if isinstance(options, list) else set()
    if "off" in values:
        values.add("none")
    levels = ("on", "minimal", "low", "medium", "high", "xhigh", "max")
    default = reasoning.get("default")
    enabled = default is True or isinstance(default, str) and default.lower() in levels
    return _Chat(name, enabled, tuple(s for s in ("none", *levels) if s in values))


def endpoint():
    return current().target


def _instances(rows, kind):
    """Prefer typed loaded instances to installed model keys."""
    installed, loaded = {}, {}
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != kind:
            continue
        key = row.get("key")
        if _valid_name(key):
            installed[key] = (row, {})
        instances = row.get("loaded_instances")
        if isinstance(instances, list):
            for instance in instances:
                name = instance.get("id") if isinstance(instance, dict) else None
                if _valid_name(name):
                    loaded[name] = (row, instance)
    return loaded or installed


def _discover(target, *, testing=False):
    # The OpenAI-compatible /v1/models list does not distinguish embeddings from chat.
    client = HTTPSConnection if target.scheme == "https" else HTTPConnection
    conn = client(target.hostname, target.port, timeout=5 if testing else 2)
    try:
        conn.request("GET", "/api/v1/models", headers={"Accept": "application/json"})
        res = conn.getresponse()
        if res.status != 200:
            if testing and res.status in (401, 403):
                raise PermissionError()
            raise ValueError()
        raw = res.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError()
        payload = json.loads(raw)
        rows = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise ValueError()
    except PermissionError:
        if testing:
            raise ValueError("LM Studio requires authorization. Check server access settings.") from None
        return _Selection()
    except (HTTPException, OSError, ValueError, RecursionError):
        if testing:
            raise ValueError("Could not read the LM Studio model list. Check the IP, port, protocol and server access.") from None
        return _Selection()
    finally:
        conn.close()
    models = _instances(rows, "llm")
    chats = tuple(_chat(name, *models[name]) for name in sorted(models))
    embeddings = _instances(rows, "embedding")
    embedding = next(iter(embeddings)) if len(embeddings) == 1 else ""
    if testing and not (chats or embedding):
        raise ValueError("LM Studio responded. Load a chat model or a single embedding model and test again.")
    return _Selection(chats, embedding, chats[0].model if len(chats) == 1 else "")


_lock = Lock()
_cache = {}


def models():
    selected = _selection()
    return Models(selected.chat, selected.embedding)


def primary_id():
    return _selection().primary_id()


def chat_profiles():
    """Expose a default alias only when an instance is unambiguous or explicitly selected."""
    selected = _selection()
    profiles = []
    for item in selected.chats:
        metadata = dict(model=item.model, reasoning_default=item.reasoning_default,
                        reasoning_options=list(item.reasoning_options))
        if item.model == selected.chat:
            profiles.insert(0, dict(id="lmstudio", **metadata))
        if len(selected.chats) > 1 or not selected.chat:
            profiles.append(dict(id=instance_id(item.model), **metadata))
    return profiles


def _selection(owner=None):
    from .operations import current_owner
    if owner is None:
        owner = current_owner()
    discover = discovery(owner)
    if discover and getattr(owner, "lmstudio_models", None) is not None:
        return owner.lmstudio_models
    override = getattr(owner, "lmstudio", None)
    selected = _models(override or default(), override is not None, discover)
    if hasattr(owner, "lmstudio_models"):
        owner.lmstudio_models = selected if discover else None
    return selected


def _models(settings, override, discover):
    allow_vectors = settings.local or settings.network_embeddings
    chat = settings.chat_model
    embedding = "" if override or not allow_vectors else storage._get("CALDER_EMBED_MODEL", "").strip()
    if not discover:
        # Manual mode never consults a discovered list or probes the server.
        # Environment pins belong to the server-configured destination only.
        if override:
            return _Selection()
        return _Selection((_Chat(chat),) if chat else (), embedding, chat)
    target = settings.target
    with _lock:
        # Share only server metadata. Apply the owner's choice outside the cache.
        found, retry = _cache.get(target, (_Selection(), 0))
        if monotonic() >= retry:
            available = _discover(target)
            found = available._replace(embedding=found.embedding or available.embedding)
            _cache[target] = (found, monotonic() + 10)
    selected = found._replace(embedding=(embedding or found.embedding) if allow_vectors else "")
    if not chat:
        return selected
    if any(item.model == chat for item in selected.chats):
        return selected._replace(chat=chat)
    if override:
        # An unloaded primary must not silently redirect saved workflows to another model.
        return selected._replace(chat="")
    # An explicit server-side pin works even when the discovery endpoint is unavailable.
    return selected._replace(chat=chat, chats=(*selected.chats, _Chat(chat)))


def can_manage(owner):
    from .operations import allow
    return allow(owner, "admin") and allow(owner, "model")


def attach(owner):
    """Bind one immutable destination to the whole request or scheduled step."""
    owner.lmstudio_models = None
    if not can_manage(owner):
        return
    from . import providers
    with storage.connect(owner.database, owner=owner) as db:
        providers.attach(owner, db)
        row = db.execute("""SELECT revision, host, port, scheme, network_embeddings, chat_model
                            FROM lmstudio_settings WHERE owner=%s""", (str(owner),)).fetchone()
    owner.lmstudio_revision = row[0] if row else 0
    owner.lmstudio = connection(*row[1:]) if row and row[1] else None


def public_settings(owner):
    if not can_manage(owner):
        return None
    override = getattr(owner, "lmstudio", None)
    config = override or default()
    selected = _selection(owner)
    return dict(**config._asdict(), local=config.local, overridden=bool(override), discover=discovery(owner),
                primary_id=selected.primary_id(), chats=[c.model for c in selected.chats],
                revision=getattr(owner, "lmstudio_revision", 0))


def configure(owner, body):
    from . import operations
    operations.require(owner, "admin")
    operations.require(owner, "model")
    action = body["action"]
    reset = action == "lmstudio_reset"
    if not reset:
        config = connection(body.get("host"), body.get("port"), body.get("scheme"),
                            body.get("network_embeddings", False), body.get("chat_model", ""))
        if action == "lmstudio_save" and not config.local and body.get("confirm_network") is not True:
            raise ValueError("Confirm the network destination before saving this connection.")
        # A probe sends no prompts, files, credentials or browser-supplied paths.
        found = _discover(config.target, testing=True)
        chats = [c.model for c in found.chats]
        primary = config.chat_model or found.chat
        result = dict(chat=primary if primary in chats else "", chats=chats,
                      embedding=found.embedding, local=config.local)
        if action == "lmstudio_test":
            return result
        if config.chat_model and config.chat_model not in chats:
            raise ValueError("The primary chat model is unavailable. Test the connection and choose again.")
        if not chats and not (config.local or config.network_embeddings):
            raise ValueError("No chat model found. Choose a chat server or allow network embeddings.")
    if action not in ("lmstudio_save", "lmstudio_reset"):
        raise ValueError("Unknown connection action.")
    with storage.connect(owner.database, owner=owner) as db:
        storage.lock(db, "lmstudio", str(owner))
        row = db.execute("SELECT revision FROM lmstudio_settings WHERE owner=%s", (str(owner),)).fetchone()
        revision = row[0] if row else 0
        if type(body.get("revision")) is not int or body["revision"] != revision:
            raise ValueError("The connection changed in another tab. Refresh Settings and try again.")
        values = (None, None, None, False, "") if reset else tuple(config)
        db.execute("""INSERT INTO lmstudio_settings(owner,revision,host,port,scheme,network_embeddings,chat_model)
                      VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(owner) DO UPDATE SET
                      revision=excluded.revision,host=excluded.host,port=excluded.port,
                      scheme=excluded.scheme,network_embeddings=excluded.network_embeddings,
                      chat_model=excluded.chat_model""",
                   (str(owner), revision + 1, *values))
        operations._event(db, owner, action)
    if reset:
        return {"ok": True}
    with _lock:
        _cache[config.target] = (found, monotonic() + 10)
    return result
