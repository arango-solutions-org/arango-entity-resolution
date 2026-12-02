"""Per-relation graph evidence for ontology classes (real ArangoDB).

The shape is arango-ontoextract's (issue #7, items 1-4). Two imports of the
same ontology produce two ``Person`` classes whose parents and properties are
*different documents* with the same ``uri``. Edges are versioned: only those
with ``expired == "NEVER"`` are current. Compared by ``_id`` over an undirected
union of every edge collection, the two classes share nothing.
"""

from __future__ import annotations

import uuid

import pytest

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.similarity.graph_context import GraphContextSimilarity

pytestmark = pytest.mark.integration

LIVE = {"expired": {"equals": "NEVER"}}


@pytest.fixture
def onto(db_connection):
    s = uuid.uuid4().hex[:8]
    n = {k: f"gr_{k}_{s}" for k in ("classes", "props", "subclass_of", "has_property", "rdfs_domain",
                                    "edges", "clusters")}
    db = db_connection
    db.create_collection(n["classes"]).insert_many([
        # import 1 and import 2 of the same ontology
        {"_key": "p1", "uri": "ex:Person", "label": "Person", "status": "active"},
        {"_key": "p2", "uri": "ex:Person", "label": "Persons", "status": "active"},
        {"_key": "a1", "uri": "ex:Agent", "label": "Agent", "status": "active"},
        {"_key": "a2", "uri": "ex:Agent", "label": "Agent", "status": "active"},
        {"_key": "t1", "uri": "ex:Thing", "label": "Thing", "status": "active"},
        {"_key": "x2", "uri": "ex:Retired", "label": "Retired", "status": "deprecated"},
        {"_key": "s1", "uri": "ex:Student", "label": "Student", "status": "active"},
    ])
    db.create_collection(n["props"]).insert_many([
        {"_key": "name1", "uri": "ex:name"}, {"_key": "name2", "uri": "ex:name"},
        {"_key": "age1", "uri": "ex:age"},
    ])
    c, pr = n["classes"], n["props"]
    db.create_collection(n["subclass_of"], edge=True).insert_many([
        {"_from": f"{c}/p1", "_to": f"{c}/a1", "expired": "NEVER"},
        {"_from": f"{c}/p2", "_to": f"{c}/a2", "expired": "NEVER"},
        {"_from": f"{c}/p1", "_to": f"{c}/t1", "expired": "2026-01-01"},  # superseded version
        {"_from": f"{c}/p2", "_to": f"{c}/x2", "expired": "NEVER"},  # parent is deprecated
        {"_from": f"{c}/s1", "_to": f"{c}/p1", "expired": "NEVER"},  # p1 has a child, p2 none
    ])
    db.create_collection(n["has_property"], edge=True).insert_many([
        {"_from": f"{c}/p1", "_to": f"{pr}/name1", "expired": "NEVER"},
        {"_from": f"{c}/p1", "_to": f"{pr}/age1", "expired": "NEVER"},
        {"_from": f"{c}/p2", "_to": f"{pr}/name2", "expired": "NEVER"},
    ])
    db.create_collection(n["rdfs_domain"], edge=True).insert_many([
        {"_from": f"{pr}/name1", "_to": f"{c}/p1", "expired": "NEVER"},
        {"_from": f"{pr}/name2", "_to": f"{c}/p2", "expired": "NEVER"},
    ])
    yield n
    for name in n.values():
        if db.has_collection(name):
            db.delete_collection(name)


def _relations(n, **parents):
    return [
        {"name": "parents", "collection": n["subclass_of"], "direction": "outbound", "weight": 2,
         "edge_filters": LIVE, **parents},
        {"name": "children", "collection": n["subclass_of"], "direction": "inbound", "edge_filters": LIVE},
        {"name": "properties", "collection": n["has_property"], "direction": "outbound", "edge_filters": LIVE},
        {"name": "domain", "collection": n["rdfs_domain"], "direction": "inbound", "edge_filters": LIVE},
    ]


def _features(db, n, **kwargs):
    gc = GraphContextSimilarity(db, n["classes"], **kwargs)
    return gc.pair_features("p1", "p2", gc.batch_fetch_neighbor_sets(["p1", "p2"]))


def test_by_id_the_imports_share_nothing_and_by_uri_they_share_their_relations(db_connection, onto):
    by_id = _features(db_connection, onto, relations=_relations(onto))
    assert by_id["graph_properties"] == 0.0 and by_id["graph_domain"] == 0.0

    by_uri = _features(db_connection, onto, relations=_relations(onto), neighbor_identity="uri")
    assert by_uri["graph_domain"] == 1.0  # name1 and name2 are both ex:name
    assert by_uri["graph_properties"] == pytest.approx(1 / 2)  # {name, age} vs {name}


def test_direction_separates_parents_from_children(db_connection, onto):
    f = _features(db_connection, onto, relations=_relations(onto), neighbor_identity="uri")
    # Outbound: p1 -> Agent; p2 -> Agent and Retired. Inbound: only p1 has a child.
    assert f["graph_parents"] == pytest.approx(1 / 2)
    assert f["graph_children"] == 0.0


def test_edge_filters_drop_superseded_versions(db_connection, onto):
    unfiltered = _relations(onto, edge_filters={})
    f = _features(db_connection, onto, relations=unfiltered, neighbor_identity="uri")
    assert f["graph_parents"] == pytest.approx(1 / 3)  # {Agent, Thing} vs {Agent, Retired}


def test_vertex_filters_drop_neighbours(db_connection, onto):
    rels = _relations(onto, vertex_filters={"status": {"equals": "active"}})
    f = _features(db_connection, onto, relations=rels, neighbor_identity="uri")
    assert f["graph_parents"] == 1.0  # Retired is deprecated


def test_unknown_when_neither_record_has_a_neighbour(db_connection, onto):
    gc = GraphContextSimilarity(db_connection, onto["classes"], relations=_relations(onto),
                                neighbor_identity="uri")
    f = gc.pair_features("a1", "a2", gc.batch_fetch_neighbor_sets(["a1", "a2"]))
    assert f["graph_properties"] is None and f["graph_domain"] is None and f["graph_parents"] is None
    assert f["graph_children"] == 1.0  # p1 is a1's child; p2 is a2's: both ex:Person
    assert f["graph_context"] == 1.0  # only the known relation counts


def test_context_combines_known_relations_by_weight(db_connection, onto):
    f = _features(db_connection, onto, relations=_relations(onto), neighbor_identity="uri")
    expected = (2 * 0.5 + 1 * 0.0 + 1 * 0.5 + 1 * 1.0) / 5
    assert f["graph_context"] == pytest.approx(expected)


def test_a_missing_edge_collection_raises(db_connection, onto):
    gc = GraphContextSimilarity(db_connection, onto["classes"],
                                relations=[{"name": "gone", "collection": "no_such_edges_x"}])
    with pytest.raises(ValueError, match="no_such_edges_x"):
        gc.batch_fetch_neighbor_sets(["p1"])


def _pipeline(db, n, field_weights, **similarity):
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": n["classes"], "edge_collection": n["edges"],
        "cluster_collection": n["clusters"],
        "blocking": {"strategy": "exact", "fields": ["uri"]},
        "similarity": {"field_weights": field_weights, "threshold": 0.0,
                       "graph_context": {"neighbor_identity": "uri", "relations": _relations(n)},
                       **similarity},
    }})
    assert config.validate() == []
    return ConfigurableERPipeline(db=db, config=config)


def test_graph_relations_are_weighted_fields_in_the_pipeline(db_connection, onto):
    pipeline = _pipeline(db_connection, onto, {"label": 0.5, "graph_domain": 0.5})
    (score,) = [s for a, b, s in pipeline.run_similarity([("p1", "p2")])]
    label_only = _pipeline(db_connection, onto, {"label": 1.0}).run_similarity([("p1", "p2")])[0][2]
    assert label_only < 1.0
    assert score == pytest.approx((label_only + 1.0) / 2, abs=1e-4)


def test_an_unknown_relation_leaves_the_weighting(db_connection, onto):
    # a1/a2 have no properties: graph_properties is unknown, so the score is
    # the label alone, not dragged halfway to zero.
    pipeline = _pipeline(db_connection, onto, {"label": 0.5, "graph_properties": 0.5})
    (score,) = [s for a, b, s in pipeline.run_similarity([("a1", "a2")])]
    assert score == 1.0


def test_relation_features_join_the_fellegi_sunter_vector(db_connection, onto):
    pipeline = _pipeline(db_connection, onto, {"label": 1.0})
    names = pipeline.build_model_parameter_estimator().field_names
    assert {"graph_parents", "graph_children", "graph_properties", "graph_domain"} <= set(names)
    # The combination of those scores would count the same evidence twice.
    assert "graph_context" not in names
