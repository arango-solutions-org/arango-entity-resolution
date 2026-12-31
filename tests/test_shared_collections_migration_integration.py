"""Results move from ``similarTo`` and ``entity_clusters`` to a pair per collection.

Those names are global to a database, so every test gets a database of its own.
The old state is written by the pipeline itself with the names 3.16 defaulted to,
and verdicts by the service the Workbench uses, so the samples are what a real
database holds rather than what this file thinks it holds.
"""

from __future__ import annotations

import json
import uuid
from urllib.parse import urlsplit

import pytest
from arango import ArangoClient
from click.testing import CliRunner

from entity_resolution.cli import main
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline
from entity_resolution.migrations import migrate_shared_collections, shared_collections
from entity_resolution.services.feedback_application_service import FeedbackApplicationService
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService
from entity_resolution.services.wcc_clustering_service import WCCClusteringService
from entity_resolution.utils.pipeline_utils import get_pipeline_statistics
from entity_resolution.utils.result_collections import UnmigratedResultsError

pytestmark = pytest.mark.integration

OLD = {"edge_collection": "similarTo", "cluster_collection": "entity_clusters"}


@pytest.fixture
def db(db_connection):
    """An empty database holding customers and products, three duplicates each."""
    name = f"er_names_{uuid.uuid4().hex[:8]}"
    system = _client(db_connection, "_system")
    system.create_database(name)
    database = _client(db_connection, name)
    for collection in ("customers", "products"):
        database.create_collection(collection).insert_many([
            {"_key": str(i), "name": "Acme", "grp": "a"} for i in (1, 2, 3)])
    yield database
    system.delete_database(name)


def _connection(db):
    url = urlsplit(db.conn._hosts[0])
    return url.hostname, url.port, db.conn.username, db.conn._auth[1]


def _client(db, name):
    host, port, username, password = _connection(db)
    return ArangoClient(hosts=f"http://{host}:{port}").db(name, username=username, password=password)


def _resolve(db, collection, **names):
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": collection, **names,
        "blocking": {"strategy": "exact", "fields": ["grp"]},
        "similarity": {"threshold": 0.8, "field_weights": {"name": 1.0}},
    }})
    return ConfigurableERPipeline(db=db, config=config).run()


def _reject(db, collection, a, b, *, edges="similarTo", clusters="entity_clusters", decision="no_match"):
    FeedbackApplicationService(db, edges, collection, clusters).apply_verdict(a, b, decision, actor="Sam")


def _dump(db):
    """Every document of every collection, without the revision."""
    return {
        c["name"]: {d["_key"]: {k: v for k, v in d.items() if k not in ("_id", "_rev")}
                    for d in db.collection(c["name"])}
        for c in db.collections() if not c["system"]
    }


def _members(db, collection):
    return sorted(sorted(c["member_keys"]) for c in db.collection(collection))


@pytest.fixture
def old(db):
    """Both collections resolved by 3.16, with one pair of customers rejected."""
    _resolve(db, "customers", **OLD)
    _resolve(db, "products", **OLD)
    _reject(db, "customers", "1", "2")
    return db


# --- The defaults -----------------------------------------------------------


def test_each_collection_gets_its_own_edges_and_clusters(db):
    _resolve(db, "customers")
    _resolve(db, "products")
    for name in ("customers", "products"):
        assert db.collection(f"{name}_similarity_edges").count() == 3
        assert _members(db, f"{name}_clusters") == [["1", "2", "3"]]
    assert not db.has_collection("similarTo") and not db.has_collection("entity_clusters")


def test_a_run_with_the_defaults_shows_in_the_workbench(db):
    """The README's first example used to end in an empty Workbench."""
    testclient = pytest.importorskip("fastapi.testclient")
    from entity_resolution.ui.app import create_app

    _resolve(db, "customers")
    client = testclient.TestClient(create_app(db))
    assert client.get("/api/clusters/customers/stats").json()["total_clusters"] == 1
    status = client.get("/api/pipeline/status/customers").json()
    assert (status["edge_stats"]["total_edges"], status["cluster_count"]) == (3, 1)


def test_the_services_default_to_the_same_collections_as_the_pipeline(db):
    SimilarityEdgeService(db, vertex_collection="customers").create_edges([("1", "2", 0.9)])
    clustering = WCCClusteringService(db, vertex_collection="customers")
    assert [sorted(c) for c in clustering.cluster()] == [["1", "2"]]
    stats = get_pipeline_statistics(db, "customers")
    assert (stats["edges"]["total"], stats["clusters"]["total"]) == (1, 1)


def test_the_statistics_of_an_unmigrated_collection_are_not_reported_as_empty(old):
    with pytest.raises(UnmigratedResultsError):
        get_pipeline_statistics(old, "customers")


# --- A run against results that have not been moved --------------------------


@pytest.mark.parametrize("start", [
    lambda db: _resolve(db, "customers"),
    lambda db: SimilarityEdgeService(db, vertex_collection="customers"),
    lambda db: WCCClusteringService(db, vertex_collection="customers"),
], ids=["pipeline", "edge_service", "clustering_service"])
def test_a_run_stops_before_writing_while_results_are_in_the_old_place(old, start):
    before = _dump(old)
    with pytest.raises(UnmigratedResultsError) as error:
        start(old)
    assert "arango-er migrate-collections --collection customers --apply" in str(error.value)
    assert "edge_collection: similarTo" in str(error.value)
    assert _dump(old) == before


def test_naming_the_old_collections_keeps_working(old):
    _resolve(old, "customers", **OLD)
    assert not old.has_collection("customers_similarity_edges")
    assert old.collection("similarTo").count() == 6


def test_a_collection_without_old_results_is_not_held_up_by_another_ones(old):
    old.create_collection("vendors").insert_many([{"name": "Acme", "grp": "a"}] * 2)
    assert _resolve(old, "vendors")["edges"]["edges_created"] == 1


def test_only_the_defaulted_name_is_checked(old):
    """Clusters stay in entity_clusters by name; the edges would start afresh."""
    with pytest.raises(UnmigratedResultsError) as error:
        _resolve(old, "customers", cluster_collection="entity_clusters")
    assert "entity_clusters" not in str(error.value)


def test_a_service_given_the_old_edges_by_name_only_checks_the_clusters(old):
    old.collection("entity_clusters").truncate()
    service = WCCClusteringService(old, edge_collection="similarTo", vertex_collection="products")
    assert [sorted(c) for c in service.cluster()] == [["1", "2", "3"]]
    assert _members(old, "products_clusters") == [["1", "2", "3"]]


def test_old_clusters_do_not_hold_up_a_run_once_newer_ones_exist(old):
    old.collection("similarTo").truncate()
    old.create_collection("customers_clusters").insert({"members": ["customers/1", "customers/2"]})
    _resolve(old, "customers")
    assert _members(old, "customers_clusters") == [["1", "2", "3"]]


# --- Moving -------------------------------------------------------------------


def test_reporting_changes_nothing_and_says_what_applying_then_does(old):
    before = _dump(old)
    planned = migrate_shared_collections(old)
    assert _dump(old) == before
    done = migrate_shared_collections(old, apply=True)
    assert (planned.pop("applied"), done.pop("applied")) == (False, True)
    assert planned == done
    assert done["collections"] == [
        {"collection": c, "edge_collection": f"{c}_similarity_edges",
         "cluster_collection": f"{c}_clusters", "edges": 3, "clusters": 1}
        for c in ("customers", "products")]
    assert (done["left"], done["graphs"]) == ([], [])


def test_every_document_arrives_unchanged_and_nothing_else_is_touched(old):
    before = _dump(old)
    migrate_shared_collections(old, apply=True)
    after = _dump(old)
    for name in ("customers", "products"):
        assert after.pop(f"{name}_similarity_edges") == {
            k: e for k, e in before["similarTo"].items() if e["_from"].startswith(f"{name}/")}
        assert after.pop(f"{name}_clusters") == {
            k: c for k, c in before["entity_clusters"].items() if c["members"][0].startswith(f"{name}/")}
    assert after.pop("similarTo") == after.pop("entity_clusters") == {}
    assert after == {k: v for k, v in before.items() if k not in ("similarTo", "entity_clusters")}
    moved = _dump(old)
    again = migrate_shared_collections(old, apply=True)
    assert again["collections"] == []
    assert _dump(old) == moved


def test_a_rejected_pair_stays_rejected_after_the_move_and_a_new_run(old):
    _reject(old, "customers", "1", "3")
    migrate_shared_collections(old, apply=True)
    _resolve(old, "customers")
    assert _members(old, "customers_clusters") == [["2", "3"]]


def test_one_collection_can_be_moved_alone(old):
    report = migrate_shared_collections(old, ["customers"], apply=True)
    assert [c["collection"] for c in report["collections"]] == ["customers"]
    assert old.collection("similarTo").count() == 3
    assert not old.has_collection("products_similarity_edges")


def test_an_interrupted_move_can_be_repeated(old, monkeypatch):
    """Batches of one, cut off at every query in turn, then run again."""
    monkeypatch.setattr(shared_collections, "_BATCH", 1)
    before = _dump(old)

    class CutOff:
        """The real database, until its connection drops after ``left`` queries."""
        def __init__(self, left):
            self.left, self.aql = left, self

        def __getattr__(self, name):
            return getattr(old, name)

        def execute(self, *args, **kwargs):
            if self.left == 0:
                raise ConnectionError("cut off")
            self.left -= 1
            return old.aql.execute(*args, **kwargs)

    queries = 0
    while True:
        try:
            migrate_shared_collections(CutOff(queries), apply=True)
            break
        except ConnectionError:
            queries += 1
            # Wherever it stopped, each edge is in one place or both, never in none.
            now = _dump(old)
            everywhere = {**now["similarTo"], **now.get("customers_similarity_edges", {}),
                          **now.get("products_similarity_edges", {})}
            assert everywhere == before["similarTo"]
    assert queries > 10
    after = _dump(old)
    assert after["similarTo"] == after["entity_clusters"] == {}
    assert {**after["customers_clusters"], **after["products_clusters"]} == before["entity_clusters"]


# --- Where both places have results ---------------------------------------------


@pytest.mark.parametrize("old_first", [True, False], ids=["new_is_later", "old_is_later"])
def test_the_later_verdict_wins_and_the_newer_score_stays(db, old_first):
    _resolve(db, "customers", **OLD)
    _resolve(db, "customers", edge_collection="customers_similarity_edges", cluster_collection="customers_clusters")
    new = db.collection("customers_similarity_edges")
    new.update_match({}, {"similarity": 0.77})
    _reject(db, "customers", "1", "2")
    _reject(db, "customers", "1", "2", edges=new.name, decision="match")
    (rejected,) = db.collection("similarTo").find({"suppressed": True})
    times = ("2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00")
    old_at, new_at = times if old_first else times[::-1]
    db.collection("similarTo").update({"_key": rejected["_key"], "suppressed_at": old_at})
    new.update({"_key": rejected["_key"], "confirmed_at": new_at})

    migrate_shared_collections(db, apply=True)
    edge = new.get(rejected["_key"])
    assert edge["suppressed"] is not old_first
    assert edge["similarity"] == 0.77
    assert ("confirmed_by" in edge) is old_first, "the losing verdict leaves nothing behind"
    assert (new.count(), db.collection("similarTo").count()) == (3, 0)


def test_a_verdict_only_the_old_edge_has_is_carried_over(old):
    _resolve(old, "customers", edge_collection="customers_similarity_edges", cluster_collection="customers_clusters")
    migrate_shared_collections(old, apply=True)
    assert [e["suppressed_by"] for e in old.collection("customers_similarity_edges").find(
        {"suppressed": True})] == ["Sam"]


def test_newer_clusters_are_not_mixed_with_old_ones(old):
    old.create_collection("customers_clusters").insert({"members": ["customers/1", "customers/3"]})
    for apply in (False, True):
        report = migrate_shared_collections(old, ["customers"], apply=apply)
        assert report["collections"][0]["clusters"] == 0
        assert [(x["in"], x["count"]) for x in report["left"]] == [("entity_clusters", 1)]
    assert old.collection("customers_clusters").count() == 1
    assert old.collection("entity_clusters").count() == 2


def test_a_different_pair_under_the_same_key_is_kept(old):
    (key,) = [e["_key"] for e in old.collection("similarTo").find({"suppressed": True})]
    old.create_collection("customers_similarity_edges", edge=True).insert(
        {"_key": key, "_from": "customers/8", "_to": "customers/9"})
    report = migrate_shared_collections(old, ["customers"], apply=True)
    assert old.collection("similarTo").get(key)["suppressed"] is True
    assert report["collections"][0]["edges"] == 2
    assert [x["count"] for x in report["left"]] == [1]


# --- What cannot be moved --------------------------------------------------------


def test_edges_of_no_single_collection_stay_and_are_reported(old):
    old.collection("similarTo").insert_many([
        {"_from": "customers/1", "_to": "products/1"},
        {"_from": "vertices/1", "_to": "vertices/2"},
        {"_from": "gone/1", "_to": "gone/2"},
    ])
    for apply in (False, True):
        report = migrate_shared_collections(old, apply=apply)
        reasons = {tuple(x["owners"]): x["reason"] for x in report["left"]}
        assert "different collections" in reasons["customers", "products"]
        assert "002_repoint_vertices_edges.py" in reasons["vertices",]
        assert "does not exist" in reasons["gone",]
    assert old.collection("similarTo").count() == 3
    assert not old.has_collection("gone_similarity_edges")


def test_a_named_graph_on_the_old_edges_is_reported(old):
    old.create_graph("review", edge_definitions=[{
        "edge_collection": "similarTo", "from_vertex_collections": ["customers"],
        "to_vertex_collections": ["customers"]}])
    assert migrate_shared_collections(old)["graphs"] == ["review"]


def test_a_misspelt_collection_is_an_error(old):
    before = _dump(old)
    with pytest.raises(ValueError, match="custommers"):
        migrate_shared_collections(old, ["customers", "custommers"], apply=True)
    assert _dump(old) == before


# --- The commands ----------------------------------------------------------------


def _cli(db, *args):
    host, port, username, password = _connection(db)
    return CliRunner().invoke(main, [
        *args, "--database", db.name, "--host", host, "--port", str(port),
        "--username", username, "--password", password])


def test_the_command_reports_first_and_moves_with_apply(old):
    planned = _cli(old, "migrate-collections", "--collection", "customers")
    assert planned.exit_code == 0, planned.output
    assert "Nothing was changed" in planned.output
    assert old.collection("similarTo").count() == 6
    done = _cli(old, "migrate-collections", "--collection", "customers", "--apply")
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["collections"][0]["edges"] == 3
    assert old.collection("similarTo").count() == 3


def test_watch_stops_too(old, tmp_path):
    config = tmp_path / "customers.json"
    config.write_text(json.dumps({"entity_resolution": {
        "collection_name": "customers", "blocking": {"strategy": "exact", "fields": ["grp"]},
        "similarity": {"threshold": 0.8, "field_weights": {"name": 1.0}}}}))
    before = _dump(old)
    result = _cli(old, "watch", "--config", str(config), "--once")
    assert result.exit_code != 0
    assert "migrate-collections" in result.output
    assert _dump(old) == before


def test_repair_clusters_reads_the_edges_the_pipeline_wrote(db):
    """It used to read similarTo, beside clusters from <collection>_clusters."""
    _resolve(db, "customers")
    result = _cli(db, "repair-clusters", "--collection", "customers")
    assert result.exit_code == 0, result.output
    assert not db.has_collection("similarTo")
