"""`arango-er demo` resolves its data, and the Workbench can show every page of it.

Runs the demo's own loader and resolver against a real server, in a database of
its own, then reads the result through the Workbench's routes. Several routes
read a field the pipeline never writes, and their tests passed because a mocked
database returned whatever the test supplied:

- the cluster graph read `e.confidence`; pipeline edges store `similarity`, so
  every edge came back null and the cluster page crashed;
- golden-record provenance read `_merged_keys`; pipeline golden records store
  `memberKeys`, so no source records were listed;
- the dashboard read a `pending` count the review stats route never returned.

These run the real writer and the real reader together.
"""

from __future__ import annotations

import pytest

from entity_resolution.core.run_log import RUNS_COLLECTION
from entity_resolution.demo import load_demo, resolve_demo
from entity_resolution.services.golden_record_persistence_service import GOLDEN_METADATA_FIELDS

pytestmark = pytest.mark.integration

DEMO_TEST_DATABASE = "aer_demo_test"


@pytest.fixture(scope="module")
def demo_db(db_connection):
    from arango import ArangoClient

    # The demo refuses a database holding anything else, so it gets its own,
    # on the same disposable server as the rest of the integration tests.
    conn = db_connection.conn
    client = ArangoClient(hosts=conn._hosts[0])
    sys_db = client.db("_system", username=conn.username, password=conn._auth[1])
    if sys_db.has_database(DEMO_TEST_DATABASE):
        sys_db.delete_database(DEMO_TEST_DATABASE)
    sys_db.create_database(DEMO_TEST_DATABASE)
    db = client.db(DEMO_TEST_DATABASE, username=conn.username, password=conn._auth[1])
    load_demo(db)
    summary = resolve_demo(db, llm_model=None)
    yield db, summary
    sys_db.delete_database(DEMO_TEST_DATABASE)


@pytest.fixture(scope="module")
def client(demo_db):
    from fastapi.testclient import TestClient

    from entity_resolution.ui.app import create_app

    db, _ = demo_db
    return TestClient(create_app(db))


def test_the_demo_finds_the_duplicated_companies(demo_db) -> None:
    db, summary = demo_db
    assert summary["records"] == 44
    assert summary["candidate_pairs"] > 0 and summary["matches"] > 0
    # 14 companies appear in more than one system; look-alikes may merge.
    assert 10 <= summary["clusters"] <= 14
    assert summary["golden_records"] == summary["clusters"]
    run = db.collection(RUNS_COLLECTION).get(summary["run_id"])
    assert run["status"] == "completed"


def test_the_run_appears_in_the_workbench_history_with_its_cluster_count(client, demo_db) -> None:
    _, summary = demo_db
    runs = client.get("/api/pipeline/history").json()["runs"]
    (run,) = [r for r in runs if r["_key"] == summary["run_id"]]
    assert run["result"]["clustering"]["clusters_found"] == summary["clusters"]


def test_every_cluster_graph_edge_carries_its_score(client, demo_db) -> None:
    db, _ = demo_db
    keys = [c["_key"] for c in db.collection("companies_clusters").all()]
    assert keys
    for key in keys:
        graph = client.get(f"/api/clusters/companies/{key}/graph").json()
        assert graph["edges"], key
        for edge in graph["edges"]:
            assert isinstance(edge["similarity"], float), edge


def test_golden_provenance_lists_sources_and_separates_values_from_metadata(client, demo_db) -> None:
    db, _ = demo_db
    golden = list(db.collection("companies_golden_records").all())
    assert golden
    for doc in golden:
        body = client.get(f"/api/golden/companies/{doc['_key']}/provenance").json()
        assert len(body["source_records"]) == doc["clusterSize"]
        assert body["fields"]["name"] == doc["name"]
        assert not set(body["fields"]) & GOLDEN_METADATA_FIELDS
        assert set(body["field_provenance"]) <= set(body["fields"])
        for field in body["conflicts"]:
            assert body["field_provenance"][field]["distinctValues"] > 1


def test_the_crm_spelling_wins_the_golden_name(demo_db) -> None:
    db, _ = demo_db
    names = {d["name"] for d in db.collection("companies_golden_records").all()}
    assert "Granite Peak Insurance" in names
    assert not any(n.isupper() for n in names)


def test_review_stats_say_how_many_verdicts_are_pending(client, demo_db) -> None:
    db, _ = demo_db
    from entity_resolution.reasoning.feedback import FeedbackStore

    store = FeedbackStore(db, collection="companies_llm_feedback")
    store.save({"_key": "1"}, {"_key": "2"}, score=0.7, decision="match", confidence=0.9)
    store.save({"_key": "3"}, {"_key": "4"}, score=0.6, decision="uncertain", confidence=0.5)
    try:
        stats = client.get("/api/review/companies/stats").json()
        assert stats["total"] == 2
        assert stats["resolved"] == 1
        assert stats["pending"] == 1
    finally:
        db.collection("companies_llm_feedback").truncate()


def test_a_failed_run_stops_the_demo_instead_of_reporting_nothing(db_connection) -> None:
    from arango import ArangoClient

    conn = db_connection.conn
    client = ArangoClient(hosts=conn._hosts[0])
    sys_db = client.db("_system", username=conn.username, password=conn._auth[1])
    name = f"{DEMO_TEST_DATABASE}_empty"
    if sys_db.has_database(name):
        sys_db.delete_database(name)
    sys_db.create_database(name)
    try:
        db = client.db(name, username=conn.username, password=conn._auth[1])
        # No records loaded: the pipeline run fails, and is recorded as failed.
        with pytest.raises(RuntimeError, match="demo pipeline run failed"):
            resolve_demo(db, llm_model=None)
        (run,) = list(db.collection(RUNS_COLLECTION).all())
        assert run["status"] == "failed"
    finally:
        sys_db.delete_database(name)
