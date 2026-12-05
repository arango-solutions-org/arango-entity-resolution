"""CrossCollectionMatchingService against a real ArangoDB.

Through 3.10.2 every ``match_entities()`` call failed on its first query with
ERR 1552: the service passed one shared bind-variable dict, including
``@target_collection``, to queries that do not declare it. The unit tests used a
fake that accepted any parameter, so none of them noticed.
"""

from __future__ import annotations

import uuid

import pytest

from entity_resolution.services.cross_collection_matching_service import CrossCollectionMatchingService

pytestmark = pytest.mark.integration


@pytest.fixture
def collections(db_connection):
    s = uuid.uuid4().hex[:8]
    n = {"source": f"ccm_reg_{s}", "target": f"ccm_co_{s}", "edges": f"ccm_has_{s}"}
    db_connection.create_collection(n["source"]).insert_many(
        [{"_key": "r1", "name": "Acme Corporation"}, {"_key": "r2", "name": "Zenith"}])
    db_connection.create_collection(n["target"]).insert_many([{"_key": "c1", "name": "Acme Corporation"}])
    yield n
    for name in n.values():
        if db_connection.has_collection(name):
            db_connection.delete_collection(name)


def _service(db, n):
    svc = CrossCollectionMatchingService(db=db, source_collection=n["source"],
                                         target_collection=n["target"], edge_collection=n["edges"])
    svc.configure_matching(source_fields={"name": "name"}, target_fields={"name": "name"},
                           field_weights={"name": 1.0},
                           custom_filters={"source": {"name": {"not_null": True}},
                                           "target": {"name": {"min_length": 2}}})
    return svc


def test_match_entities_runs_and_links_the_matching_pair(db_connection, collections):
    out = _service(db_connection, collections).match_entities(threshold=0.5, use_bm25=False)
    edges = [(e["_from"], e["_to"]) for e in db_connection.collection(collections["edges"]).all()]
    assert out["edges_created"] == 1
    assert edges == [(f"{collections['target']}/c1", f"{collections['source']}/r1")]


def test_clearing_inferred_edges_runs(db_connection, collections):
    svc = _service(db_connection, collections)
    svc.match_entities(threshold=0.5, use_bm25=False)
    svc.clear_inferred_edges()
    assert db_connection.collection(collections["edges"]).count() == 0


# ---------------------------------------------------------------------------
# 3.14: batches by key, pair-keyed edges, verdicts, top_k, scorer, one collection
# ---------------------------------------------------------------------------


@pytest.fixture
def names(db_connection):
    """Unique collection names; dropped after the test."""
    s = uuid.uuid4().hex[:8]
    n = {"source": f"ccm_src_{s}", "target": f"ccm_tgt_{s}", "edges": f"ccm_edg_{s}",
         "one": f"ccm_one_{s}", "view": f"ccm_view_{s}"}
    yield n
    db_connection.delete_view(n["view"], ignore_missing=True)
    for key in ("source", "target", "edges", "one"):
        if db_connection.has_collection(n[key]):
            db_connection.delete_collection(n[key])


def _seed(db, n, sources, targets):
    db.create_collection(n["source"]).insert_many([{"_key": k, "name": v} for k, v in sources])
    db.create_collection(n["target"]).insert_many([{"_key": k, "name": v} for k, v in targets])


def _matcher(db, n, **configure):
    svc = CrossCollectionMatchingService(db=db, source_collection=n["source"],
                                         target_collection=n["target"], edge_collection=n["edges"])
    svc.configure_matching(source_fields={"name": "name"}, target_fields={"name": "name"},
                           field_weights={"name": 1.0}, **configure)
    return svc


def _pairs(db, n):
    return sorted((e["_to"].split("/")[1], e["_from"].split("/")[1])
                  for e in db.collection(n["edges"]).all())


def test_every_source_is_visited_when_a_batch_has_no_match(db_connection, names):
    """Through 3.13 a batch with no match ended the run, and the offset paged
    over a set the run's own edges shrank, so later sources were never seen."""
    _seed(db_connection, names,
          sources=[("s1", "Acme"), ("s2", "Beta"), ("s3", "Qqqqqq"), ("s4", "Wwwwww"),
                   ("s5", "Gamma"), ("s6", "Delta")],
          targets=[("t1", "Acme"), ("t2", "Beta"), ("t5", "Gamma"), ("t6", "Delta")])

    stats = _matcher(db_connection, names).match_entities(threshold=0.9, batch_size=2, use_bm25=False)

    assert _pairs(db_connection, names) == [("s1", "t1"), ("s2", "t2"), ("s5", "t5"), ("s6", "t6")]
    assert stats["source_records_processed"] == 6
    assert stats["batches_processed"] == 3
    assert stats["errors"] == []


def test_edges_written_by_other_code_do_not_skip_a_source(db_connection, names):
    _seed(db_connection, names, sources=[("s1", "Acme")], targets=[("t1", "Acme")])
    db_connection.create_collection(names["edges"], edge=True).insert(
        {"_from": f"{names['target']}/t1", "_to": f"{names['source']}/s1", "kind": "curated"})

    _matcher(db_connection, names).match_entities(threshold=0.9, use_bm25=False)

    methods = sorted(str((e.get("match_details") or {}).get("method"))
                     for e in db_connection.collection(names["edges"]).all())
    assert methods == ["None", "cross_collection_matching"]


def test_a_rerun_updates_pairs_and_a_rejected_pair_is_not_proposed_again(db_connection, names):
    _seed(db_connection, names, sources=[("s1", "Acme Corporation")],
          targets=[("t1", "Acme Corporation"), ("t2", "Acme Corporations")])
    svc = _matcher(db_connection, names)
    svc.match_entities(threshold=0.8, use_bm25=False)
    (edge,) = list(db_connection.collection(names["edges"]).all())
    assert edge["_key"] == CrossCollectionMatchingService.pair_key(edge["_from"], edge["_to"])
    assert edge["_from"].endswith("/t1")
    db_connection.collection(names["edges"]).update({"_key": edge["_key"], "suppressed": True})

    svc.match_entities(threshold=0.8, use_bm25=False, skip_matched=False)

    edges = {e["_from"].split("/")[1]: e for e in db_connection.collection(names["edges"]).all()}
    assert set(edges) == {"t1", "t2"}  # one edge per pair, no duplicate of t1
    assert edges["t1"]["suppressed"] is True  # the verdict is kept
    assert edges["t2"]["confidence"] < 1.0  # the next best target was proposed


def test_top_k_keeps_the_best_matches_best_first(db_connection, names):
    _seed(db_connection, names, sources=[("s1", "Acme Corporation")],
          targets=[("t1", "Acme Corporation"), ("t2", "Acme Corporations"), ("t3", "Acme Co")])

    _matcher(db_connection, names).match_entities(threshold=0.5, use_bm25=False, top_k=2)

    scores = sorted(((e["confidence"], e["_from"].split("/")[1])
                     for e in db_connection.collection(names["edges"]).all()), reverse=True)
    assert [t for _, t in scores] == ["t1", "t2"]


def test_field_algorithms_score_with_weighted_field_similarity(db_connection, names):
    from entity_resolution import WeightedFieldSimilarity

    _seed(db_connection, names, sources=[("s1", "Hostel")], targets=[("t1", "Hotel")])
    svc = _matcher(db_connection, names, field_algorithms={"name": "jaro_winkler"})

    stats = svc.match_entities(threshold=0.5, use_bm25=False)

    (edge,) = list(db_connection.collection(names["edges"]).all())
    expected = WeightedFieldSimilarity({"name": 1.0}).compute({"name": "Hostel"}, {"name": "Hotel"})
    assert edge["confidence"] == pytest.approx(expected, abs=1e-4)
    assert stats["scoring"] == "weighted_field_similarity"


def test_two_slices_of_one_collection_match_across_never_to_themselves(db_connection, names):
    """arango-ontoextract #7: a local and a domain ontology in one collection."""
    import time as _time
    import warnings as _w

    one = db_connection.create_collection(names["one"])
    one.insert_many([
        {"_key": "l1", "name": "Customer Account", "tier": "local"},
        {"_key": "l2", "name": "Shipment Notice", "tier": "local"},
        {"_key": "d1", "name": "Customer Account", "tier": "domain"},
        {"_key": "d2", "name": "Purchase Order", "tier": "domain"},
    ])
    db_connection.create_arangosearch_view(
        names["view"], properties={"links": {names["one"]: {"fields": {"name": {"analyzers": ["text_en"]}}}}})
    for _ in range(50):
        if list(db_connection.aql.execute(
                f"FOR d IN {names['view']} SEARCH ANALYZER(d.name == 'account', 'text_en') LIMIT 1 RETURN 1")):
            break
        _time.sleep(0.2)

    svc = CrossCollectionMatchingService(db=db_connection, source_collection=names["one"],
                                         target_collection=names["one"], edge_collection=names["edges"],
                                         search_view=names["view"])
    with _w.catch_warnings():
        _w.simplefilter("error", UserWarning)
        svc.configure_matching(
            source_fields={"name": "name"}, target_fields={"name": "name"}, field_weights={"name": 1.0},
            search_fields=["name"], field_algorithms={"name": "jaro_winkler"},
            custom_filters={"source": {"tier": {"equals": "local"}}, "target": {"tier": {"equals": "domain"}}})

    stats = svc.match_entities(threshold=0.8, top_k=3)

    assert stats["search"] == "bm25" and stats["errors"] == []
    assert _pairs(db_connection, {"edges": names["edges"]}) == [("l1", "d1")]


def test_one_collection_without_filters_never_matches_a_record_to_itself(db_connection, names):
    db_connection.create_collection(names["one"]).insert_many(
        [{"_key": "a", "name": "Acme Corporation"}, {"_key": "b", "name": "Acme Corporations"}])
    svc = CrossCollectionMatchingService(db=db_connection, source_collection=names["one"],
                                         target_collection=names["one"], edge_collection=names["edges"])
    with pytest.warns(UserWarning, match="as both source and target"):
        svc.configure_matching(source_fields={"name": "name"}, target_fields={"name": "name"},
                               field_weights={"name": 1.0})

    svc.match_entities(threshold=0.8, use_bm25=False, skip_matched=False)

    edges = list(db_connection.collection(names["edges"]).all())
    assert all(e["_from"] != e["_to"] for e in edges)
    # a->b and b->a are one pair: one edge.
    assert len(edges) == 1


@pytest.mark.parametrize("algorithms", [None, {"name": "jaro_winkler"}], ids=["aql", "python"])
def test_every_source_gets_candidates_through_an_mdi_prefixed_index(db_connection, names, algorithms):
    """ArangoDB 3.12.12: a correlated subquery reading through an mdi-prefixed
    index returns rows only on its first iteration. Unblocked matching read
    the targets inside the per-source subquery, so only the first source was
    ever compared. The targets are now read once, before the source loop."""
    import time as _time

    from arango.request import Request

    one = db_connection.create_collection(names["one"])
    response = db_connection._conn.send_request(Request(
        method="post", endpoint=f"/_api/index?collection={names['one']}",
        data={"type": "mdi-prefixed", "fields": ["created", "expired"], "fieldValueTypes": "double",
              "prefixFields": ["tier"], "sparse": False}))
    if response.status_code not in (200, 201):
        pytest.skip("server has no mdi-prefixed index")
    never = 9223372036854775807
    one.insert_many([
        {"_key": k, "name": v, "tier": t, "created": _time.time(), "expired": never}
        for k, v, t in [("a1", "Customer", "local"), ("a2", "Invoice", "local"), ("a3", "Shipment", "local"),
                        ("b1", "Customer", "domain"), ("b2", "Invoice", "domain"), ("b3", "Shipment", "domain")]
    ])
    svc = CrossCollectionMatchingService(db=db_connection, source_collection=names["one"],
                                         target_collection=names["one"], edge_collection=names["edges"])
    svc.configure_matching(
        source_fields={"name": "name"}, target_fields={"name": "name"}, field_weights={"name": 1.0},
        field_algorithms=algorithms,
        custom_filters={"source": {"tier": {"equals": "local"}, "expired": {"equals": never}},
                        "target": {"tier": {"equals": "domain"}, "expired": {"equals": never}}})

    svc.match_entities(threshold=0.99, use_bm25=False, top_k=3)

    assert _pairs(db_connection, {"edges": names["edges"]}) == [("a1", "b1"), ("a2", "b2"), ("a3", "b3")]
