"""
Shared ArangoDB connection helpers for MCP tools/resources.
"""
from __future__ import annotations

from entity_resolution.utils.connection_env import server_url


def get_arango_hosts(host: str, port: int) -> str:
    """The ``ArangoClient`` hosts URL for the server the caller names.

    ``host`` may be a full URL; ``ARANGO_TLS`` sets the scheme of a bare one.
    ``ARANGO_ENDPOINT`` is not consulted: it used to win over the arguments, so
    a call naming localhost went to whatever server the environment named. The
    MCP server and the CLI read it when they work out the host to pass here.
    """
    return server_url(host, port)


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
