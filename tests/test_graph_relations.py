"""Graph relations and graph features as weighted fields (issue #7, items 1-4).

Real-database behaviour is in ``test_graph_relations_integration.py``; these
pin the validation, the pair arithmetic, and the agreement between what the
config says the context produces and what the service produces.
"""

from __future__ import annotations

import inspect

import pytest
from test_wiring_conformance import FakeDatabase

from entity_resolution.config.er_config import ERPipelineConfig, GraphContextConfig
from entity_resolution.services.batch_similarity_service import BatchSimilarityService
from entity_resolution.similarity.graph_context import GraphContextSimilarity, normalize_relations

REL = [{"name": "parents", "collection": "subclass_of", "direction": "outbound", "weight": 2},
       {"name": "props", "collection": "has_property"}]


def _svc(**kw):
    return GraphContextSimilarity(db=None, vertex_collection="C", relations=REL, **kw)


def _cache(a, b):
    return {"a": {(r, i, f"X/{i}") for r, i in a}, "b": {(r, i, f"X/{i}") for r, i in b}}


def test_relation_scores_unknown_zero_and_combined():
    f = _svc(features=[]).pair_features("a", "b", _cache(
        [("parents", "u1"), ("parents", "u2")], [("parents", "u1")]))
    assert f == {"graph_parents": 0.5, "graph_props": None, "graph_context": 0.5}
    one_sided = _svc(features=[]).pair_features("a", "b", _cache([("props", "p")], []))
    assert one_sided["graph_props"] == 0.0 and one_sided["graph_parents"] is None


def test_context_weights_relations():
    f = _svc(features=[]).pair_features("a", "b", _cache(
        [("parents", "u1"), ("props", "p1")], [("parents", "u1"), ("props", "p2")]))
    assert f["graph_context"] == pytest.approx((2 * 1.0 + 1 * 0.0) / 3)


def test_union_features_read_identities_and_paths_read_ids():
    svc = _svc(features=["neighbor_jaccard", "path_within_k"], neighbor_identity="uri")
    cache = {"a": {("parents", "ex:Agent", "C/9")}, "b": {("parents", "ex:Agent", "C/8")}}
    f = svc.pair_features("a", "b", cache)
    assert f["graph_neighbor_jaccard"] == 1.0  # same uri
    assert f["graph_path_within_k"] == 0.0  # different documents: no path


@pytest.mark.parametrize("relations, message", [
    ([{"collection": "e", "direction": "up"}], "direction must be one of"),
    ([{"collection": "e", "weight": 0}], "weight must be a positive number"),
    ([{"collection": "e", "edge_filters": {"x": {"eq": 1}}}], "unknown filter operator"),
    ([{"collection": "e", "vertex_filters": {"x": "y"}}], "must be a mapping"),
    ([{"collection": "e", "neighbor_identity": "bad name"}], "Invalid field name"),
    ([{"name": "p", "collection": "e"}, {"name": "p", "collection": "f"}], "used twice"),
    ([{"name": "context", "collection": "e"}], "built-in graph feature"),
    ([{"name": "bad-name", "collection": "e"}], "letters, digits and underscores"),
    ([{"collection": "e", "direction": "outbound", "hops": 2}], "unknown keys ['hops']"),
    ([{"name": "x"}], "needs a collection"),
])
def test_a_relation_that_cannot_be_honoured_is_rejected(relations, message):
    with pytest.raises(ValueError, match=message.replace("[", r"\[").replace("]", r"\]")):
        normalize_relations((), relations)
    errors = GraphContextConfig(relations=relations).validate()
    assert any(message in e for e in errors), errors


def test_max_hops_beyond_two_is_rejected_not_silently_shortened():
    assert any("max_hops must be 1 or 2" in e for e in GraphContextConfig(edge_collections=["e"], max_hops=3).validate())
    with pytest.raises(ValueError, match="max_hops"):
        GraphContextSimilarity(db=None, vertex_collection="C", edge_collections=["e"], max_hops=3)


def test_config_and_service_agree_on_the_features_produced():
    config = GraphContextConfig(edge_collections=["worksAt"], relations=REL, neighbor_identity="uri")
    service = GraphContextSimilarity(None, "C", config.edge_collections, features=config.features,
                                     relations=config.relations, neighbor_identity=config.neighbor_identity)
    assert config.feature_field_names() == service.feature_field_names()
    assert "graph_worksAt" not in config.feature_field_names()  # shorthand feeds union features only
    again = GraphContextConfig.from_dict(config.to_dict())
    assert again.relations == REL and again.neighbor_identity == "uri"


def test_the_pipeline_builds_the_context_with_relations_and_identity():
    params = inspect.signature(GraphContextSimilarity.__init__).parameters
    assert {"relations", "neighbor_identity"} <= set(params)
    from entity_resolution import ConfigurableERPipeline

    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "C", "blocking": {"strategy": "exact", "fields": ["uri"]},
        "similarity": {"field_weights": {"label": 1}, "graph_context": {
            "relations": REL, "neighbor_identity": "uri"}}}})
    gc = ConfigurableERPipeline(db=FakeDatabase(), config=config)._build_graph_context()
    assert [r["name"] for r in gc.scored_relations] == ["parents", "props"]
    assert gc.neighbor_identity == "uri"


def test_weighting_a_feature_the_context_does_not_produce_is_reported():
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "C", "blocking": {"strategy": "exact", "fields": ["uri"]},
        "similarity": {"field_weights": {"label": 1, "graph_parnets": 1},
                       "graph_context": {"relations": REL}}}})
    assert any("graph_parnets" in e for e in config.validate())


class _RoutingDB:
    """The database wire only: documents for the record fetch, edges for the
    relation fetch. Everything above it is the real service and context."""

    def __init__(self, docs, edges):
        self.docs, self.edges, self.executed = docs, edges, []
        self.aql = self

    def has_collection(self, name):
        return True

    def execute(self, query, bind_vars=None, **kwargs):
        self.executed.append(query)
        if "FOR e IN @@edges" in query:
            vids = set(bind_vars["vids"])
            return [[e["_from"], e["_to"], e["uri"]] for e in self.edges if e["_from"] in vids]
        return [d for d in self.docs if d["_key"] in bind_vars["keys"]]


def test_weighted_scoring_includes_known_graph_scores_and_skips_unknown():
    docs = [{"_key": "a", "label": "ACME"}, {"_key": "b", "label": "ACME"},
            {"_key": "u", "label": "ACME"}]
    edges = [{"_from": "C/a", "_to": "C/pa", "uri": "ex:Agent"},
             {"_from": "C/b", "_to": "C/pb", "uri": "ex:Agent"}]  # u has no parent
    db = _RoutingDB(docs, edges)
    graph = GraphContextSimilarity(db, "C", features=[], neighbor_identity="uri",
                                   relations=[{"name": "parents", "collection": "subclass_of",
                                               "direction": "outbound"}])
    service = BatchSimilarityService(db, "C", {"label": 1.0, "graph_parents": 3.0}, graph_context=graph)
    scores = {(a, b): s for a, b, s in service.compute_similarities([("a", "b"), ("u", "b")], threshold=0.0)}
    # u-b: only b has a parent, so the relation is observed and scores 0.
    assert scores == {("a", "b"): 1.0, ("u", "b"): 0.25}
    record_fetch = [q for q in db.executed if "@@edges" not in q]
    assert "graph_parents" not in record_fetch[0]  # not fetched as an attribute

    docs[1]["label"] = "ZZZZ"
    by_pair = {(a, b): s for a, b, s in service.compute_similarities([("a", "b"), ("u", "b")], threshold=0.0)}
    assert by_pair[("a", "b")] == pytest.approx(3 / 4)  # (1*0 + 3*1) / 4
    # u-b: u has no parent, b has one, so the relation is observed and scores 0.
    assert by_pair[("u", "b")] == 0.0


def test_a_relation_neither_record_has_is_left_out_of_the_weighting():
    docs = [{"_key": "a", "label": "ACME"}, {"_key": "b", "label": "ACMF"}]
    db = _RoutingDB(docs, [])
    graph = GraphContextSimilarity(db, "C", features=[], relations=[
        {"name": "parents", "collection": "subclass_of", "direction": "outbound"}])
    service = BatchSimilarityService(db, "C", {"label": 1.0, "graph_parents": 3.0}, graph_context=graph)
    label_only = BatchSimilarityService(db, "C", {"label": 1.0})
    ((_, _, with_graph),) = service.compute_similarities([("a", "b")], threshold=0.0)
    ((_, _, alone),) = label_only.compute_similarities([("a", "b")], threshold=0.0)
    assert with_graph == alone < 1.0


def test_an_empty_feature_list_means_relations_only():
    """`features: []` used to fall back to the three union features."""
    relations_only = GraphContextConfig.from_dict({"relations": REL, "features": []})
    assert relations_only.enabled and relations_only.validate() == []
    assert relations_only.feature_field_names() == ["graph_parents", "graph_props", "graph_context"]
    defaults = GraphContextConfig.from_dict({"edge_collections": ["e"]})
    assert defaults.feature_field_names() == [
        "graph_shared_neighbor_count", "graph_neighbor_jaccard", "graph_path_within_k"]
    assert not GraphContextConfig.from_dict({"edge_collections": ["e"], "features": []}).enabled


def test_the_combined_context_does_not_double_count_under_fellegi_sunter():
    """graph_context is a function of the relation scores already in the vector."""
    from entity_resolution import ConfigurableERPipeline

    def vector(field_weights):
        config = ERPipelineConfig.from_dict({"entity_resolution": {
            "collection_name": "C", "blocking": {"strategy": "exact", "fields": ["uri"]},
            "similarity": {"field_weights": field_weights,
                           "graph_context": {"relations": REL, "features": []}}}})
        return ConfigurableERPipeline(db=FakeDatabase(), config=config).build_model_parameter_estimator().field_names

    assert vector({"label": 1.0}) == ["label", "graph_parents", "graph_props"]
    assert vector({"label": 1.0, "graph_context": 1.0}) == ["label", "graph_context", "graph_parents", "graph_props"]
