"""Where a connection comes from, read one way for every entry point.

The CLI, the MCP server and ``arangoimport`` each read the connection variables
themselves. They disagreed about the aliases, some dropped the ``https`` of
``ARANGO_ENDPOINT`` and then sent the password in the clear, and an
``ARANGO_ENDPOINT`` left in the environment outranked a host the caller had
passed explicitly.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from .constants import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_USERNAME

_SCHEMES = ("http://", "https://")


def first_env(*names: str) -> Optional[str]:
    """The first of these variables that is set to something, or None."""
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return None


def tls_requested() -> bool:
    """Whether ``ARANGO_TLS`` asks for https where no URL says."""
    return (os.getenv("ARANGO_TLS") or "").strip().lower() in {"1", "true", "yes", "on"}


def server_url(host: str, port: int, tls: Optional[bool] = None) -> str:
    """The URL for a host and port.

    A host that is already a URL is returned as it is. ``tls=None`` leaves the
    scheme of a bare host to ``ARANGO_TLS``.
    """
    host = (host or "").strip()
    if host.lower().startswith(_SCHEMES):
        return host
    scheme = "https" if (tls_requested() if tls is None else tls) else "http"
    if host.count(":") > 1 and not host.startswith("["):
        host = f"[{host}]"  # a bare IPv6 address
    elif host.count(":") == 1:
        return f"{scheme}://{host}"  # it brings its own port
    return f"{scheme}://{host}:{port}"


def with_port(host: str, port: int) -> str:
    """``host`` with this port, when it is a URL that would otherwise ignore it."""
    if not host.lower().startswith(_SCHEMES):
        return host
    parts = urlsplit(host)
    name = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
    return parts._replace(netloc=f"{name}:{port}").geturl()


def connection_from_env(*, prefer_endpoint: bool = False) -> Dict[str, Any]:
    """Server and credentials from the environment, without a database name.

    Keys: ``host``, ``port``, ``tls``, ``username``, ``password``. The database
    is left out because its default differs between entry points on purpose.

    ``ARANGO_HOST`` and ``ARANGO_ENDPOINT`` (or ``ARANGO_HOSTS``) can both be
    set. The host wins, unless ``prefer_endpoint``, which is the order the MCP
    server has always used; ``host`` is then the endpoint's whole URL.
    """
    endpoint = first_env("ARANGO_ENDPOINT", "ARANGO_HOSTS")
    named_host = first_env("ARANGO_HOST", "ARANGO_DB_HOST")
    named_port = first_env("ARANGO_PORT", "ARANGO_DB_PORT")

    endpoint_host = endpoint_port = None
    endpoint_tls = False
    if endpoint:
        first = endpoint.split(",")[0].strip()
        parts = urlsplit(first if "://" in first else f"//{first}")
        endpoint_host, endpoint_port = parts.hostname, parts.port
        endpoint_tls = parts.scheme.lower() == "https"

    host = named_host or endpoint_host
    port = named_port or endpoint_port
    tls = tls_requested() or (endpoint_tls and (host or "").lower() == endpoint_host)
    if prefer_endpoint and endpoint:
        host = endpoint
    return {
        "host": host or DEFAULT_HOST,
        "port": int(port or DEFAULT_PORT),
        # The endpoint's https is about its own server, not any other host.
        "tls": tls,
        "username": first_env("ARANGO_USERNAME", "ARANGO_USER", "ARANGO_ROOT_USERNAME") or DEFAULT_USERNAME,
        "password": first_env("ARANGO_PASSWORD", "ARANGO_ROOT_PASSWORD") or "",
    }
