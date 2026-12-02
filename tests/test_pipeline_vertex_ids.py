"""Unit half of the vertex-id fix: runs in CI, where integration tests do not.

The pipeline must address a pair exactly as the Workbench verdict service does,
or a steward's verdict lands on a different edge (see
test_pipeline_vertex_ids_integration.py for the real-database consequence).
The repair script recomputes three keys; it must agree with the services that
define them, or repaired edges and golden records land under keys nothing reads.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from test_wiring_conformance import FakeCollection, FakeDatabase

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.services.feedback_application_service import FeedbackApplicationService
from entity_resolution.services.golden_record_persistence_service import (
    GoldenRecordPersistenceService,
    golden_key_for,
)
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService

_spec = importlib.util.spec_from_file_location(
    "repoint_002", Path(__file__).resolve().parent.parent / "scripts" / "migrations" / "002_repoint_vertices_edges.py")
repoint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(repoint)


class _CapturingDB(FakeDatabase):
    def __init__(self):
        super().__init__()
        self.inserted = []

    def collection(self, name):
        db = self

        class _Coll(FakeCollection):
            def insert_many(self, docs, **kwargs):
                db.inserted.extend(docs)
                return []

        return _Coll(name)


def _pipeline(db):
    return ConfigurableERPipeline(db=db, config=ERPipelineConfig.from_dict({"entity_resolution": {
        "entity_type": "company", "collection_name": "companies",
        "blocking": {"strategy": "exact", "fields": [{"field": "name"}]},
        "similarity": {"field_weights": {"name": 1.0}},
    }}))


def test_pipeline_edges_name_the_record_collection():
    db = _CapturingDB()
    _pipeline(db).run_edge_creation([("a", "b", 0.93)])
    (edge,) = db.inserted
    assert (edge["_from"], edge["_to"]) == ("companies/a", "companies/b")


def test_pipeline_edge_is_the_edge_a_workbench_verdict_targets():
    db = _CapturingDB()
    _pipeline(db).run_edge_creation([("a", "b", 0.93)])
    verdicts = FeedbackApplicationService(db=FakeDatabase(), edge_collection="e",
                                          vertex_collection="companies", cluster_collection="c")
    assert db.inserted[0]["_key"] == verdicts._edge_key(verdicts._vid("a"), verdicts._vid("b"))


def test_repair_script_keys_match_the_services_that_define_them():
    edges = SimilarityEdgeService(db=FakeDatabase(), edge_collection="e", vertex_collection="companies",
                                  auto_create_collection=False)
    assert repoint._pair_key("companies/b", "companies/a") == edges._generate_standard_deterministic_key(
        "companies/a", "companies/b")
    golden = GoldenRecordPersistenceService.__new__(GoldenRecordPersistenceService)
    assert repoint._pair_key("companies/a", "golden/x") == golden._edge_key("companies/a", "golden/x")
    ids = ["companies/b", "companies/a"]
    assert repoint._golden_key(ids) == golden_key_for(ids)


def test_repair_script_repoints_only_legacy_ids():
    assert repoint._repoint("vertices/a", "companies") == "companies/a"
    assert repoint._repoint("companies/a", "companies") == "companies/a"
    assert repoint._repoint("vertices_x/a", "companies") == "vertices_x/a"
