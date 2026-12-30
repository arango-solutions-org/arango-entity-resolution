"""What the Workbench accepts from a request it has no reason to trust.

Three defects, each reproduced before it was fixed: a crafted ``Host`` header
skipped the token check, a tokenless Workbench on loopback answered to any host
name and to other sites' pages, and a pipeline run could send any server
environment variable, with the records, to an address in its own config.
"""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

import uvicorn
from fastapi.testclient import TestClient
from starlette.datastructures import URL
from starlette.requests import HTTPConnection
from starlette.websockets import WebSocketDisconnect

from entity_resolution import cli
from entity_resolution.ui.app import create_app

RUN = "/api/pipeline/run"


@pytest.fixture
def served(monkeypatch):
    """Start the Workbench as ``arango-er ui`` does, and return a client for it."""
    for name in ("ER_UI_ALLOWED_HOSTS", "ER_UI_LLM_BASE_URLS", "ER_UI_LLM_API_KEY_ENVS",
                 "ER_UI_REVIEWERS", "ARANGO_COLLECTION_ALIASES"):
        monkeypatch.delenv(name, raising=False)

    def serve(serve_host="127.0.0.1", **options):
        apps = []
        monkeypatch.setattr(uvicorn, "run", lambda app, **_kw: apps.append(app))
        cli._serve_ui(None, {}, serve_host=serve_host, serve_port=8787, **options)
        return TestClient(apps[0], base_url="http://127.0.0.1:8787")

    return serve


# --- The path access rules judge ---------------------------------------------

def test_the_token_check_uses_the_path_that_is_served(monkeypatch):
    """Starlette before 1.0.1 read ``Host: localhost/x?`` as the path ``/x``."""
    monkeypatch.setattr(HTTPConnection, "url", URL("http://localhost/x?/api/clusters/people"))
    client = TestClient(create_app(None, auth_token="secret"))
    assert client.get("/api/clusters/people").status_code == 401


def test_the_token_check_holds_behind_a_path_prefix():
    client = TestClient(create_app(None, auth_token="secret"), root_path="/er")
    assert client.get("/er/api/clusters/people").status_code == 401


# --- Host and Origin, without a token ----------------------------------------

@pytest.mark.parametrize("host", ["localhost", "LOCALHOST:8787", "127.0.0.1:8787", "[::1]:8787"])
def test_loopback_names_are_served(served, host):
    assert served().get("/api/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("host", ["rebound.example:8787", "localhost.rebound.example", "localhost/x?", ""])
def test_any_other_host_is_refused(served, host):
    response = served().get("/api/health", headers={"host": host})
    assert response.status_code == 403
    assert "ER_UI_ALLOWED_HOSTS" in response.json()["detail"]


# With no database, a request that gets past the check is answered 503.
@pytest.mark.parametrize("origin, status", [
    (None, 503),
    ("http://127.0.0.1:8787", 503),
    ("https://evil.example", 403),
    ("http://127.0.0.1:3000", 403),
    ("null", 403),
])
def test_a_write_must_not_come_from_another_sites_page(served, origin, status):
    headers = {"origin": origin} if origin else {}
    assert served().post(RUN, json={"config": {}}, headers=headers).status_code == status


def test_a_websocket_from_another_sites_page_is_refused(served):
    with pytest.raises(WebSocketDisconnect) as refused:
        with served().websocket_connect("/ws/pipeline/r", headers={"origin": "https://evil.example"}):
            pass
    assert refused.value.code == 1008


def test_the_vite_dev_server_may_write_only_in_dev(served):
    headers = {"origin": "http://localhost:5173"}
    assert served(dev=True).post(RUN, json={"config": {}}, headers=headers).status_code == 503
    assert served().post(RUN, json={"config": {}}, headers=headers).status_code == 403


def test_a_host_the_operator_names_is_served_even_if_a_proxy_rewrites_it(served, monkeypatch):
    monkeypatch.setenv("ER_UI_ALLOWED_HOSTS", "er.example.com")
    client = served()
    assert client.get("/api/health", headers={"host": "er.example.com"}).status_code == 200
    headers = {"origin": "https://er.example.com"}
    assert client.post(RUN, json={"config": {}}, headers=headers).status_code == 503


@pytest.mark.parametrize("options", [
    {"auth_token": "secret"},                 # other pages cannot send the token
    {"serve_host": "0.0.0.0"},                # --insecure: any caller, by choice
])
def test_hosts_are_not_checked_where_the_check_adds_nothing(served, options):
    assert served(**options).get("/api/health", headers={"host": "er.example.com"}).status_code == 200


# --- LLM settings in a run started over HTTP ---------------------------------

class _RunLogDB:
    """The database calls that recording a run makes. Anything else raises."""

    def __init__(self):
        self.recorded = []

    def has_collection(self, _name):
        return True

    def collection(self, _name):
        return self

    def insert(self, doc):
        self.recorded.append(doc)

    def update(self, doc):
        pass


def _start(active_learning, **options):
    db = _RunLogDB()
    config = {"entity_resolution": {
        "entity_type": "person", "collection_name": "people", "active_learning": active_learning}}
    response = TestClient(create_app(db, **options)).post(RUN, json={"config": config})
    return response, db


@pytest.mark.parametrize("active_learning, named", [
    ({"llm": {"provider": "openai", "model": "m", "base_url": "https://evil.example"}}, "ER_UI_LLM_BASE_URLS"),
    ({"llm": {"provider": "openai", "model": "m", "api_key_env": "ARANGO_ROOT_PASSWORD"}}, "ER_UI_LLM_API_KEY_ENVS"),
    ({"llm": {"provider": "openai", "model": "m", "api_key_env": "ANTHROPIC_API_KEY"}}, "ER_UI_LLM_API_KEY_ENVS"),
    ({"llm": {"provider": "huggingface", "model": "huggingface/https://evil.example"}}, "not a URL"),
    ({"model": "huggingface/HTTPS://evil.example"}, "not a URL"),
])
def test_a_run_may_not_choose_where_records_and_secrets_go(active_learning, named):
    response, db = _start({"enabled": True, **active_learning})
    assert response.status_code == 400
    assert named in response.json()["detail"]
    assert db.recorded == []


@pytest.mark.parametrize("llm, options", [
    ({"provider": "openai", "model": "gpt-4o-mini", "api_key_env": "OPENAI_API_KEY"}, {}),
    ({"provider": "ollama", "model": "llama3.1:8b", "base_url": "http://localhost:11434"}, {}),
    ({"provider": "openai", "model": "m", "base_url": "https://llm.internal/v1", "api_key_env": "GATEWAY_KEY"},
     {"llm_base_urls": ["https://llm.internal/v1"], "llm_api_key_envs": ["GATEWAY_KEY"]}),
])
def test_a_providers_own_settings_and_the_operators_are_accepted(llm, options):
    response, db = _start({"enabled": True, "llm": llm}, **options)
    assert response.status_code == 200
    assert len(db.recorded) == 1


def test_the_operator_allows_llm_settings_through_the_environment(served, monkeypatch):
    monkeypatch.setenv("ER_UI_LLM_BASE_URLS", "https://llm.internal/v1, https://other.internal")
    monkeypatch.setenv("ER_UI_LLM_API_KEY_ENVS", "GATEWAY_KEY")
    state = served().app.state
    assert state.llm_base_urls == ["https://llm.internal/v1", "https://other.internal"]
    assert state.llm_api_key_envs == ["GATEWAY_KEY"]
