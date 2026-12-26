"""Which hosts a Workbench without a token answers to.

Binding to loopback keeps other machines out, but not other web pages: a page
open in the same browser can point its own domain name at 127.0.0.1 and then
read the API as if it were same-origin, or simply post to it. Such a request
still names the page's domain, in ``Host`` or in ``Origin``, so those are what
is checked.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

_HOST_HEADER = re.compile(r"(?P<name>[a-z0-9._-]+|\[[0-9a-f:.]+\])(?::[0-9]+)?", re.IGNORECASE)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _host_name(host_header: str) -> Optional[str]:
    match = _HOST_HEADER.fullmatch(host_header)
    return match["name"].strip("[]").lower() if match else None


class RequestSourceMiddleware:
    """Refuse requests addressed to, or sent by a page on, a host not allowed.

    ``allowed_hosts`` are bare names, without a port. ``allowed_origins`` are
    full origins, as CORS uses them.
    """

    def __init__(self, app: Any, allowed_hosts: Iterable[str], allowed_origins: Iterable[str] = ()):
        self.app = app
        self.allowed_hosts = {h.strip("[]").lower() for h in allowed_hosts}
        self.allowed_origins = {o.rstrip("/").lower() for o in allowed_origins}

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        refusal = self._refusal(scope) if scope["type"] in ("http", "websocket") else None
        if refusal is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": refusal})
        else:
            from starlette.responses import JSONResponse

            await JSONResponse({"detail": refusal}, status_code=403)(scope, receive, send)

    def _refusal(self, scope: Any) -> Optional[str]:
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        if _host_name(host) not in self.allowed_hosts:
            return (
                "This Workbench has no access token, so it only answers to the hosts it "
                "was started for. Add this one to ER_UI_ALLOWED_HOSTS, or set ER_UI_AUTH_TOKEN."
            )
        origin = headers.get("origin")
        changes_something = scope["type"] == "websocket" or scope["method"] not in _SAFE_METHODS
        if origin is None or not changes_something or self._origin_is_ours(origin.lower(), host.lower()):
            return None
        return "Refused: this request was sent by a page on another site."

    def _origin_is_ours(self, origin: str, host: str) -> bool:
        if origin in self.allowed_origins:
            return True
        try:
            parts = urlsplit(origin)
            # A proxy may rewrite Host, so a page on a host the operator named
            # counts too. Loopback names don't: any local program can serve one.
            named = self.allowed_hosts - LOOPBACK_HOSTS
            return bool(parts.netloc) and (parts.netloc == host or parts.hostname in named)
        except ValueError:
            return False
