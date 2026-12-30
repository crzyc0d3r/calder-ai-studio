"""Validate Chat Completions destinations without connecting or resolving DNS."""
from ipaddress import ip_address
import re
from urllib.parse import urlsplit

from . import lmstudio


_AUTHORITY = re.compile(r"(?:\[[a-fA-F0-9:.]+\]|[a-zA-Z0-9_.-]+)(?::[0-9]{1,5})?")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_SERVICE = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?")
_NUMERIC_HOST = re.compile(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+))*")
_VERSION = re.compile(
    r"(?:v?\d{1,8}(?:[._-]\d{1,8}){0,3}(?:[._-]?(?:alpha|beta|rc|preview|stable)\d{0,4})?"
    r"|latest|preview|beta|stable)", re.I)
_METADATA = {"100.100.100.200", "168.63.129.16", "fd00:ec2::254"}
_CHAT = "/chat/completions"


def _local(host, port, scheme):
    if host in ("localhost", "host.docker.internal"):
        return True
    try:
        address = ip_address(host)
    except ValueError:
        # Single-label service names are useful on a container network. Neither
        # these nor LAN addresses qualify for implicit trust or local credentials.
        labels = host.split(".")
        if (_NUMERIC_HOST.fullmatch(host) or len(host) > 253
                or {"metadata", "instance-data", "metadata-service"} & set(labels)):
            raise ValueError("Choose a valid model server host.") from None
        if len(labels) == 1 and _SERVICE.fullmatch(host):
            return False
        if (len(labels) < 2 or not all(_DNS_LABEL.fullmatch(label) for label in labels)
                or not labels[-1][0].isalpha()):
            raise ValueError("Choose a valid model server host.") from None
        if scheme != "https" and not host.endswith((".local", ".internal", ".lan", ".home.arpa")):
            raise ValueError("Use HTTPS for a public model server.") from None
        return False
    if str(address) in _METADATA or getattr(address, "ipv4_mapped", None):
        raise ValueError("Choose a reachable model server address.")
    if address.is_loopback:
        return True
    # Reuse the connection policy for private ranges, public IPs and link-local addresses.
    lmstudio.connection(str(address), port, scheme)
    return False


def _version_query(query):
    """Only version selectors are public. Never rewrite or reorder their wire representation."""
    keys = set()
    for pair in query.split("&"):
        name, _, value = pair.partition("=")
        key = name.lower().replace("-", "").replace("_", "")
        if (not re.fullmatch(r"(?:api[-_]?)?version|v", name, re.I)
                or key in keys or not _VERSION.fullmatch(value)):
            raise ValueError("Only API version parameters are allowed in the URL.")
        keys.add(key)


def request_target(address, mode="base"):
    """Return an origin-form POST target for a validated split URL."""
    if mode not in ("base", "exact"):
        raise ValueError("Choose an API base URL or an exact Chat Completions URL.")
    path = address.path or "/"
    if (address.fragment or not re.fullmatch(r"/[a-zA-Z0-9._~:/+-]*", path)
            or "//" in path or any(piece in (".", "..") for piece in path.split("/"))):
        raise ValueError("Enter a valid model endpoint path without fragments or traversal.")
    if mode == "base":
        path = path.rstrip("/")
        if path.endswith("/responses"):
            raise ValueError("Use a Chat Completions API base URL.")
        if not path.endswith(_CHAT):
            path += _CHAT
    if address.query:
        _version_query(address.query)
        return path + "?" + address.query
    return path


def endpoint(url, mode="base"):
    """Return the parsed URL and whether the destination is a trusted local host."""
    # Validate before urlsplit, which strips certain controls and whitespace.
    if (not isinstance(url, str) or not 0 < len(url) <= 1024 or not url.isascii()
            or not url.isprintable() or re.search(r"[\s\\#@%]", url) or url.endswith("?")):
        raise ValueError("Enter a model URL without credentials, escapes or fragments.")
    try:
        address = urlsplit(url)
        host, port = address.hostname, address.port
    except ValueError:
        raise ValueError("Check the model server address and port.") from None
    if (not host or address.scheme not in ("http", "https") or port == 0
            or not _AUTHORITY.fullmatch(address.netloc)):
        raise ValueError("Enter a valid HTTP or HTTPS model URL.")
    request_target(address, mode)
    local = _local(host, port or (443 if address.scheme == "https" else 80), address.scheme)
    return address, local


def destination(url, mode="base"):
    """Bind credentials to the same origin, path and query that the client will actually POST."""
    address, _ = endpoint(url, mode)
    host = address.hostname
    if ":" in host:
        host = f"[{ip_address(host)}]"
    if address.port and address.port != (443 if address.scheme == "https" else 80):
        host += f":{address.port}"
    return f"{address.scheme}://{host}{request_target(address, mode)}"
