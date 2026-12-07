"""
arango-er-mcp --demo quickstart mode.

Starts a disposable ArangoDB in Docker, loads and resolves the demo's fictional
multi-source company data (the same data as ``arango-er demo``), prints a
Claude Desktop config, and serves the MCP tools over SSE.

Run::

    arango-er-mcp --demo
"""
from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any, Dict

from ..demo import DEMO_DATABASE, demo_records, load_demo, pin_connection_env, resolve_demo
from ..demo.runner import start_demo_container

logger = logging.getLogger(__name__)

#: The demo's records, for callers that want to inspect them without a database.
SAMPLE_COMPANIES = demo_records()


def run_demo() -> None:
    """Start ArangoDB, load and resolve the demo data, then serve the MCP tools."""
    _banner()

    print("\n[1/4] Starting ArangoDB in Docker...")
    try:
        conn = start_demo_container()
    except Exception as exc:
        print(f"\n  ERROR: Could not start ArangoDB in Docker: {exc}")
        print("  Start Docker and try again.")
        sys.exit(1)
    url = pin_connection_env(
        os.environ, host=conn["host"], port=conn["port"], username=conn["username"],
        password=conn["password"], database=DEMO_DATABASE,
    )

    from arango import ArangoClient
    client = ArangoClient(hosts=url)
    sys_db = client.db("_system", username=conn["username"], password=conn["password"])
    sys_db.create_database(DEMO_DATABASE)
    db = client.db(DEMO_DATABASE, username=conn["username"], password=conn["password"])

    print("\n[2/4] Loading the demo's company records...")
    print(f"  Loaded {load_demo(db)} records from three systems: crm, billing and web")

    print("\n[3/4] Resolving them...")
    summary = resolve_demo(db)
    print(f"  {summary['candidate_pairs']} candidate pairs, {summary['matches']} matches")
    print(f"  {summary['clusters']} entities, {summary['golden_records']} golden records")

    print("\n[4/4] Setup complete!")
    _print_claude_config(conn)
    print(f"\n  The ArangoDB container keeps running. Remove it with:  docker rm -f {conn['container']}\n")

    DEMO_PORT = 8080
    DEMO_HOST = "127.0.0.1"

    print(f"\nStarting MCP server (SSE / HTTP) on http://{DEMO_HOST}:{DEMO_PORT}/sse")
    print("Use the SSE config above only with clients that support remote HTTP MCP connections.")
    print("For Claude Desktop production use, prefer the stdio config shown above.")
    print("Press Ctrl+C to stop.\n")

    from entity_resolution.mcp.server import run_sse_server

    run_sse_server(host=DEMO_HOST, port=DEMO_PORT)


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def _banner() -> None:
    print("""
╔══════════════════════════════════════════════════════════╗
║     ArangoDB Entity Resolution — MCP Demo Quickstart     ║
╚══════════════════════════════════════════════════════════╝

This demo will:
  • Start a disposable ArangoDB in Docker
  • Load fictional company records from three systems, with duplicates
  • Resolve them into entities and golden records
  • Start the MCP server so Claude/Cursor can explore the results
""")


def _print_claude_config(conn: Dict[str, Any]) -> None:
    # Demo uses SSE transport — Claude Desktop connects via HTTP URL,
    # no subprocess launch needed.
    sse_config = {
        "mcpServers": {
            "entity-resolution-demo": {
                "url": "http://localhost:8080/sse",
            }
        }
    }

    # Also show the stdio config for production use
    stdio_config = {
        "mcpServers": {
            "entity-resolution": {
                "command": "arango-er-mcp",
                "env": {
                    "ARANGO_HOST": conn["host"],
                    "ARANGO_PORT": str(conn["port"]),
                    "ARANGO_PASSWORD": conn["password"],
                    "ARANGO_DATABASE": DEMO_DATABASE,
                },
            }
        }
    }

    claude_config_path = os.path.expanduser(
        "~/Library/Application Support/Claude/claude_desktop_config.json"
    )

    print("  Demo server (SSE) — add to Claude Desktop config:")
    print(f"  ({claude_config_path})")
    print()
    print(json.dumps(sse_config, indent=2))
    print()
    print("  For production (stdio, Claude Desktop launches the process):")
    print(json.dumps(stdio_config, indent=2))
    print()
    print("  Then tell Claude:  'List the entity clusters in my companies collection'")
