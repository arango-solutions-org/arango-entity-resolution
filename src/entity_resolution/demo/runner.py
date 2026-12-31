"""Load the demo data and resolve it, so the Workbench has something to show.

``arango-er demo`` and ``arango-er-mcp --demo`` both use this. The demo owns one
database (:data:`DEMO_DATABASE` by default) and refuses to write into a database
that holds anything else, so pointing it at a real server cannot touch real data.
"""

from __future__ import annotations

import json
import logging
import secrets
import subprocess
import time
import urllib.request
from typing import Any, Dict, Optional

from .dataset import demo_records
from entity_resolution.utils.result_collections import cluster_collection_for, edge_collection_for

logger = logging.getLogger(__name__)

DEMO_DATABASE = "aer_demo"
DEMO_CONTAINER = "arango-er-demo"
DEMO_IMAGE = "arangodb:3.12"
COLLECTION = "companies"
OLLAMA_URL = "http://localhost:11434"
PREFERRED_OLLAMA_MODEL = "llama3.1:8b"

#: Marks a database as the demo's own. The demo replaces every collection in a
#: database it owns on each run, and refuses any other database that is not
#: empty. Recognising its collections by name would not do: the pipeline adds
#: its own bookkeeping collections, and a real deployment can have a
#: ``companies`` collection beside the same ones.
DEMO_MARKER = "er_demo_marker"


#: Every variable this library reads a connection from. The MCP server prefers
#: ``ARANGO_ENDPOINT`` to ``ARANGO_HOST``, so a demo that left an inherited
#: endpoint in place would show, and edit, another server.
_CONNECTION_ENV = {
    "url": ("ARANGO_ENDPOINT",),
    "host": ("ARANGO_HOST", "ARANGO_DB_HOST"),
    "port": ("ARANGO_PORT", "ARANGO_DB_PORT"),
    "username": ("ARANGO_USER", "ARANGO_USERNAME", "ARANGO_ROOT_USERNAME"),
    "password": ("ARANGO_PASSWORD", "ARANGO_ROOT_PASSWORD"),
    "database": ("ARANGO_DATABASE", "ARANGO_DB_NAME"),
}


def pin_connection_env(
    environ: Dict[str, str], *, host: str, port: int, username: str, password: str, database: str
) -> str:
    """Point every connection variable in ``environ`` at the demo server.

    Returns the server URL. ``ARANGO_HOSTS`` and ``ARANGO_TLS`` are removed,
    since either would redirect or re-scheme the connection.
    """
    url = host if host.startswith(("http://", "https://")) else f"http://{host}:{port}"
    values = {"url": url, "host": host, "port": str(port), "username": username,
              "password": password, "database": database}
    for key, names in _CONNECTION_ENV.items():
        for name in names:
            environ[name] = values[key]
    for name in ("ARANGO_HOSTS", "ARANGO_TLS"):
        environ.pop(name, None)
    return url


def demo_pipeline_config(llm_model: Optional[str] = None) -> Dict[str, Any]:
    """The pipeline the demo runs. With ``llm_model``, uncertain pairs go to it."""
    config: Dict[str, Any] = {
        "entity_type": "company",
        "collection_name": COLLECTION,
        "edge_collection": edge_collection_for(COLLECTION),
        "cluster_collection": cluster_collection_for(COLLECTION),
        "blocking": {"strategy": "exact", "fields": [{"field": "state"}, {"field": "city"}]},
        "similarity": {
            "algorithm": "jaro_winkler",
            "threshold": 0.8,
            "field_weights": {"name": 0.4, "address": 0.2, "phone": 0.25, "email": 0.15},
        },
        "edges": {"include_field_scores": True, "metadata": {"run_id": "demo"}},
        "clustering": {"backend": "auto", "min_cluster_size": 2, "store_results": True},
    }
    if llm_model:
        provider, _, model = llm_model.partition("/")
        llm: Dict[str, Any] = {"provider": provider, "model": model}
        if provider == "ollama":
            llm["base_url"] = OLLAMA_URL
            llm["timeout_seconds"] = 120
        config["active_learning"] = {"enabled": True, "llm": llm}
    return config


def detect_ollama_model(base_url: str = OLLAMA_URL) -> Optional[str]:
    """A local Ollama model to verify pairs with, or None if none is running."""
    try:
        with urllib.request.urlopen(f"{base_url}/api/tags", timeout=1) as response:
            names = [m["name"] for m in json.load(response).get("models", [])]
    except Exception:
        return None
    if not names:
        return None
    name = PREFERRED_OLLAMA_MODEL if PREFERRED_OLLAMA_MODEL in names else names[0]
    return f"ollama/{name}"


def check_demo_database(db: Any) -> None:
    """Refuse a database that is neither empty nor the demo's own.

    Loading replaces every collection in the database, and that must never
    happen to someone's data.
    """
    names = sorted(c["name"] for c in db.collections() if not c["name"].startswith("_"))
    if names and DEMO_MARKER not in names:
        raise RuntimeError(
            f"Database {db.name!r} is not empty and the demo did not create it "
            f"(it holds {', '.join(names[:5])}{'...' if len(names) > 5 else ''}). "
            "The demo replaces everything in its database on every run, so it "
            "only uses an empty one or its own. Choose another with --database."
        )


def load_demo(db: Any, seed: int = 7) -> int:
    """Replace everything in the demo's database with fresh demo records.

    Returns the number of records loaded.
    """
    check_demo_database(db)
    for c in db.collections():
        if not c["name"].startswith("_"):
            db.delete_collection(c["name"])
    db.create_collection(DEMO_MARKER)
    records = demo_records(seed)
    db.create_collection(COLLECTION).insert_many(records)
    return len(records)


def resolve_demo(db: Any, llm_model: Optional[str] = None) -> Dict[str, Any]:
    """Run the pipeline and build golden records. Returns a summary.

    The run is recorded in the Workbench's run log, so it appears in the
    Pipeline page's history like a run started there.
    """
    from entity_resolution.services.golden_record_persistence_service import (
        GoldenRecordPersistenceService,
    )
    from entity_resolution.core.run_log import (
        RUNS_COLLECTION,
        execute_recorded_run,
        start_run_record,
    )

    config = demo_pipeline_config(llm_model)
    run_id = start_run_record(db, config)["_key"]
    execute_recorded_run(db, run_id, config)
    run = db.collection(RUNS_COLLECTION).get(run_id)
    if run.get("status") != "completed":
        raise RuntimeError(f"The demo pipeline run failed: {run.get('error')}")
    result = run.get("result") or {}

    # Survivorship: the CRM's spelling first, then billing's, then the web
    # form's; the phone number from whichever record was updated last.
    golden = GoldenRecordPersistenceService(
        db,
        source_collection=COLLECTION,
        cluster_collection=cluster_collection_for(COLLECTION),
        golden_collection=f"{COLLECTION}_golden_records",
        resolved_edge_collection=f"{COLLECTION}_resolvedTo",
        include_provenance=True,
        merge_strategy="source_priority",
        source_field="source",
        source_priority=["crm", "billing", "web"],
        recency_field="updated_at",
        field_strategies={"phone": "most_recent", "website": "most_complete"},
    ).run(run_id=run_id)

    similarity = result.get("similarity") or {}
    active = similarity.get("active_learning") or {}
    return {
        "run_id": run_id,
        "records": db.collection(COLLECTION).count(),
        "candidate_pairs": (result.get("blocking") or {}).get("candidate_pairs"),
        "matches": similarity.get("matches_found"),
        "llm_model": llm_model,
        "llm_calls": active.get("llm_calls", 0),
        "clusters": (result.get("clustering") or {}).get("clusters_found"),
        "golden_records": golden.get("golden_records_upserted"),
    }


def start_demo_container(
    name: str = DEMO_CONTAINER, image: str = DEMO_IMAGE, timeout_seconds: int = 90
) -> Dict[str, Any]:
    """Start a disposable ArangoDB in Docker, reachable only from this machine.

    Replaces any earlier demo container. The port is chosen by Docker, bound to
    127.0.0.1, and the root password is random.
    """
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    password = secrets.token_urlsafe(16)
    started = subprocess.run(
        ["docker", "run", "-d", "--name", name, "--label", "arango-er-demo=true",
         "-p", "127.0.0.1::8529", "-e", f"ARANGO_ROOT_PASSWORD={password}", image],
        capture_output=True, text=True,
    )
    if started.returncode != 0:
        raise RuntimeError(f"docker run failed: {started.stderr.strip()}")
    mapped = subprocess.run(["docker", "port", name, "8529"], capture_output=True, text=True)
    port = int(mapped.stdout.strip().splitlines()[0].rsplit(":", 1)[1])

    from arango import ArangoClient

    client = ArangoClient(hosts=f"http://127.0.0.1:{port}")
    deadline = time.monotonic() + timeout_seconds
    # The server drops connections while it starts; urllib3 logs each retry.
    retries = logging.getLogger("urllib3.connectionpool")
    level = retries.level
    retries.setLevel(logging.ERROR)
    try:
        while True:
            try:
                client.db("_system", username="root", password=password).version()
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise RuntimeError(
                        f"ArangoDB in container {name!r} was not ready after {timeout_seconds}s"
                    )
                time.sleep(1)
    finally:
        retries.setLevel(level)
    return {"host": "127.0.0.1", "port": port, "username": "root", "password": password, "container": name}
