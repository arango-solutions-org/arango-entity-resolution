"""Several blocking strategies in one pipeline run, from config (issue #7, item 7).

``MultiStrategyOrchestrator`` combined strategies only when called directly,
and its ``from_config`` could build two of the five strategies the pipeline
runs. ``blocking.strategies`` now runs any of them from pipeline config,
through the same builder the single-strategy path uses.
"""

from __future__ import annotations

import pytest
from test_wiring_conformance import FakeDatabase

import entity_resolution.strategies.factory as factory_module
from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.core.orchestrator import MultiStrategyOrchestrator
from entity_resolution.strategies import LSHBlockingStrategy, VectorBlockingStrategy

TWO = [{"strategy": "bm25", "search_field": "label"},
       {"strategy": "vector", "similarity_threshold": 0.9}]


def _config(blocking, **root):
    return ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "docs", "blocking": blocking, **root,
    }})


def test_entries_override_the_section_and_round_trip():
    config = _config({"fields": [{"field": "label"}], "filters": {"live": {"equals": True}},
                      "limit_per_entity": 7, "merge_mode": "intersection",
                      "strategies": [*TWO, {"strategy": "exact", "filters": {"kind": {"in": ["c"]}}}]})
    assert config.validate() == []
    bm25, vector, exact = config.blocking.strategies
    assert (bm25.strategy, bm25.search_field, bm25.limit_per_entity) == ("bm25", "label", 7)
    assert vector.similarity_threshold == 0.9 and vector.fields == [{"field": "label"}]
    assert exact.filters == {"live": {"equals": True}, "kind": {"in": ["c"]}}
    again = ERPipelineConfig.from_dict(config.to_dict())
    assert again.blocking.strategy_entries == config.blocking.strategy_entries
    assert again.blocking.merge_mode == "intersection"


def test_a_misspelt_key_inside_an_entry_is_reported():
    with pytest.warns(UserWarning, match=r"blocking\.strategies\[1\]\.similarity_treshold "
                                         r"\(did you mean blocking\.strategies\[1\]\.similarity_threshold\?\)"):
        _config({"strategies": [TWO[0], {"strategy": "vector", "similarity_treshold": 0.9}]})


@pytest.mark.parametrize("blocking, message", [
    ({"strategies": [{"search_field": "label"}]}, "must be a mapping that names its strategy"),
    ({"strategies": [{"strategy": "bm25", "search_field": "x", "strategies": []}]}, "cannot be nested"),
    ({"strategies": TWO, "merge_mode": "both"}, "merge_mode must be one of"),
    ({"strategies": [{"strategy": "exact"}]}, "blocking.strategies[0].fields must be provided"),
    ({"strategies": [{"strategy": "fuzzy"}]}, "blocking.strategies[0].strategy must be"),
    ({"strategies": [{"strategy": "exact", "fields": ["n"], "filters": {"n": {"eq": 1}}}]},
     "blocking.strategies[0].filters: unknown filter operator"),
])
def test_an_entry_that_cannot_run_is_reported(blocking, message):
    errors = _config(blocking).validate()
    assert any(message in e for e in errors), errors


class _Recorder:
    built: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        _Recorder.built.append(self)

    def generate_candidates(self):
        return self.kwargs.pop("_pairs", [])

    def get_statistics(self):
        return {}

    def check_embeddings_exist(self):
        return {"total": 1}


def test_the_pipeline_runs_every_entry_with_the_scope_and_merges(monkeypatch):
    pairs = {"BM25BlockingStrategy": [{"doc1_key": "a", "doc2_key": "b"}],
             "VectorBlockingStrategy": [{"doc1_key": "b", "doc2_key": "a"}, {"doc1_key": "a", "doc2_key": "c"}]}
    for name, found in pairs.items():
        cls = type(name, (_Recorder,), {"generate_candidates": lambda self, f=found: list(f)})
        monkeypatch.setattr(factory_module, name, cls)
    _Recorder.built = []

    entries = [TWO[0], {**TWO[1], "filters": {"has_vector": {"equals": True}}}]

    def run(merge_mode):
        config = _config({"strategies": entries, "merge_mode": merge_mode}, scope={"ontology_id": "o1"})
        pipeline = ConfigurableERPipeline(db=FakeDatabase(), config=config)
        return pipeline, sorted(tuple(sorted((p["doc1_key"], p["doc2_key"]))) for p in pipeline.run_blocking())

    pipeline, union = run("union")
    assert union == [("a", "b"), ("a", "c")]
    scope = {"ontology_id": {"equals": "o1"}}
    assert [b.kwargs["filters"] for b in _Recorder.built] == [
        scope, {"has_vector": {"equals": True}, **scope},
    ]
    assert [s["strategy"] for s in pipeline._blocking_strategy_stats] == ["bm25", "vector"]
    assert run("intersection")[1] == [("a", "b")]


def test_the_orchestrator_builds_the_strategies_it_could_not_before():
    orchestrator = MultiStrategyOrchestrator.from_config(FakeDatabase(), {"strategies": [
        {"type": "vector", "collection": "docs", "embedding_field": "emb", "similarity_threshold": 0.8,
         "filters": {"live": {"equals": True}}},
        {"type": "lsh", "collection": "docs", "embedding_field": "emb", "num_hash_tables": 3},
    ]})
    vector, lsh = orchestrator.strategies
    assert isinstance(vector, VectorBlockingStrategy) and isinstance(lsh, LSHBlockingStrategy)
    assert vector.embedding_field == "emb" and vector.similarity_threshold == 0.8
    assert vector.filters == {"live": {"equals": True}} and lsh.num_hash_tables == 3


@pytest.mark.integration
def test_union_and_intersection_on_a_real_database(db_connection):
    import uuid

    name = f"ms_docs_{uuid.uuid4().hex[:8]}"
    coll = db_connection.create_collection(name)
    # city pairs a0-a1 and a2-a3; postcode pairs a1-a2 and a2-a3. Scope B mirrors A.
    rows = [("0", "X", "P1"), ("1", "X", "P2"), ("2", "Y", "P2"), ("3", "Y", "P2")]
    coll.insert_many([{"_key": f"{s}{k}", "scope": s.upper(), "city": c, "postcode": p}
                      for s in ("a", "b") for k, c, p in rows])
    try:
        def run(merge_mode):
            config = ERPipelineConfig.from_dict({"entity_resolution": {
                "collection_name": name, "scope": {"scope": "A"},
                "blocking": {"merge_mode": merge_mode, "strategies": [
                    {"strategy": "exact", "fields": ["city"]},
                    {"strategy": "exact", "fields": ["postcode"]},
                ]},
            }})
            found = ConfigurableERPipeline(db=db_connection, config=config).run_blocking()
            return sorted(tuple(sorted((p["doc1_key"], p["doc2_key"]))) for p in found)

        assert run("union") == [("a0", "a1"), ("a1", "a2"), ("a1", "a3"), ("a2", "a3")]
        assert run("intersection") == [("a2", "a3")]
    finally:
        db_connection.delete_collection(name)
