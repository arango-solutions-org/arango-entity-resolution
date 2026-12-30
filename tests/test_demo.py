"""The demo's data, safety checks and wiring, without a database.

`tests/test_demo_integration.py` runs the demo against a real server.
"""

from __future__ import annotations

import inspect
import re
from importlib import import_module
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.demo import (
    DEMO_MARKER,
    LOOKALIKES,
    SINGLETONS,
    check_demo_database,
    demo_ground_truth,
    demo_pipeline_config,
    demo_records,
    detect_ollama_model,
    load_demo,
)
from entity_resolution.demo.dataset import COMPANIES, SOURCES
from entity_resolution.demo.runner import pin_connection_env
from entity_resolution.mcp.connection import get_arango_hosts

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent


# --- the data ---------------------------------------------------------------

def test_the_records_are_the_same_every_time_and_differ_by_seed() -> None:
    assert demo_records() == demo_records()
    assert demo_records(8) != demo_records()


def test_every_company_appears_once_per_source_that_holds_it() -> None:
    truth = demo_ground_truth()
    records = {r["_key"]: r for r in demo_records()}
    assert set(truth) == set(records)
    for company in COMPANIES:
        seen = sorted(records[k]["source"] for k, name in truth.items() if name == company.name)
        assert seen == sorted(company.sources), company.name
    assert sum(1 for name in truth.values() if name in {s[0] for s in SINGLETONS}) == len(SINGLETONS)
    assert {r["source"] for r in records.values()} == set(SOURCES)


def test_lookalikes_are_different_companies_in_the_same_city() -> None:
    by_name = {c.name: c for c in COMPANIES}
    for a, b in LOOKALIKES:
        assert a != b
        assert by_name[a].city == by_name[b].city


def test_sources_write_the_same_company_differently() -> None:
    truth = demo_ground_truth()
    names = {r["name"] for r in demo_records() if truth[r["_key"]] == "Northgate Supply Co"}
    assert len(names) == 3, names
    assert "Northgate Supply Co" in names and "NORTHGATE SUPPLY CO." in names


def test_the_records_carry_no_answer_and_no_real_contact_details() -> None:
    for record in demo_records():
        assert "company" not in record and "entity" not in record
        assert re.fullmatch(r".*555[- ]?01\d\d", record["phone"]), record["phone"]
        assert record["email"].endswith(".example")
        assert record.get("website", "https://x.example").endswith(".example")


# --- safety -----------------------------------------------------------------

class _Database:
    """A database holding the named collections; records what is dropped and made."""

    def __init__(self, names):
        self.name = "somebody_elses"
        self.names = set(names)
        self.dropped = []
        self.created = []

    def collections(self):
        return [{"name": n} for n in sorted(self.names)]

    def delete_collection(self, name):
        self.dropped.append(name)
        self.names.discard(name)

    def create_collection(self, name):
        self.created.append(name)
        self.names.add(name)
        return self

    def insert_many(self, docs):
        self.inserted = list(docs)


def test_a_database_with_data_is_refused_before_anything_is_dropped() -> None:
    # The names the demo itself uses do not make a database the demo's.
    db = _Database({"companies", "companies_clusters", "er_meta", "_graphs"})
    with pytest.raises(RuntimeError, match="not empty"):
        load_demo(db)
    assert db.dropped == [] and db.created == []


def test_an_empty_database_is_taken_and_marked_as_the_demos() -> None:
    db = _Database({"_graphs"})
    assert load_demo(db) == len(demo_records())
    assert db.created == [DEMO_MARKER, "companies"]
    assert db.dropped == []


def test_the_demos_own_database_is_replaced_whole() -> None:
    db = _Database({DEMO_MARKER, "companies", "companies_clusters", "er_meta", "er_audit_log", "_graphs"})
    load_demo(db)
    assert sorted(db.dropped) == sorted([DEMO_MARKER, "companies", "companies_clusters", "er_meta", "er_audit_log"])
    assert "_graphs" in db.names
    check_demo_database(db)


def test_the_demo_pins_every_connection_variable_so_an_inherited_endpoint_cannot_win() -> None:
    env = {"ARANGO_ENDPOINT": "https://prod.example:8529", "ARANGO_HOSTS": "https://prod.example",
           "ARANGO_TLS": "true", "ARANGO_PASSWORD": "real"}
    url = pin_connection_env(env, host="127.0.0.1", port=40123, username="root",
                             password="demo", database="aer_demo")
    assert url == "http://127.0.0.1:40123"
    assert "ARANGO_HOSTS" not in env and "ARANGO_TLS" not in env
    assert env["ARANGO_PASSWORD"] == env["ARANGO_ROOT_PASSWORD"] == "demo"
    assert env["ARANGO_DATABASE"] == env["ARANGO_DB_NAME"] == "aer_demo"
    # The seam where an inherited endpoint outranks an inherited host.
    import os
    saved = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(env)
        from entity_resolution.mcp.server import _conn
        conn = _conn()
        assert get_arango_hosts(conn["host"], conn["port"]) == "http://127.0.0.1:40123"
    finally:
        os.environ.clear()
        os.environ.update(saved)


# --- wiring -----------------------------------------------------------------

@pytest.mark.parametrize("model", [None, "ollama/llama3.1:8b", "openrouter/some/model"])
def test_the_demo_pipeline_config_loads_and_validates(model) -> None:
    config = ERPipelineConfig.from_dict(demo_pipeline_config(model))
    assert config.validate() == []
    assert config.collection_name == "companies"
    assert config.edges.include_field_scores is True
    if model:
        provider, _, name = model.partition("/")
        assert config.active_learning.enabled
        assert config.active_learning.llm.provider == provider
        assert config.active_learning.llm.model == name
    else:
        assert not config.active_learning.enabled


def test_no_ollama_means_no_model() -> None:
    assert detect_ollama_model("http://127.0.0.1:9") is None


def test_both_commands_reach_the_demo() -> None:
    from entity_resolution.cli import main
    from entity_resolution.cli_demo import demo

    assert main.get_command(None, "demo") is demo
    import tomllib

    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    module, _, attr = scripts["arango-er-demo"].partition(":")
    assert getattr(import_module(module), attr) is demo
    assert isinstance(demo, click.Command)
    result = CliRunner().invoke(main, ["demo", "--help"])
    assert result.exit_code == 0 and "--no-ui" in result.output


def test_the_demo_serves_the_workbench_through_the_ui_commands_helper() -> None:
    from entity_resolution import cli, cli_demo

    assert cli_demo._serve_ui is cli._serve_ui
    params = inspect.signature(cli._serve_ui).parameters
    assert {"serve_host", "serve_port", "auto_open"} <= set(params)
