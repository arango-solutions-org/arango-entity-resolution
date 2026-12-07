"""``arango-er demo``: resolve fictional multi-source data and open the Workbench.

Registered on ``main`` by the import at the end of :mod:`entity_resolution.cli`.
``arango-er-demo`` runs the same command.
"""

from __future__ import annotations

import os
import sys

import click

from .cli import _serve_ui, connection_options, main
from .demo.runner import (
    COLLECTION,
    DEMO_CONTAINER,
    DEMO_DATABASE,
    detect_ollama_model,
    load_demo,
    pin_connection_env,
    resolve_demo,
    start_demo_container,
)


def _choose_llm(llm: str) -> str | None:
    if llm == "none":
        return None
    if llm == "auto":
        return detect_ollama_model()
    return llm


@main.command()
@connection_options
@click.option(
    "--llm", default="auto", show_default=True,
    help="Model for the uncertain pairs: 'auto' uses a local Ollama model if one is "
    "running, 'none' skips verification, or give a model such as ollama/llama3.1:8b. "
    "A hosted model receives the demo's records.",
)
@click.option("--serve-port", type=int, default=8787, show_default=True, help="Port for the Workbench.")
@click.option("--open", "auto_open", is_flag=True, help="Open the Workbench in a browser.")
@click.option("--no-ui", is_flag=True, help="Load and resolve the data, then exit.")
def demo(database, host, port, username, password, llm, serve_port, auto_open, no_ui):
    """Resolve fictional company records from three systems and open the Workbench.

    With no --host or --port, the demo starts its own ArangoDB in Docker
    (container arango-er-demo, reachable only from this machine). Given a
    server, it uses a database of its own there (aer_demo by default) and
    refuses one that holds anything else.
    """
    database = database or DEMO_DATABASE
    container = None
    if host is None and port is None:
        click.echo(f"Starting ArangoDB in Docker (container {DEMO_CONTAINER})...")
        try:
            conn = start_demo_container()
        except Exception as exc:  # Docker missing, not running, or image pull failed
            click.echo(click.style(
                f"Could not start ArangoDB in Docker: {exc}\n"
                "Start Docker, or point the demo at a server with --host and --port.",
                fg="red"), err=True)
            sys.exit(1)
        container = conn["container"]
    else:
        conn = {"host": host or "localhost", "port": port or 8529,
                "username": username or "root", "password": password or ""}

    url = pin_connection_env(
        os.environ, host=conn["host"], port=conn["port"], username=conn["username"],
        password=conn["password"], database=database,
    )

    from arango import ArangoClient

    client = ArangoClient(hosts=url)
    sys_db = client.db("_system", username=conn["username"], password=conn["password"])
    if not sys_db.has_database(database):
        sys_db.create_database(database)
    db = client.db(database, username=conn["username"], password=conn["password"])

    try:
        count = load_demo(db)
    except RuntimeError as exc:
        click.echo(click.style(str(exc), fg="red"), err=True)
        sys.exit(1)
    click.echo(f"Loaded {count} company records from crm, billing and web into {database}.")

    model = _choose_llm(llm)
    click.echo(
        f"Resolving, with {model} checking the uncertain pairs..." if model
        else "Resolving (no LLM; uncertain pairs are decided by score)..."
    )
    summary = resolve_demo(db, llm_model=model)
    click.echo(
        f"  {summary['candidate_pairs']} candidate pairs, {summary['matches']} matches, "
        f"{summary['llm_calls']} checked by the LLM\n"
        f"  {summary['clusters']} entities, {summary['golden_records']} golden records"
    )
    if container:
        click.echo(f"The database stays up after you stop. Remove it with: docker rm -f {container}")
    if no_ui:
        return

    _serve_ui(
        db,
        {"host": conn["host"], "port": conn["port"], "username": conn["username"],
         "password": conn["password"], "database": database},
        serve_host="127.0.0.1", serve_port=serve_port, auto_open=auto_open,
        default_collection=COLLECTION,
    )
