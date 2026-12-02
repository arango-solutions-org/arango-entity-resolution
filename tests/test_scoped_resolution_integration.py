"""Resolving one scope of a shared collection at a time (real ArangoDB).

arango-ontoextract keeps every ontology in one collection, one similarity edge
collection and one cluster collection (issue #7, items 6 and 8). A run for one
ontology used to truncate every other ontology's clusters, key its own by
position, and write edges that said nothing about which run or scope made them.

The data holds the same records in two scopes, so any leak across them shows.
"""

from __future__ import annotations

import uuid

import pytest

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.services.clustering_backends.gae_wcc import GAEWCCBackend
from entity_resolution.services.feedback_application_service import FeedbackApplicationService
from entity_resolution.services.golden_record_persistence_service import GoldenRecordPersistenceService
from entity_resolution.services.wcc_clustering_service import WCCClusteringService
from entity_resolution.utils.scope import cluster_key_for

pytestmark = pytest.mark.integration

NAMES = ["Acme Holdings", "Acme Holdings Ltd", "Bolt Industries", "Bolt Industries Inc"]


@pytest.fixture
def shared(db_connection):
    suffix = uuid.uuid4().hex[:8]
    names = {k: f"sc_{k}_{suffix}" for k in ("docs", "edges", "clusters", "golden", "resolved")}
    docs = db_connection.create_collection(names["docs"])
    docs.insert_many([
        {"_key": f"{scope.lower()}{i}", "ontology_id": scope, "label": label, "kind": "org"}
        for scope in ("A", "B") for i, label in enumerate(NAMES)
    ])
    yield names
    for name in names.values():
        if db_connection.has_collection(name):
            db_connection.delete_collection(name)


def _config(names, scope, run_id="r1", **edges):
    return ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": names["docs"],
        "edge_collection": names["edges"],
        "cluster_collection": names["clusters"],
        "scope": {"ontology_id": scope},
        "blocking": {"strategy": "exact", "fields": [{"field": "label"}]},
        "similarity": {"field_weights": {"label": 1.0}, "threshold": 0.5},
        "edges": {"metadata": {"run_id": run_id}, **edges},
    }})


def _clusters(db, names):
    return {c["_key"]: c for c in db.collection(names["clusters"]).all()}


def _edges(db, names):
    return list(db.collection(names["edges"]).all())


def _seed_pairs(db, names, pairs, extra=None):
    """Write similarity edges directly, as an earlier run would have."""
    coll = db.collection(names["edges"]) if db.has_collection(names["edges"]) else \
        db.create_collection(names["edges"], edge=True)
    coll.insert_many([
        {"_from": f"{names['docs']}/{a}", "_to": f"{names['docs']}/{b}", "similarity": 0.9, **(extra or {})}
        for a, b in pairs
    ])


def _run_pipeline(db, names, scope, **kwargs):
    pipeline = ConfigurableERPipeline(db=db, config=_config(names, scope, **kwargs))
    matches = [("{}0".format(scope.lower()), "{}1".format(scope.lower()), 0.95),
               ("{}2".format(scope.lower()), "{}3".format(scope.lower()), 0.93)]
    pipeline.run_edge_creation(matches)
    return pipeline.run_clustering()


def test_a_scoped_run_leaves_other_scopes_clusters_alone(db_connection, shared):
    _run_pipeline(db_connection, shared, "A")
    a_clusters = _clusters(db_connection, shared)
    assert {c["scope"]["ontology_id"] for c in a_clusters.values()} == {"A"}

    _run_pipeline(db_connection, shared, "B")
    after = _clusters(db_connection, shared)
    assert set(a_clusters) <= set(after), "B's run removed A's clusters"
    assert {c["scope"]["ontology_id"] for c in after.values()} == {"A", "B"}
    assert len(after) == 4


def test_cluster_keys_are_stable_and_carry_the_scope(db_connection, shared):
    _run_pipeline(db_connection, shared, "A")
    first = set(_clusters(db_connection, shared))
    _run_pipeline(db_connection, shared, "A")
    assert set(_clusters(db_connection, shared)) == first
    assert cluster_key_for(["a0", "a1"], {"ontology_id": "A"}) in first
    assert all(key.startswith("A_") for key in first)


def test_edges_carry_scope_run_id_and_field_scores(db_connection, shared):
    pipeline = ConfigurableERPipeline(
        db=db_connection, config=_config(shared, "A", include_field_scores=True))
    pipeline.run_edge_creation([("a0", "a1", 0.95)])
    (edge,) = _edges(db_connection, shared)
    assert edge["ontology_id"] == "A" and edge["run_id"] == "r1"
    assert set(edge["field_scores"]) == {"label"} and 0 < edge["field_scores"]["label"] <= 1


def test_a_rerun_refreshes_metadata_and_keeps_a_verdict(db_connection, shared):
    _run_pipeline(db_connection, shared, "A", run_id="r1")
    FeedbackApplicationService(
        db_connection, edge_collection=shared["edges"], cluster_collection=shared["clusters"],
        vertex_collection=shared["docs"],
    ).apply_verdict("a0", "a1", "no_match")
    _run_pipeline(db_connection, shared, "A", run_id="r2")

    edges = {(e["_from"].rsplit("/", 1)[1], e["_to"].rsplit("/", 1)[1]): e for e in _edges(db_connection, shared)}
    rejected = edges[("a0", "a1")]
    assert rejected["run_id"] == "r2", "a rerun left the first run's metadata"
    assert rejected["suppressed"] is True, "a rerun erased a steward verdict"
    members = sorted(c["member_keys"] for c in _clusters(db_connection, shared).values())
    assert members == [["a2", "a3"]]


def test_unstamped_verdict_and_legacy_edges_still_count(db_connection, shared):
    """Membership comes from the records, so edges nobody stamped are clustered."""
    _seed_pairs(db_connection, shared, [("a0", "a1"), ("b0", "b1")])  # no scope stamp
    FeedbackApplicationService(
        db_connection, edge_collection=shared["edges"], cluster_collection=shared["clusters"],
        vertex_collection=shared["docs"],
    ).apply_verdict("a1", "a2", "match", score=0.4)  # inserts an unstamped confirmed edge
    WCCClusteringService(
        db_connection, edge_collection=shared["edges"], cluster_collection=shared["clusters"],
        vertex_collection=shared["docs"], scope={"ontology_id": "A"}, backend="python_union_find",
    ).cluster()
    (cluster,) = _clusters(db_connection, shared).values()
    assert cluster["member_keys"] == ["a0", "a1", "a2"]


@pytest.mark.parametrize("backend", ["python_dfs", "python_union_find", "python_sparse", "aql_graph"])
def test_every_backend_follows_only_paths_inside_the_scope(db_connection, shared, backend):
    # a0 reaches a3 in two hops through b0 (another scope) and in three hops
    # inside A. A traversal that marks a3 visited on the short path and then
    # filters it out would lose it; every backend must return one component.
    _seed_pairs(db_connection, shared, [("a0", "b0"), ("b0", "a3"), ("a0", "a1"), ("a1", "a2"), ("a2", "a3")])
    clusters = WCCClusteringService(
        db_connection, edge_collection=shared["edges"], cluster_collection=shared["clusters"],
        vertex_collection=shared["docs"], scope={"ontology_id": "A"}, backend=backend,
    ).cluster()
    assert clusters == [["a0", "a1", "a2", "a3"]]


def test_gae_loads_a_projection_of_the_scope_only(db_connection, shared):
    _seed_pairs(db_connection, shared, [("a0", "a1"), ("b0", "b1"), ("a0", "b0")])
    backend = GAEWCCBackend(db_connection, shared["edges"], shared["docs"], scope={"ontology_id": "A"})
    source = backend._prepare_edge_source()  # the step before the engine is involved
    try:
        projected = [(e["_from"].rsplit("/", 1)[1], e["_to"].rsplit("/", 1)[1])
                     for e in db_connection.collection(source).all()]
        assert source != shared["edges"] and projected == [("a0", "a1")]
    finally:
        backend._drop_temp_edge_collection()


def test_a_steward_recluster_keeps_the_scope_and_is_replaced_not_duplicated(db_connection, shared):
    _seed_pairs(db_connection, shared, [("a0", "a1"), ("a1", "a2")])
    kwargs = dict(edge_collection=shared["edges"], cluster_collection=shared["clusters"],
                  vertex_collection=shared["docs"])
    WCCClusteringService(db_connection, scope={"ontology_id": "A"}, **kwargs).cluster()
    FeedbackApplicationService(db_connection, **kwargs).apply_and_recluster("a1", "a2", "no_match")
    reclustered = _clusters(db_connection, shared)
    assert [c["scope"] for c in reclustered.values()] == [{"ontology_id": "A"}]

    WCCClusteringService(db_connection, scope={"ontology_id": "A"}, **kwargs).cluster()
    assert _clusters(db_connection, shared).keys() == reclustered.keys()


def test_golden_records_retire_only_inside_their_scope(db_connection, shared):
    _seed_pairs(db_connection, shared, [("a0", "a1"), ("b0", "b1")])
    kwargs = dict(edge_collection=shared["edges"], cluster_collection=shared["clusters"],
                  vertex_collection=shared["docs"])
    golden = dict(source_collection=shared["docs"], cluster_collection=shared["clusters"],
                  golden_collection=shared["golden"], resolved_edge_collection=shared["resolved"])
    for scope in ("A", "B"):
        WCCClusteringService(db_connection, scope={"ontology_id": scope}, **kwargs).cluster()
        GoldenRecordPersistenceService(db_connection, scope={"ontology_id": scope}, **golden).run()

    # A's cluster changes; A's golden run must retire A's old record and nothing of B's.
    FeedbackApplicationService(db_connection, **kwargs).apply_verdict("a1", "a2", "match", score=0.4)
    WCCClusteringService(db_connection, scope={"ontology_id": "A"}, **kwargs).cluster()
    result = GoldenRecordPersistenceService(db_connection, scope={"ontology_id": "A"}, **golden).run()

    records = list(db_connection.collection(shared["golden"]).all())
    stale = {tuple(g["memberKeys"]) for g in records if g["stale"]}
    live = {tuple(g["memberKeys"]) for g in records if not g["stale"]}
    assert stale == {("a0", "a1")} and result["golden_records_flagged_stale"] == 1
    assert live == {("a0", "a1", "a2"), ("b0", "b1")}
    assert all(g["resolutionScope"]["ontology_id"] == g["memberKeys"][0][0].upper() for g in records)


def test_blocking_reads_only_the_scope(db_connection, shared):
    def pairs(scope):
        config = _config(shared, "A")
        config.scope = scope
        config.blocking.fields = [{"field": "kind"}]  # every record shares it
        return ConfigurableERPipeline(db=db_connection, config=config).run_blocking()

    crossing = lambda ps: [p for p in ps if p["doc1_key"][0] != p["doc2_key"][0]]
    assert crossing(pairs(None)), "without a scope the data must pair across scopes"
    scoped = pairs({"ontology_id": "A"})
    assert len(scoped) == 6 and not crossing(scoped)
    assert all(p["doc1_key"].startswith("a") for p in scoped)


def test_unstamped_clusters_are_replaced_only_in_their_own_scope(db_connection, shared):
    """Clusters from before the scope was configured carry no stamp."""
    clusters = db_connection.create_collection(shared["clusters"])
    docs = shared["docs"]
    clusters.insert_many([
        {"_key": "cluster_000000", "members": [f"{docs}/a0", f"{docs}/a1"], "member_keys": ["a0", "a1"]},
        {"_key": "cluster_000001", "members": [f"{docs}/b0", f"{docs}/b1"], "member_keys": ["b0", "b1"]},
    ])
    _seed_pairs(db_connection, shared, [("a0", "a1")])
    WCCClusteringService(
        db_connection, edge_collection=shared["edges"], cluster_collection=shared["clusters"],
        vertex_collection=docs, scope={"ontology_id": "A"},
    ).cluster()
    keys = set(_clusters(db_connection, shared))
    assert "cluster_000000" not in keys, "A's unstamped cluster survived beside its replacement"
    assert "cluster_000001" in keys, "B's unstamped cluster was removed by A's run"
    assert cluster_key_for(["a0", "a1"], {"ontology_id": "A"}) in keys
