"""Steward verdicts must bind on edges the pipeline wrote (real ArangoDB).

Through 3.10.2 ConfigurableERPipeline wrote similarity edges and cluster members
as ``vertices/<key>``. A Workbench verdict addresses the pair as
``<collection>/<key>``, which hashes to a different deterministic edge key, so
"no_match" suppressed a second edge and the pipeline's edge kept the pair
clustered. The unit and integration suites missed it because every test seeded
edges with ``vertex_collection`` set; these run the real pipeline instead.

The second half checks ``scripts/migrations/002_repoint_vertices_edges.py`` on
data written the old way.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.services.feedback_application_service import FeedbackApplicationService
from entity_resolution.services.golden_record_persistence_service import (
    GoldenRecordPersistenceService,
    golden_key_for,
    member_ids_for,
)
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService
from entity_resolution.services.wcc_clustering_service import WCCClusteringService

pytestmark = pytest.mark.integration

_spec = importlib.util.spec_from_file_location(
    "repoint_002", Path(__file__).resolve().parent.parent / "scripts" / "migrations" / "002_repoint_vertices_edges.py")
repoint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(repoint)


@pytest.fixture
def names(db_connection):
    s = uuid.uuid4().hex[:8]
    n = {"vertex": f"vid_co_{s}", "edge": f"vid_sim_{s}", "cluster": f"vid_cl_{s}",
         "golden": f"vid_gold_{s}", "resolved": f"vid_res_{s}"}
    db_connection.create_collection(n["vertex"]).insert_many([
        {"_key": "a", "name": "Acme Corporation", "city": "Austin"},
        {"_key": "b", "name": "Acme Corporation", "city": "Austin"},
        {"_key": "c", "name": "Zenith Ltd", "city": "Boston"},
    ])
    yield n
    for name in n.values():
        if db_connection.has_collection(name):
            db_connection.delete_collection(name)


def _pipeline(db, n):
    return ConfigurableERPipeline(db=db, config=ERPipelineConfig.from_dict({"entity_resolution": {
        "entity_type": "company", "collection_name": n["vertex"],
        "edge_collection": n["edge"], "cluster_collection": n["cluster"],
        "blocking": {"strategy": "exact", "fields": [{"field": "city"}]},
        "similarity": {"field_weights": {"name": 1.0}, "threshold": 0.8},
        "clustering": {"min_cluster_size": 2},
    }}))


def _verdicts(db, n):
    return FeedbackApplicationService(db=db, edge_collection=n["edge"], vertex_collection=n["vertex"],
                                      cluster_collection=n["cluster"])


def _recluster(db, n):
    return WCCClusteringService(db=db, edge_collection=n["edge"], cluster_collection=n["cluster"],
                                vertex_collection=n["vertex"], min_cluster_size=2).cluster(store_results=False)


def test_pipeline_edges_and_clusters_name_the_real_collection(db_connection, names):
    _pipeline(db_connection, names).run()
    edges = list(db_connection.collection(names["edge"]).all())
    assert [(e["_from"], e["_to"]) for e in edges] == [(f"{names['vertex']}/a", f"{names['vertex']}/b")]
    (cluster,) = db_connection.collection(names["cluster"]).all()
    assert sorted(cluster["members"]) == [f"{names['vertex']}/a", f"{names['vertex']}/b"]


def test_no_match_verdict_on_a_pipeline_pair_splits_it(db_connection, names):
    _pipeline(db_connection, names).run()
    _verdicts(db_connection, names).apply_and_recluster("a", "b", "no_match", actor="steward")

    edges = list(db_connection.collection(names["edge"]).all())
    assert len(edges) == 1 and edges[0]["suppressed"] is True  # the same edge, not a second one
    assert _recluster(db_connection, names) == []


def test_golden_records_from_pipeline_clusters_use_the_workbench_key(db_connection, names):
    _pipeline(db_connection, names).run()
    GoldenRecordPersistenceService(
        db=db_connection, source_collection=names["vertex"], cluster_collection=names["cluster"],
        golden_collection=names["golden"], resolved_edge_collection=names["resolved"],
    ).run()
    (golden,) = db_connection.collection(names["golden"]).all()
    assert golden["_key"] == golden_key_for(member_ids_for(["a", "b"], names["vertex"]))


def _write_legacy(db, n):
    """What 3.10.2's pipeline left behind, plus a verdict a steward then made."""
    SimilarityEdgeService(db=db, edge_collection=n["edge"]).create_edges([("a", "b", 0.97)])
    WCCClusteringService(db=db, edge_collection=n["edge"], cluster_collection=n["cluster"],
                         min_cluster_size=2).cluster(store_results=True)
    GoldenRecordPersistenceService(
        db=db, source_collection=n["vertex"], cluster_collection=n["cluster"],
        golden_collection=n["golden"], resolved_edge_collection=n["resolved"],
    ).run()
    (golden,) = db.collection(n["golden"]).all()
    db.collection(n["golden"]).update({"_key": golden["_key"], "fieldOverrides": {"name": "ACME Corp"}})
    _verdicts(db, n).apply_verdict("a", "b", "no_match", actor="steward")


def test_repair_script_makes_the_old_verdict_bind_and_keeps_steward_input(db_connection, names):
    _write_legacy(db_connection, names)
    assert _recluster(db_connection, names) == [["a", "b"]]  # the defect, before repair

    counts = repoint.repair(
        db_connection, edge_collection=names["edge"], vertex_collection=names["vertex"],
        cluster_collection=names["cluster"], golden_collection=names["golden"],
        resolved_edge_collection=names["resolved"],
    )
    assert counts["edges_repointed"] == 1 and counts["edges_merged"] == 1
    assert counts["clusters_repointed"] == 1 and counts["golden_rekeyed"] == 1

    (edge,) = db_connection.collection(names["edge"]).all()
    assert edge["suppressed"] is True and edge["similarity"] == 0.97  # verdict wins, score kept
    assert _recluster(db_connection, names) == []

    (cluster,) = db_connection.collection(names["cluster"]).all()
    assert all(m.startswith(f"{names['vertex']}/") for m in cluster["members"])
    (golden,) = db_connection.collection(names["golden"]).all()
    assert golden["_key"] == golden_key_for(member_ids_for(["a", "b"], names["vertex"]))
    assert golden["fieldOverrides"] == {"name": "ACME Corp"}
    resolved = list(db_connection.collection(names["resolved"]).all())
    assert resolved and all(r["_from"].startswith(f"{names['vertex']}/") for r in resolved)
    assert all(r["_to"] == f"{names['golden']}/{golden['_key']}" for r in resolved)


def _snapshot(db, n):
    return {name: sorted((d["_key"], d.get("_from"), d.get("_to")) for d in db.collection(c).all())
            for name, c in n.items() if db.has_collection(c)}


def test_repair_script_dry_run_writes_nothing(db_connection, names):
    # No verdict here, so every legacy edge takes the insert-under-new-key path.
    SimilarityEdgeService(db=db_connection, edge_collection=names["edge"]).create_edges([("a", "b", 0.97)])
    WCCClusteringService(db=db_connection, edge_collection=names["edge"], cluster_collection=names["cluster"],
                         min_cluster_size=2).cluster(store_results=True)
    before = _snapshot(db_connection, names)
    counts = repoint.repair(db_connection, dry_run=True, edge_collection=names["edge"],
                            vertex_collection=names["vertex"], cluster_collection=names["cluster"])
    assert counts["edges_repointed"] == 1 and counts["edges_merged"] == 0
    assert _snapshot(db_connection, names) == before


def test_repair_script_is_idempotent(db_connection, names):
    _write_legacy(db_connection, names)
    kwargs = dict(edge_collection=names["edge"], vertex_collection=names["vertex"],
                  cluster_collection=names["cluster"], golden_collection=names["golden"],
                  resolved_edge_collection=names["resolved"])
    repoint.repair(db_connection, **kwargs)
    assert set(repoint.repair(db_connection, **kwargs).values()) == {0}


def test_repair_script_lets_the_verdict_win_a_conflicting_flag(db_connection, names):
    edges = db_connection.collection(names["edge"]) if db_connection.has_collection(names["edge"]) \
        else db_connection.create_collection(names["edge"], edge=True)
    edges.insert({"_from": "vertices/a", "_to": "vertices/b", "similarity": 0.97, "suppressed": False})
    _verdicts(db_connection, names).apply_verdict("a", "b", "no_match", actor="steward")
    repoint.repair(db_connection, edge_collection=names["edge"], vertex_collection=names["vertex"])
    (edge,) = edges.all()
    assert edge["suppressed"] is True and edge["suppressed_by"] == "steward"


def test_pipeline_warns_while_legacy_edges_remain(db_connection, names, caplog):
    SimilarityEdgeService(db=db_connection, edge_collection=names["edge"]).create_edges([("a", "c", 0.9)])
    with caplog.at_level("WARNING"):
        _pipeline(db_connection, names).run()
    assert "002_repoint_vertices_edges.py" in caplog.text
