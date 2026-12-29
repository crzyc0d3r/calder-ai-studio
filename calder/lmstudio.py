"""Validated LM Studio addresses and per-request model discovery."""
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

    @property
    def local(self):
        return self.host in _HOSTS

    @property
    def target(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return urlsplit(f"{self.scheme}://{host}:{self.port}/v1")


def connection(host, port, scheme="http", network_embeddings=False):
    if scheme not in ("http", "https") or type(network_embeddings) is not bool:
        raise ValueError("Choose HTTP or HTTPS and a valid embedding permission.")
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
    return Connection(host, int(port), scheme, network_embeddings and host not in _HOSTS)


def default():
    return connection(storage._get("CALDER_LM_STUDIO_HOST", "127.0.0.1"),
                      storage._get("CALDER_LM_STUDIO_PORT", "1234"),
                      storage._get("CALDER_LM_STUDIO_SCHEME", "http"),
                      storage._get("CALDER_LM_STUDIO_NETWORK_EMBEDDINGS", "0") == "1")


def current():
    from .operations import current_owner
    return getattr(current_owner(), "lmstudio", None) or default()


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


class _Selection(NamedTuple):
    chat: str = ""
    embedding: str = ""
    reasoning: bool = False


def endpoint():
    return current().target


def _pick(rows, kind):
    """Use the sole loaded instance or sole installed model. Never guess from a filename."""
    installed, loaded = {}, {}
    for row in rows:
        if not isinstance(row, dict) or row.get("type") != kind:
            continue
        key = row.get("key")
        if isinstance(key, str) and key.strip() and len(key) <= 512:
            installed[key] = row
        instances = row.get("loaded_instances")
        if isinstance(instances, list):
            for instance in instances:
                name = instance.get("id") if isinstance(instance, dict) else None
                if isinstance(name, str) and name.strip() and len(name) <= 512:
                    loaded[name] = row
    candidates = loaded or installed
    return next(iter(candidates.items())) if len(candidates) == 1 else ("", {})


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
    chat, row = _pick(rows, "llm")
    embedding, _ = _pick(rows, "embedding")
    caps = row.get("capabilities")
    reasoning = caps.get("reasoning") if isinstance(caps, dict) else None
    default = reasoning.get("default") if isinstance(reasoning, dict) else None
    if testing and not (chat or embedding):
        raise ValueError("LM Studio responded. Load a single chat or embedding model and test again.")
    return _Selection(chat, embedding, default in ("on", "minimal", "low", "medium", "high", "xhigh"))


_lock = Lock()
_cache = {}


def models():
    selected = _selection()
    return Models(selected.chat, selected.embedding)


def reasoning_enabled():
    """Use only the reasoning default reported for this request's selected chat model."""
    return _selection().reasoning


def _selection():
    from .operations import current_owner
    owner = current_owner()
    if getattr(owner, "lmstudio_models", None) is not None:
        return owner.lmstudio_models
    selected = _models(current(), getattr(owner, "lmstudio", None) is not None)
    if hasattr(owner, "lmstudio_models"):
        owner.lmstudio_models = selected
    return selected


def _models(settings, override):
    allow_vectors = settings.local or settings.network_embeddings
    chat = "" if override else storage._get("CALDER_MODEL", "").strip()
    embedding = "" if override or not allow_vectors else storage._get("CALDER_EMBED_MODEL", "").strip()
    if (chat and (embedding or not allow_vectors)) or (
            not override and storage._get("CALDER_LM_STUDIO_DISCOVER", "0") != "1"):
        return _Selection(chat, embedding)
    target = settings.target
    with _lock:
        # Refresh unpinned chat between requests. Keep existing vectors tied to their embedder.
        found, retry = _cache.get(target, (_Selection(), 0))
        if (not chat or not found.embedding) and monotonic() >= retry:
            available = _discover(target)
            found = available._replace(embedding=found.embedding or available.embedding)
            _cache[target] = (found, monotonic() + 10)
        return _Selection(chat or found.chat, (embedding or found.embedding) if allow_vectors else "",
                          found.reasoning and (not chat or chat == found.chat))


def can_manage(owner):
    from .operations import allow
    return allow(owner, "admin") and allow(owner, "model")


def attach(owner):
    """Bind one immutable destination to the whole request or scheduled step."""
    owner.lmstudio_models = None
    if not can_manage(owner):
        return
    with storage.connect(owner.database, owner=owner) as db:
        row = db.execute("""SELECT revision, host, port, scheme, network_embeddings
                            FROM lmstudio_settings WHERE owner=%s""", (str(owner),)).fetchone()
    owner.lmstudio_revision = row[0] if row else 0
    owner.lmstudio = connection(*row[1:]) if row and row[1] else None


def public_settings(owner):
    if not can_manage(owner):
        return None
    override = getattr(owner, "lmstudio", None)
    config = override or default()
    return dict(**config._asdict(), local=config.local, overridden=bool(override),
                revision=getattr(owner, "lmstudio_revision", 0))


def configure(owner, body):
    from . import operations
    operations.require(owner, "admin")
    operations.require(owner, "model")
    action = body["action"]
    reset = action == "lmstudio_reset"
    if not reset:
        config = connection(body.get("host"), body.get("port"), body.get("scheme"),
                            body.get("network_embeddings", False))
        if action == "lmstudio_save" and not config.local and body.get("confirm_network") is not True:
            raise ValueError("Confirm the network destination before saving this connection.")
        # A probe sends no prompts, files, credentials or browser-supplied paths.
        found = _discover(config.target, testing=True)
        result = dict(chat=found.chat, embedding=found.embedding, local=config.local)
        if action == "lmstudio_test":
            return result
        if not found.chat and not (config.local or config.network_embeddings):
            raise ValueError("No chat model found. Choose a chat server or allow network embeddings.")
    if action not in ("lmstudio_save", "lmstudio_reset"):
        raise ValueError("Unknown connection action.")
    with storage.connect(owner.database, owner=owner) as db:
        storage.lock(db, "lmstudio", str(owner))
        row = db.execute("SELECT revision FROM lmstudio_settings WHERE owner=%s", (str(owner),)).fetchone()
        revision = row[0] if row else 0
        if type(body.get("revision")) is not int or body["revision"] != revision:
            raise ValueError("The connection changed in another tab. Refresh Settings and try again.")
        values = (None, None, None, False) if reset else tuple(config)
        db.execute("""INSERT INTO lmstudio_settings(owner,revision,host,port,scheme,network_embeddings)
                      VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(owner) DO UPDATE SET
                      revision=excluded.revision,host=excluded.host,port=excluded.port,
                      scheme=excluded.scheme,network_embeddings=excluded.network_embeddings""",
                   (str(owner), revision + 1, *values))
        operations._event(db, owner, action)
    if reset:
        return {"ok": True}
    with _lock:
        _cache[config.target] = (found, monotonic() + 10)
    return result
