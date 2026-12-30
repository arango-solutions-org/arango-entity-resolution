"""FastAPI application factory for the Entity Resolution UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from entity_resolution.utils.constants import __version__
from .auth import extract_request_token, resolve_reviewer, token_is_accepted
from .hosts import RequestSourceMiddleware

from .routes import (
    collections,
    clusters,
    config,
    curation,
    export,
    golden,
    metrics,
    pipeline,
    profile,
    resolve,
    review,
    ws,
)

_STATIC_DIR = Path(__file__).parent / "static"

#: Shown when this installation has no built Workbench: the API still runs,
#: but there is no page to serve.
FRONTEND_MISSING = (
    "This installation has no Workbench frontend, so there is no page to show; "
    "the API under /api still works. Releases from 3.15.2 include it: upgrade "
    "with pip install -U \"arango-entity-resolution[ui]\". In a source checkout, "
    "build it with: cd ui && npm ci && npm run build"
)


def frontend_installed(static_dir: Optional[Path] = None) -> bool:
    """Whether the built Workbench is present to serve."""
    return ((static_dir or _STATIC_DIR) / "index.html").is_file()


def _routed_path(request: Request) -> str:
    """The path the router matches on, which is the one access rules must judge.

    Not ``request.url.path``: that is parsed back out of a URL built from the
    ``Host`` header, and Starlette before 1.0.1 let ``Host: localhost/x?`` turn
    it into ``/x`` while the router still served ``/api/...``.
    """
    path: str = request.scope["path"]
    root: str = request.scope.get("root_path", "")
    return path[len(root):] if root and path.startswith(f"{root}/") else path


def create_app(
    db: Any,
    *,
    readonly: bool = False,
    allowed_origins: Optional[List[str]] = None,
    connection_params: Optional[dict[str, Any]] = None,
    collection_aliases: Optional[dict[str, str]] = None,
    auth_token: Optional[str] = None,
    reviewers: Optional[dict[str, str]] = None,
    rate_limit: Optional[int] = None,
    default_collection: Optional[str] = None,
    allowed_hosts: Optional[List[str]] = None,
    llm_base_urls: Optional[List[str]] = None,
    llm_api_key_envs: Optional[List[str]] = None,
) -> FastAPI:
    """Create and configure the FastAPI application.

    Parameters
    ----------
    db:
        A python-arango database handle.
    readonly:
        When ``True``, mutation endpoints (verdicts, pipeline runs, merges)
        return 403.
    allowed_origins:
        CORS allowed origins.  Defaults to same-origin only (empty list).
    connection_params:
        Explicit ``{"host", "port", "username", "password", "database"}``
        dict so UI routes can create secondary clients without introspecting
        the opaque ``db`` handle (python-arango v8 no longer exposes
        credentials as instance attributes).
        collection_aliases:
        Optional mapping from the library's derived collection names to actual
        collection names in the database.  For example::

            {"company_clusters": "entity_clusters",
             "company_similarity_edges": "similarTo"}
    auth_token:
        Optional shared secret.  When set, every ``/api/*`` request (except
        ``/api/health``) and every WebSocket connection must present the token
        via ``Authorization: Bearer <token>`` / ``X-API-Key`` header (or a
        ``token`` query parameter for WebSockets).  When ``None`` the API is
        unauthenticated (intended for trusted localhost use only).
    allowed_hosts:
        Host names (without a port) this app answers to. Requests for any other
        host, and writes sent by a page on another site, get 403. ``None``
        checks nothing. ``arango-er ui`` sets it whenever there is no token on a
        loopback bind; set it yourself if you serve the app without a token.
    llm_base_urls, llm_api_key_envs:
        LLM endpoints, and environment variables holding LLM keys, that a
        pipeline run started over HTTP may name besides its provider's own.
    """
    app = FastAPI(
        title="Entity Resolution UI",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    app.state.db = db
    app.state.readonly = readonly
    app.state.connection_params = connection_params or {}
    app.state.collection_aliases = collection_aliases or {}
    app.state.auth_token = auth_token or None
    app.state.reviewers = reviewers or {}
    app.state.rate_limit = rate_limit if (rate_limit and rate_limit > 0) else None
    app.state.llm_base_urls = list(llm_base_urls or [])
    app.state.llm_api_key_envs = list(llm_api_key_envs or [])
    app.state.pipeline_runs: dict[str, dict[str, Any]] = {}

    origins = allowed_origins or []
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def check_db_connection(request: Request, call_next):
        """Return 503 for API calls when no database is connected."""
        path = _routed_path(request)
        if path.startswith("/api/") and path != "/api/health" and app.state.db is None:
            return JSONResponse(
                {"detail": "No database connection. Start ArangoDB and restart with connection options."},
                status_code=503,
            )
        return await call_next(request)

    # Registered last so it runs first (outermost): authentication must be
    # enforced before any other request handling.
    @app.middleware("http")
    async def require_auth(request: Request, call_next):
        """Require a valid token for API routes when auth is enabled.

        Health checks, CORS preflight, and non-API (SPA/static) routes are
        exempt so the app remains usable behind the SPA fallback.
        """
        token = app.state.auth_token
        if token and request.method != "OPTIONS":
            path = _routed_path(request)
            if path.startswith("/api/") and path != "/api/health":
                provided = extract_request_token(request.headers)
                if not token_is_accepted(provided, token, app.state.reviewers):
                    return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        # Resolve the acting reviewer for attribution (audit log / verdicts).
        request.state.reviewer = resolve_reviewer(request.headers, app.state.reviewers)
        return await call_next(request)

    # Registered last => outermost => runs first, so floods are rejected before
    # any auth/DB work. Simple in-memory fixed 60s window, keyed by client IP.
    _rl_hits: dict[str, list] = {}

    @app.middleware("http")
    async def rate_limiter(request: Request, call_next):
        limit = app.state.rate_limit
        path = _routed_path(request)
        if limit and request.method != "OPTIONS" and path.startswith("/api/") and path != "/api/health":
            import time

            now = time.time()
            cutoff = now - 60.0
            ip = request.client.host if request.client else "?"
            bucket = _rl_hits.setdefault(ip, [])
            while bucket and bucket[0] < cutoff:
                bucket.pop(0)
            if len(bucket) >= limit:
                retry = max(1, int(bucket[0] + 60.0 - now))
                return JSONResponse(
                    {"detail": "Rate limit exceeded"},
                    status_code=429,
                    headers={"Retry-After": str(retry)},
                )
            bucket.append(now)
        return await call_next(request)

    # Added after the rest, so it runs before them, and covers WebSockets too.
    if allowed_hosts is not None:
        app.add_middleware(
            RequestSourceMiddleware, allowed_hosts=allowed_hosts, allowed_origins=origins
        )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        connected = app.state.db is not None
        return {
            "status": "ok" if connected else "no_database",
            "version": __version__,
            "database_connected": connected,
            # Safe capability flag: lets the SPA present a token input without
            # exposing the configured secret or probing protected endpoints.
            "auth_required": bool(app.state.auth_token),
            # The collection a first visit opens on; the SPA otherwise starts
            # with none selected and every page empty.
            "default_collection": default_collection,
        }

    app.include_router(collections.router)
    app.include_router(clusters.router)
    app.include_router(review.router)
    app.include_router(pipeline.router)
    app.include_router(golden.router)
    app.include_router(config.router)
    app.include_router(resolve.router)
    app.include_router(export.router)
    app.include_router(metrics.router)
    app.include_router(curation.router)
    app.include_router(profile.router)
    app.include_router(ws.router)

    if _STATIC_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=_STATIC_DIR / "assets"), name="assets")
        static_root = _STATIC_DIR.resolve()

        # Not part of the API, and registered only when the frontend has been
        # built locally. In the schema it made ui/openapi.json depend on whether
        # the machine that generated it had run `npm run build`, so CI's
        # contract check could never pass against a file generated by a
        # developer who had.
        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(request: Request, full_path: str) -> FileResponse:
            """Serve the SPA index for any non-API path."""
            if full_path == "api" or full_path.startswith("api/"):
                # An unknown API path is a 404, not the SPA's HTML with a 200.
                return JSONResponse({"detail": "Not found"}, status_code=404)
            file_path = (_STATIC_DIR / full_path).resolve()
            try:
                file_path.relative_to(static_root)
            except ValueError:
                # Reject ``..`` and symlink escapes instead of serving arbitrary
                # files outside the packaged SPA directory.
                return JSONResponse({"detail": "Not found"}, status_code=404)
            if file_path.is_file():
                return FileResponse(file_path)
            index = _STATIC_DIR / "index.html"
            if index.is_file():
                return FileResponse(index)
            return JSONResponse({"detail": "Not found"}, status_code=404)
    else:
        # No wheel through 3.15.1 shipped the frontend, and a visitor got a bare
        # {"detail": "Not found"} at the address the CLI printed.
        @app.get("/", include_in_schema=False)
        async def frontend_missing() -> JSONResponse:
            return JSONResponse({"detail": FRONTEND_MISSING}, status_code=404)

    return app
