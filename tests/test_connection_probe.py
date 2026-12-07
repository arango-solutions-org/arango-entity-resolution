"""An unreachable ArangoDB is reported at once, not after python-arango's retries.

python-arango's default client retries a failed connection three times with
0, 2 and 4 second backoffs, and its host resolver repeats that three times, so
`arango-er ui` pointed at a server that was not there sat silent for about 18
seconds before starting. These run against real sockets: a port nothing
listens on, and a small HTTP server standing in for ArangoDB.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from entity_resolution.mcp.connection import check_reachable

pytestmark = pytest.mark.unit


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Arango(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):  # noqa: N802 - the http.server hook name
        body = (
            {"server": "arango", "version": "3.12.0", "license": "community"}
            if self.status == 200
            else {"error": True, "code": 401, "errorNum": 11, "errorMessage": "not authorized"}
        )
        payload = json.dumps(body).encode()
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


@pytest.fixture(params=[200, 401], ids=["open", "auth-required"])
def server(request):
    handler = type("Handler", (_Arango,), {"status": request.param})
    httpd = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_nothing_listening_is_reported_at_once() -> None:
    hosts = f"http://127.0.0.1:{_closed_port()}"
    started = time.monotonic()
    with pytest.raises(ConnectionError, match="No ArangoDB answered"):
        check_reachable(hosts)
    assert time.monotonic() - started < 2.0  # was ~18 s with the default retries


def test_any_answer_counts_as_reachable_even_401(server) -> None:
    # A server demanding a password is there; the real connection reports the 401.
    check_reachable(server)


def test_the_cli_connection_fails_fast_on_an_unreachable_server() -> None:
    from entity_resolution.cli import _get_db_from_options

    started = time.monotonic()
    with pytest.raises(ConnectionError):
        _get_db_from_options("_system", "127.0.0.1", _closed_port(), "root", "x")
    assert time.monotonic() - started < 2.0
