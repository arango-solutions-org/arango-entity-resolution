"""
Shared ArangoDB connection helpers for MCP tools/resources.
"""
from __future__ import annotations

import os


def get_arango_hosts(host: str, port: int) -> str:
    """
    Build ArangoClient hosts URL honoring endpoint/tls environment settings.

    Priority:
    1) ARANGO_ENDPOINT / ARANGO_HOSTS (if provided with scheme)
    2) host argument + ARANGO_TLS flag
    """
    endpoint = (os.getenv("ARANGO_ENDPOINT") or os.getenv("ARANGO_HOSTS") or "").strip()
    if endpoint:
        return endpoint

    host_text = (host or "").strip()
    if host_text.startswith("http://") or host_text.startswith("https://"):
        return host_text

    tls_value = (os.getenv("ARANGO_TLS") or "").strip().lower()
    use_tls = tls_value in {"1", "true", "yes", "on"}
    scheme = "https" if use_tls else "http"

    # If host already includes a port, avoid appending another.
    if ":" in host_text and not host_text.startswith("["):
        return f"{scheme}://{host_text}"
    return f"{scheme}://{host_text}:{port}"


#: How long the reachability probe waits for a server to answer.
PROBE_TIMEOUT_SECONDS = 3.0


def check_reachable(hosts: str, timeout: float = PROBE_TIMEOUT_SECONDS) -> None:
    """Raise ``ConnectionError`` at once when no ArangoDB answers at ``hosts``.

    python-arango's default client retries a failed connection three times
    with 0, 2 and 4 second backoffs, and its host resolver repeats that three
    times: an unreachable server took about 18 seconds to report, so
    ``arango-er ui`` sat silent before starting. This makes one attempt with
    no retries. Any HTTP answer, a 401 included, means a server is there; the
    caller then connects with the normal client, whose retries still cover a
    reachable server's hiccups.
    """
    from arango import ArangoClient
    from arango.exceptions import ArangoServerError
    from arango.http import DefaultHTTPClient

    client = ArangoClient(
        hosts=hosts,
        resolver_max_tries=1,
        http_client=DefaultHTTPClient(request_timeout=timeout, retry_attempts=0, backoff_factor=0),
    )
    try:
        client.db("_system", verify=False).version()
    except ArangoServerError:
        return  # it answered, with an error such as 401: a server is there
    except Exception as exc:
        raise ConnectionError(f"No ArangoDB answered at {hosts} within {timeout:g}s ({exc})") from exc
