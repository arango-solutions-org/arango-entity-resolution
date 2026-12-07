"""`arango-er demo` resolves its data, and the Workbench can show every page of it.

Runs the demo's own loader and resolver against a real server, in a database of
its own, then reads the result through the Workbench's routes. Several routes
read a field the pipeline never writes, and their tests passed because a mocked
database returned whatever the test supplied:

- the cluster graph read `e.confidence`; pipeline edges store `similarity`, so
  every edge came back null and the cluster page crashed;
- golden-record provenance read `_merged_keys`; pipeline golden records store
  `memberKeys`, so no source records were listed;
- the dashboard read a `pending` count the review stats route never returned;
- the review card read the model's verdict from a field nothing writes, and
  the Threshold Tuner looked for runs under a config key the loader ignores.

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


FEEDBACK = "companies_llm_feedback"


@pytest.fixture
def store(demo_db):
    from entity_resolution.reasoning.feedback import FeedbackStore

    db, _ = demo_db
    store = FeedbackStore(db, collection=FEEDBACK)
    db.collection(FEEDBACK).truncate()
    yield store
    db.collection(FEEDBACK).truncate()


def test_pending_means_model_verdicts_no_person_has_reviewed(client, store) -> None:
    # Through 3.15.0 "pending" meant "neither match nor no_match", and only
    # decisive verdicts are stored, so it was always 0.
    store.save({"_key": "1"}, {"_key": "2"}, score=0.7, decision="match", confidence=0.9, source="llm")
    store.save({"_key": "3"}, {"_key": "4"}, score=0.6, decision="no_match", confidence=0.8, source="llm")
    store.save({"_key": "5"}, {"_key": "6"}, score=0.65, decision="no_match", confidence=0.7, source="llm")
    store.record_human_correction("5", "6", "match")
    stats = client.get("/api/review/companies/stats").json()
    assert (stats["total"], stats["pending"], stats["resolved"]) == (3, 2, 1)


def test_a_model_verdict_keeps_its_reason_and_the_queue_returns_it(client, store, monkeypatch) -> None:
    import json

    import litellm

    from entity_resolution.reasoning import llm_verifier
    from entity_resolution.reasoning.feedback import AdaptiveLLMVerifier

    reply = {"decision": "no_match", "confidence": 0.9, "reasoning": "Different companies at different addresses."}
    response = litellm.ModelResponse(
        model="openrouter/example-vendor/test-model",
        choices=[{"index": 0, "finish_reason": "stop",
                  "message": {"role": "assistant", "content": json.dumps(reply)}}],
        usage={"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
    )
    # Only the network call is replaced.
    monkeypatch.setattr(llm_verifier.litellm, "completion", lambda **kwargs: response)
    adaptive = AdaptiveLLMVerifier(store, model="openrouter/example-vendor/test-model", api_key="k",
                                   low_threshold=0.55, high_threshold=0.8)
    adaptive.verify({"_key": "19", "name": "Northgate Supply Co"},
                    {"_key": "37", "name": "Oakmont Legal Services"}, score=0.6)
    (verdict,) = client.get("/api/review/companies?source=llm").json()["verdicts"]
    assert (verdict["source"], verdict["decision"]) == ("llm", "no_match")
    assert verdict["reasoning"] == reply["reasoning"]


def _latest_run(db):
    from entity_resolution.ui.routes.metrics import latest_run_for_collection

    return latest_run_for_collection(db, "companies")


def test_optimize_declines_with_too_few_reviewed_pairs_and_saves_nothing(client, demo_db, store) -> None:
    db, _ = demo_db
    before = _latest_run(db)["config"]
    for i in range(5):
        store.save({"_key": f"a{i}"}, {"_key": f"b{i}"}, score=0.75, decision="match",
                   confidence=1.0, source="human")
    result = client.post("/api/review/companies/optimize").json()
    assert result["applied"] is False and result["method"] == "default"
    assert result["human_verdicts"] == 5 and "need 20" in result["warning"]
    assert _latest_run(db)["config"] == before
    assert client.get("/api/review/companies/thresholds").json()["source"] == "default"


def test_optimize_learns_from_people_only_and_sets_the_band_for_the_next_run(client, demo_db, store) -> None:
    db, _ = demo_db
    run = _latest_run(db)
    original = run["config"]
    # The demo matches at 0.8. People say these pairs, scored 0.70-0.79, match:
    # 25 matcher errors just below the threshold.
    for i in range(25):
        store.save({"_key": f"h{i}"}, {"_key": f"g{i}"}, score=0.70 + i * 0.0036, decision="match",
                   confidence=1.0, source="human")
    # The model's own verdicts, low-scored "matches", must not move the band:
    # counted as truth they would drag it down to 0.2.
    for i in range(25):
        store.save({"_key": f"m{i}"}, {"_key": f"n{i}"}, score=0.20 + i * 0.004, decision="match",
                   confidence=0.6, source="llm")
    try:
        result = client.post("/api/review/companies/optimize").json()
        assert result["applied"] is True and result["method"] == "labelled_errors"
        assert result["human_verdicts"] == 25 and result["match_threshold"] == 0.8
        assert 0.69 <= result["low_threshold"] < result["high_threshold"] <= 0.80
        saved = _latest_run(db)["config"]["active_learning"]
        assert (saved["low_threshold"], saved["high_threshold"]) == (result["low_threshold"], result["high_threshold"])
        shown = client.get("/api/review/companies/thresholds").json()
        assert shown["source"] == "configured"
        assert (shown["low_threshold"], shown["high_threshold"]) == (result["low_threshold"], result["high_threshold"])
    finally:
        db.collection(RUNS_COLLECTION).update({"_key": run["_key"], "config": original})


def test_the_threshold_tuner_finds_a_run_by_its_collection_name(client, demo_db) -> None:
    # The lookup matched only `collection`, a key the config loader ignores.
    db, summary = demo_db
    run = db.collection(RUNS_COLLECTION).get(summary["run_id"])
    try:
        response = client.post("/api/metrics/companies/apply-threshold", json={"threshold": 0.8})
        assert response.status_code == 200, response.text
        assert response.json()["run_id"] == summary["run_id"]
    finally:
        db.collection(RUNS_COLLECTION).update({"_key": run["_key"], "config": run["config"]})


def test_the_workbench_opens_on_the_collection_it_is_given(demo_db) -> None:
    from fastapi.testclient import TestClient

    from entity_resolution.ui.app import create_app

    db, _ = demo_db
    given = TestClient(create_app(db, default_collection="companies")).get("/api/health").json()
    assert given["default_collection"] == "companies"
    assert TestClient(create_app(db)).get("/api/health").json()["default_collection"] is None


def test_the_demo_command_opens_the_workbench_on_its_data(db_connection, monkeypatch) -> None:
    import os

    from click.testing import CliRunner

    from entity_resolution import cli_demo
    from entity_resolution.cli import main

    served = {}
    # Only the web server is replaced; the demo loads and resolves for real.
    monkeypatch.setattr(cli_demo, "_serve_ui", lambda db, conn, **kw: served.update(kw, db=db))
    host, port = db_connection.conn._hosts[0].rsplit(":", 1)
    name = f"{DEMO_TEST_DATABASE}_cli"
    saved_env = dict(os.environ)
    try:
        result = CliRunner().invoke(main, [
            "demo", "--host", host.split("//")[-1], "--port", port, "--password",
            db_connection.conn._auth[1], "--database", name, "--llm", "none",
        ])
        assert result.exit_code == 0, result.output
        assert served["default_collection"] == "companies"
        assert served["db"].collection("companies").count() == 44
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        from arango import ArangoClient

        conn = db_connection.conn
        sys_db = ArangoClient(hosts=conn._hosts[0]).db("_system", username=conn.username, password=conn._auth[1])
        if sys_db.has_database(name):
            sys_db.delete_database(name)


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
