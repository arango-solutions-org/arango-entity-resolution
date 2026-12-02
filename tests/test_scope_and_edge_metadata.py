"""Scope and edge-metadata configuration, and the contracts behind them.

The behaviour itself is proven on a real database in
``test_scoped_resolution_integration.py``; these tests pin what the config
accepts and rejects, that every clustering backend can be given a scope, and
that the detailed scoring path scores the way the configured method does.
"""

from __future__ import annotations

import inspect
import warnings

import pytest
from test_wiring_conformance import FakeDatabase

from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.learning.fellegi_sunter_scorer import FellegiSunterScorer
from entity_resolution.services.batch_similarity_service import BatchSimilarityService
from entity_resolution.services.clustering_backends.aql_graph import AQLGraphBackend
from entity_resolution.services.clustering_backends.gae_wcc import GAEWCCBackend
from entity_resolution.services.clustering_backends.python_dfs import PythonDFSBackend
from entity_resolution.services.clustering_backends.python_sparse import PythonSparseBackend
from entity_resolution.services.clustering_backends.python_union_find import PythonUnionFindBackend
from entity_resolution.services.wcc_clustering_service import WCCClusteringService
from entity_resolution.utils.scope import active_edges_query, cluster_key_for, validate_scope


def _config(**section):
    return ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "docs",
        "blocking": {"strategy": "exact", "fields": [{"field": "name"}]},
        **section,
    }})


def test_scope_and_edges_round_trip_and_reach_blocking():
    config = _config(scope={"ontology_id": "onto_a"},
                     edges={"metadata": {"run_id": "r1"}, "include_field_scores": True},
                     blocking={"strategy": "exact", "fields": [{"field": "name"}],
                               "filters": {"expired": {"in": ["NEVER"]}}})
    assert config.validate() == []
    again = ERPipelineConfig.from_dict(config.to_dict())
    assert again.scope == {"ontology_id": "onto_a"}
    assert again.edges.metadata == {"run_id": "r1"} and again.edges.include_field_scores
    assert again.effective_blocking_filters() == {
        "expired": {"in": ["NEVER"]}, "ontology_id": {"equals": "onto_a"},
    }
    assert "scope" not in _config().to_dict()["entity_resolution"]
    assert "edges" not in _config().to_dict()["entity_resolution"]


def test_scope_keys_are_record_fields_not_misspelt_settings():
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        _config(scope={"ontology_id": "onto_a", "tenant": "t1"})


@pytest.mark.parametrize("section, message", [
    ({"scope": ["onto_a"]}, "scope: scope must be a mapping"),
    ({"scope": {"ontology_id": {"in": ["a"]}}}, "must be a string, number or boolean"),
    ({"scope": {"bad field": "a"}}, "Invalid field name"),
    ({"scope": {"_key": "a"}}, "system attributes"),
    ({"scope": {"name": "a"}, "blocking": {"strategy": "exact", "fields": [{"field": "name"}],
                                           "filters": {"name": {"equals": "b"}}}}, "scope sets name"),
    ({"edges": {"metadata": {"suppressed": False}}}, "cannot be set as metadata"),
    ({"edges": {"metadata": {"_from": "x"}}}, "cannot be set as metadata"),
    ({"scope": {"ontology_id": "a"}, "edges": {"metadata": {"ontology_id": "b"}}}, "scope sets it"),
])
def test_a_scope_or_metadata_that_cannot_be_honoured_is_reported(section, message):
    errors = _config(**section).validate()
    assert any(message in e for e in errors), errors


@pytest.mark.parametrize("backend", [
    PythonDFSBackend, PythonUnionFindBackend, PythonSparseBackend, AQLGraphBackend, GAEWCCBackend,
])
def test_every_clustering_backend_takes_a_scope(backend):
    """WCCClusteringService passes scope= to whichever backend it builds."""
    assert "scope" in inspect.signature(backend.__init__).parameters
    assert backend(FakeDatabase(), "edges", "docs", scope={"ontology_id": "a"}).scope == {"ontology_id": "a"}


def test_the_pipeline_passes_its_scope_to_clustering(monkeypatch):
    import entity_resolution.core.configurable_pipeline as pipeline_module
    from entity_resolution import ConfigurableERPipeline

    seen = {}

    class Recorder(WCCClusteringService):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

        def cluster(self, store_results=True, truncate_existing=True):
            return []

    monkeypatch.setattr(pipeline_module, "WCCClusteringService", Recorder)
    ConfigurableERPipeline(db=FakeDatabase(), config=_config(scope={"ontology_id": "a"})).run_clustering()
    assert seen["scope"] == {"ontology_id": "a"} and seen["vertex_collection"] == "docs"


def test_a_scoped_service_needs_the_vertex_collection():
    with pytest.raises(ValueError, match="vertex_collection"):
        WCCClusteringService(FakeDatabase(), scope={"ontology_id": "a"})


def test_scope_values_are_bound_and_field_names_checked_in_the_shared_query():
    bind = {}
    query = active_edges_query("edges", "docs", {"ontology_id": "a'] OR true //"}, bind)
    assert "a'] OR true" not in query and bind["scope_0"] == "a'] OR true //"
    with pytest.raises(ValueError):
        active_edges_query("edges", "docs", {"ontology_id) OR true //": "a"}, {})
    with pytest.raises(ValueError):
        validate_scope({"x": ["a"]})


def test_cluster_keys_match_the_steward_recluster_and_differ_by_scope():
    from entity_resolution.services.feedback_application_service import FeedbackApplicationService

    members = ["b", "a"]
    assert cluster_key_for(members) == FeedbackApplicationService._cluster_key(["a", "b"])
    assert cluster_key_for(members, {"o": "x/1"}).startswith("x-1_")
    assert cluster_key_for(members, {"o": "x"}) != cluster_key_for(members, {"o": "y"})


def test_detailed_scores_use_the_configured_method():
    """compute_similarities_detailed scored every pair with the weighted average."""
    docs = [{"_key": "a", "name": "ACME", "city": "X"}, {"_key": "b", "name": "ACME", "city": None}]
    scorer = FellegiSunterScorer(m={"name": 0.9, "city": 0.9}, u={"name": 0.1, "city": 0.1})
    service = BatchSimilarityService(
        FakeDatabase(results=docs), "docs", {"name": 0.5, "city": 0.5},
        scoring_method="fellegi_sunter", fs_scorer=scorer,
    )
    (plain,) = service.compute_similarities([("a", "b")], threshold=0.0)
    (detailed,) = service.compute_similarities_detailed([("a", "b")], threshold=0.0)
    assert detailed["weighted_score"] == plain[2] == detailed["overall_score"]
    assert detailed["scoring_method"] == "fellegi_sunter"
    assert detailed["weighted_score"] != 1.0  # the weighted average of the one observed field
    assert detailed["field_scores"]["city"] == 0.0  # float-only contract kept by default
