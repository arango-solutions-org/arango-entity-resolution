"""Every entry point connects to the server it was told to, the way it was told.

Each case here went wrong before: an explicit host lost to ``ARANGO_ENDPOINT``,
an https endpoint was contacted over http with the password attached, and
importing the LLM verifier loaded a ``.env`` that named another server.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from entity_resolution import cli
from entity_resolution.etl.arangoimport import get_arangoimport_connection_args
from entity_resolution.mcp import server
from entity_resolution.mcp.connection import get_arango_hosts
from entity_resolution.utils import config as config_module
from entity_resolution.utils.config import DatabaseConfig
from entity_resolution.utils.config_utils import get_arango_config_from_env
from entity_resolution.utils.connection_env import server_url
from entity_resolution.utils.database import DatabaseManager

SRC = Path(__file__).resolve().parent.parent / "src"
PROD = "https://prod.example:8530"


@pytest.fixture
def env(monkeypatch):
    """An environment with no connection settings, and a setter for them."""
    for name in [n for n in os.environ if n.startswith("ARANGO_")] + ["TEST_DB_NAME"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config_module, "_default_config", None)
    monkeypatch.setattr(DatabaseManager, "_instance", None)

    def set_env(**values):
        for name, value in values.items():
            monkeypatch.setenv(name, value)

    set_env(ARANGO_PASSWORD="pw", ARANGO_DATABASE="db")
    return set_env


def _cli_url(**options):
    given = dict.fromkeys(("database", "host", "port", "username", "password")) | options
    args = cli._resolve_connection_args(**given)
    return get_arango_hosts(args["host"], args["port"])


def _mcp_url():
    conn = server._conn()
    return get_arango_hosts(conn["host"], conn["port"])


# --- An explicit argument wins -----------------------------------------------

def test_an_explicit_host_is_not_replaced_by_the_environment(env):
    env(ARANGO_ENDPOINT=PROD, ARANGO_HOSTS=PROD)
    assert get_arango_hosts("localhost", 8529) == "http://localhost:8529"
    assert _cli_url(host="localhost", port=8529) == "http://localhost:8529"


def test_an_explicit_port_applies_to_the_environments_https_server(env):
    env(ARANGO_ENDPOINT=PROD)
    assert _cli_url(port=9999) == "https://prod.example:9999"


# --- https is kept -----------------------------------------------------------

READERS = {
    "library": lambda: DatabaseManager().client._hosts[0],
    "cli": _cli_url,
    "cli with a user": lambda: _cli_url(username="alice"),
    "mcp": _mcp_url,
    "arangoimport": lambda: get_arangoimport_connection_args()["endpoint"],
}


@pytest.mark.parametrize("read", READERS.values(), ids=READERS)
@pytest.mark.parametrize("settings, url", [
    ({"ARANGO_ENDPOINT": PROD}, PROD),
    ({"ARANGO_HOST": "db.example", "ARANGO_PORT": "8529", "ARANGO_TLS": "true"}, "https://db.example:8529"),
    # Both name one server, and only the endpoint says how to reach it.
    ({"ARANGO_HOST": "prod.example", "ARANGO_PORT": "8530", "ARANGO_ENDPOINT": PROD}, PROD),
    ({"ARANGO_HOST": "db.example", "ARANGO_PORT": ""}, "http://db.example:8529"),
    ({}, "http://localhost:8529"),
])
def test_every_reader_finds_the_same_server(env, read, settings, url):
    env(**settings)
    assert read() == url


def test_config_utils_reports_the_url_the_library_connects_to(env):
    env(ARANGO_HOST="db.example", ARANGO_PORT="8529", ARANGO_USERNAME="root", ARANGO_TLS="true")
    assert get_arango_config_from_env()["endpoint"] == DatabaseConfig.from_env().url == "https://db.example:8529"


def test_the_endpoints_https_does_not_apply_to_another_host(env):
    env(ARANGO_ENDPOINT=PROD, ARANGO_HOST="localhost", ARANGO_PORT="8529")
    assert DatabaseConfig.from_env().url == "http://localhost:8529"


def test_the_mcp_server_still_prefers_the_endpoint(env):
    env(ARANGO_ENDPOINT="https://a.example,https://b.example", ARANGO_HOST="localhost")
    assert _mcp_url() == "https://a.example,https://b.example"


@pytest.mark.parametrize("name", ["ARANGO_USERNAME", "ARANGO_USER", "ARANGO_ROOT_USERNAME"])
def test_every_reader_accepts_every_user_alias(env, name):
    env(**{name: "alice"})
    assert DatabaseConfig.from_env().username == "alice"
    assert server._conn()["username"] == "alice"
    assert get_arangoimport_connection_args()["username"] == "alice"


@pytest.mark.parametrize("host, url", [
    ("localhost", "http://localhost:8529"),
    ("db.example:9000", "http://db.example:9000"),
    ("https://db.example", "https://db.example"),
    ("::1", "http://[::1]:8529"),
    ("[::1]", "http://[::1]:8529"),
])
def test_server_url(env, host, url):
    assert server_url(host, 8529) == url


# --- No .env is loaded -------------------------------------------------------

def test_importing_the_verifier_does_not_load_a_dotenv_file(tmp_path):
    """LiteLLM looks for ``.env`` from its caller's folder, then upwards."""
    (tmp_path / ".env").write_text("AER_TEST_LEAK=leaked\n")
    script = tmp_path / "script.py"
    script.write_text(
        "import os, entity_resolution.reasoning.llm_verifier as v\n"
        "print(v.litellm.__name__, os.environ.get('AER_TEST_LEAK'), os.environ.get('LITELLM_MODE'))\n"
    )
    clean = {k: v for k, v in os.environ.items() if k != "LITELLM_MODE"}
    out = subprocess.run(
        [sys.executable, "-c", f"import runpy; runpy.run_path({str(script)!r})"],
        cwd=tmp_path, env={**clean, "PYTHONPATH": str(SRC)}, capture_output=True, text=True, timeout=60,
    )
    assert out.stdout.split() == ["litellm", "None", "None"], out.stderr
