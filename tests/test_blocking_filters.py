"""Blocking filters from pipeline config, applied to both records of a pair.

Strategies accepted ``filters`` but pipeline config had no way to pass them,
and where they were used, vector and BM25 applied them to the source record
only, honoured a few operators and silently skipped the rest. A consumer that
shares one collection between many scopes (arango-ontoextract, issue #7) needs
a filter that keeps every candidate pair inside one scope.

Real classes throughout; only the database wire is faked (FakeDatabase), and
the strategy classes are swapped in the pipeline module only to record what
the pipeline passes them.
"""

from __future__ import annotations

import warnings

import pytest
from test_wiring_conformance import FakeDatabase

import entity_resolution.core.configurable_pipeline as pipeline_module
from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import BlockingConfig, ERPipelineConfig
from entity_resolution.similarity.ann_adapter import ANNAdapter
from entity_resolution.strategies import BM25BlockingStrategy, CollectBlockingStrategy
from entity_resolution.utils.aql_builders import (
    FILTER_OPERATORS,
    build_aql_filter_conditions,
    validate_field_filters,
)

SCOPE = {"ontology_id": {"equals": "onto_a"}, "expired": {"in": ["NEVER"]}}


# ---------------------------------------------------------------------------
# The one builder
# ---------------------------------------------------------------------------

def test_every_operator_becomes_a_bound_condition():
    conditions, binds = build_aql_filter_conditions({
        "f": {"not_null": True, "equals": "x", "not_equal": ["a", "b"], "in": [1, 2],
              "min_length": 3, "max_length": 9, "contains": "y", "regex": "^z"},
    }, var_name="d")
    assert conditions == [
        "d.f != null", "d.f == @filter_f_equals", "d.f != @filter_f_not_equal_0",
        "d.f != @filter_f_not_equal_1", "d.f IN @filter_f_in",
        "LENGTH(d.f) >= @filter_f_min_length", "LENGTH(d.f) <= @filter_f_max_length",
        "CONTAINS(d.f, @filter_f_contains)", "REGEX_TEST(d.f, @filter_f_regex)",
    ]
    assert binds["filter_f_in"] == [1, 2] and binds["filter_f_min_length"] == 3
    assert set(FILTER_OPERATORS) == {"not_null", "equals", "not_equal", "in", "min_length",
                                     "max_length", "contains", "regex"}


def test_field_reference_can_be_overridden_for_either_side():
    conditions, _ = build_aql_filter_conditions(SCOPE, var_name="d", field_ref_fn=lambda n: f"d2.{n}")
    assert conditions == ["d2.ontology_id == @filter_ontology_id_equals", "d2.expired IN @filter_expired_in"]


@pytest.mark.parametrize("spec, message", [
    ({"f": {"equal": "x"}}, "unknown filter operator"),
    ({"f": "x"}, "must be a mapping"),
    ({"f": {"in": "x"}}, "must be a list"),
    ({"f": {"min_length": "5) OR true //"}}, "non-negative integer"),
    ({"f": {"max_length": -1}}, "non-negative integer"),
    ({"bad field!": {"equals": 1}}, "Invalid field name"),
    (["f"], "must be a mapping"),
])
def test_a_filter_that_cannot_be_honoured_is_rejected_not_skipped(spec, message):
    with pytest.raises(ValueError, match=message):
        validate_field_filters(spec)


def test_strategies_reject_a_bad_filter_when_built():
    with pytest.raises(ValueError, match="unknown filter operator"):
        CollectBlockingStrategy(db=FakeDatabase(), collection="c", blocking_fields=["name"],
                                filters={"scope": {"eq": "a"}})


# ---------------------------------------------------------------------------
# Both sides of the pair
# ---------------------------------------------------------------------------

def test_bm25_filters_the_source_and_every_candidate():
    query = BM25BlockingStrategy(db=FakeDatabase(), collection="docs", search_view="docs_search",
                                 search_field="label", filters=SCOPE)._build_bm25_query()
    for var in ("d1", "d2"):
        assert f"FILTER {var}.ontology_id == @filter_ontology_id_equals" in query
        assert f"FILTER {var}.expired IN @filter_expired_in" in query


def test_bm25_sends_the_filter_values_it_declares():
    db = FakeDatabase()  # its AQL fake rejects undeclared bind parameters
    strategy = BM25BlockingStrategy(db=db, collection="docs", search_view="docs_search",
                                    search_field="label", filters=SCOPE)
    list(strategy.iter_candidates(chunk_size=0))
    (call,) = [c for c in db.aql.executed if "SEARCH" in c["query"]]
    assert call["bind_vars"]["filter_ontology_id_equals"] == "onto_a"
    assert call["bind_vars"]["filter_expired_in"] == ["NEVER"]


def test_vector_all_pairs_filters_both_documents():
    from test_ann_adapter_vector_index import VEC_INDEX, _FakeDB

    db = _FakeDB(indexes=[VEC_INDEX])  # reports a native vector index
    db.aql.queue([])
    ANNAdapter(db=db, collection="customers").find_all_pairs(
        similarity_threshold=0.7, limit_per_entity=5, filters=SCOPE)
    call = db.aql.calls[-1]
    for var in ("doc1", "doc2"):
        assert f"{var}.ontology_id == @filter_ontology_id_equals" in call["query"]
    assert call["bind_vars"]["over_k"] == 5 * 4 + 1  # over-fetch: doc2's filter runs after top-k


# ---------------------------------------------------------------------------
# From config to every strategy
# ---------------------------------------------------------------------------

def test_blocking_filters_round_trip_through_config():
    config = BlockingConfig.from_dict({"strategy": "exact", "fields": [{"field": "name"}], "filters": SCOPE})
    assert config.filters == SCOPE
    assert BlockingConfig.from_dict(config.to_dict()).filters == SCOPE
    assert "filters" not in BlockingConfig.from_dict({"strategy": "exact"}).to_dict()


def test_pipeline_validation_reports_a_bad_filter():
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "docs", "blocking": {"strategy": "exact", "fields": [{"field": "name"}],
                                                 "filters": {"scope": {"eq": "a"}}}}})
    assert any(e.startswith("blocking.filters:") and "eq" in e for e in config.validate())


class _Recorder:
    calls: list = []

    def __init__(self, **kwargs):
        _Recorder.calls.append(kwargs)

    def generate_candidates(self):
        return []

    def check_embeddings_exist(self):
        return {}


@pytest.mark.parametrize("strategy, cls_name", [
    ("exact", "CollectBlockingStrategy"), ("bm25", "BM25BlockingStrategy"),
    ("vector", "VectorBlockingStrategy"), ("lsh", "LSHBlockingStrategy"),
    ("graph_embedding", "GraphEmbeddingBlockingStrategy"),
])
def test_pipeline_passes_blocking_filters_to_every_strategy(monkeypatch, strategy, cls_name):
    import inspect

    real = getattr(pipeline_module, cls_name)
    assert "filters" in inspect.signature(real.__init__).parameters
    monkeypatch.setattr(pipeline_module, cls_name, _Recorder)
    _Recorder.calls = []
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "docs",
        "blocking": {"strategy": strategy, "fields": [{"field": "label"}], "search_field": "label",
                     "edge_collection": "rel", "filters": SCOPE},
    }})
    ConfigurableERPipeline(db=FakeDatabase(), config=config).run_blocking()
    (kwargs,) = _Recorder.calls
    assert kwargs["filters"] == SCOPE


# ---------------------------------------------------------------------------
# Config keys nothing reads
# ---------------------------------------------------------------------------

def test_a_misspelt_key_is_reported_with_a_suggestion():
    with pytest.warns(UserWarning, match=r"blocking\.filter \(did you mean blocking\.filters\?\)"):
        ERPipelineConfig.from_dict({"entity_resolution": {
            "collection_name": "docs",
            "blocking": {"strategy": "exact", "filter": SCOPE},
        }})


def test_top_level_and_nested_section_keys_are_checked():
    with pytest.warns(UserWarning) as caught:
        ERPipelineConfig.from_dict({"entity_resolution": {
            "colection_name": "docs", "similarity": {"thresold": 0.7}, "etl": {"canonical": {"bogus": 1}},
        }})
    (message,) = [str(w.message) for w in caught]
    assert "colection_name (did you mean collection_name?)" in message
    assert "similarity.thresold (did you mean similarity.threshold?)" in message
    assert "etl.canonical.bogus" in message


def test_a_config_whose_keys_are_all_read_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        ERPipelineConfig.from_dict({"entity_resolution": {
            "entity_type": "company", "collection_name": "docs", "edge_collection": "e",
            "cluster_collection": "c",
            "blocking": {"strategy": "exact", "fields": [{"field": "name"}], "filters": SCOPE},
            "similarity": {"field_weights": {"name": 1.0}, "threshold": 0.8},
            "clustering": {"min_cluster_size": 2},
        }})
