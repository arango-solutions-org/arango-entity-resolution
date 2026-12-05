import re

import pytest

from entity_resolution.services.cross_collection_matching_service import CrossCollectionMatchingService
from entity_resolution.utils.aql_builders import declared_bind_vars


class _FakeAQL:
    def __init__(self):
        self.calls = []
        self._batch_call_count = 0

    def execute(self, query, bind_vars=None, **kwargs):
        q = str(query)
        # Like ArangoDB (ERR 1552): every bind parameter must be declared. This
        # fake accepted anything, so the service failed on every real call
        # while all of these tests passed.
        for name in bind_vars or {}:
            if not re.search(rf"@{re.escape(name)}(?![A-Za-z0-9_])", q):
                raise ValueError(f"[ERR 1552] bind parameter '{name}' was not declared in the query")
        self.calls.append({"query": q, "bind_vars": dict(bind_vars or {}), "kwargs": dict(kwargs)})

        if "COLLECT WITH COUNT INTO cnt" in q:
            return [3]

        # source keys, one batch: s1..s3, then none after s3
        if "RETURN s._key" in q:
            return [] if (bind_vars or {}).get("after_key") else ["s1", "s2", "s3"]

        # match batch query: one match, for s1
        if "LET candidates" in q and "RETURN {" in q:
            self._batch_call_count += 1
            return [
                {
                    "source_key": "s1",
                    "target_key": "t1",
                    "confidence": 0.91,
                    "bm25_score": 5.0,
                    "field_scores": {"name": 0.91},
                }
            ]

        # clear inferred edges returns two OLD docs
        if "FILTER e.inferred == true" in q and "REMOVE e IN" in q:
            return [{"_key": "1"}, {"_key": "2"}]

        return []


class _FakeEdgeCollection:
    def __init__(self, should_fail: bool = False):
        self.inserted = []
        self.should_fail = should_fail

    def insert_many(self, docs, overwrite_mode=None):
        self.overwrite_mode = overwrite_mode
        if self.should_fail:
            # python-arango reports a failed document in the result list.
            return [RuntimeError("insert failed") for _ in docs]
        self.inserted.extend(list(docs))
        return [{"_key": d["_key"]} for d in docs]


class _FakeDB:
    def __init__(self, edge_collection: _FakeEdgeCollection | None = None):
        self.aql = _FakeAQL()
        self._edge = edge_collection or _FakeEdgeCollection()

    def collection(self, name: str):
        if name == "edges":
            return self._edge
        return object()

    def has_collection(self, name: str) -> bool:
        return True

    def create_collection(self, name: str, edge: bool = False):
        return self.collection(name)


def _configured_service(db: _FakeDB, search_view: str | None = None) -> CrossCollectionMatchingService:
    svc = CrossCollectionMatchingService(
        db=db,
        source_collection="source",
        target_collection="target",
        edge_collection="edges",
        search_view=search_view,
        auto_create_edge_collection=True,
    )
    svc.configure_matching(
        source_fields={"name": "company_name"},
        target_fields={"name": "legal_name"},
        field_weights={"name": 1.0},
        blocking_fields=["name"],
        custom_filters={
            "source": {"state": {"equals": "CA", "not_null": True}},
            "target": {"city": {"min_length": 2}},
        },
    )
    return svc


def test_build_count_query_includes_edge_exclusion_and_filters() -> None:
    db = _FakeDB()
    svc = _configured_service(db)
    q = svc._build_count_query()
    assert "FOR s IN @@source_collection" in q
    assert "FOR e IN @@edge_collection" in q
    assert "FILTER s.state != null" in q
    assert "FILTER s.state == @_filter_s_state_equals" in q
    assert svc._collection_bind_vars()["_filter_s_state_equals"] == "CA"


def test_bm25_path_applies_target_filters() -> None:
    db = _FakeDB()
    svc = _configured_service(db, search_view="target_view")
    q = svc._build_matching_query(top_k=1, search=True)
    assert "FOR t IN @@search_view" in q
    candidates = q[q.index("FOR t IN @@search_view"):]
    assert "FILTER LENGTH(t.city) >= @_filter_t_city_min_length" in candidates
    bind_vars = declared_bind_vars(q, svc._collection_bind_vars())
    assert bind_vars["_filter_t_city_min_length"] == 2


def test_custom_filters_honour_every_operator() -> None:
    svc = CrossCollectionMatchingService(
        db=_FakeDB(), source_collection="source", target_collection="target", edge_collection="edges",
    )
    svc.configure_matching(
        source_fields={"name": "company_name"},
        target_fields={"name": "legal_name"},
        field_weights={"name": 1.0},
        custom_filters={"source": {
            "region": {"in": ["EU", "UK"]},
            "company_name": {"max_length": 50, "contains": "Inc", "regex": "^A"},
        }},
    )
    q = svc._build_count_query()
    assert "FILTER s.region IN @_filter_s_region_in" in q
    assert "FILTER LENGTH(s.company_name) <= @_filter_s_company_name_max_length" in q
    assert "FILTER CONTAINS(s.company_name, @_filter_s_company_name_contains)" in q
    assert "FILTER REGEX_TEST(s.company_name, @_filter_s_company_name_regex)" in q
    bv = svc._collection_bind_vars()
    assert bv["_filter_s_region_in"] == ["EU", "UK"]
    assert bv["_filter_s_company_name_max_length"] == 50
    assert bv["_filter_s_company_name_contains"] == "Inc"
    assert bv["_filter_s_company_name_regex"] == "^A"


def test_custom_filters_reject_unknown_operator() -> None:
    svc = CrossCollectionMatchingService(
        db=_FakeDB(), source_collection="source", target_collection="target", edge_collection="edges",
    )
    with pytest.raises(ValueError, match="unknown filter operator"):
        svc.configure_matching(
            source_fields={"name": "company_name"},
            target_fields={"name": "legal_name"},
            field_weights={"name": 1.0},
            custom_filters={"target": {"city": {"starts_with": "S"}}},
        )


def test_build_matching_query_levenshtein_path_includes_target_filters_and_blocking() -> None:
    db = _FakeDB()
    svc = _configured_service(db, search_view=None)
    q = svc._build_matching_query(top_k=1, search=False)
    assert "FOR s IN @@source_collection" in q
    assert "FILTER s._key IN @source_keys" in q
    assert "FOR t IN @@target_collection" in q
    assert "FILTER LENGTH(t.city) >= @_filter_t_city_min_length" in q
    assert svc._collection_bind_vars()["_filter_t_city_min_length"] == 2
    assert "FILTER t.legal_name == s.company_name" in q
    assert "LEVENSHTEIN_DISTANCE" in q


def test_build_matching_query_bm25_path_uses_search_view() -> None:
    db = _FakeDB()
    svc = _configured_service(db, search_view="myview")
    q = svc._build_matching_query(top_k=3, search=True)
    assert "FOR t IN @@search_view" in q
    assert "LET bm25_score = BM25(t)" in q
    assert "LIMIT @top_k" in q
    # A rejected pair is never proposed again.
    assert "FILTER DOCUMENT(@@edge_collection, pair_key).suppressed != true" in q


def test_normalize_weights_raises_when_all_zero() -> None:
    db = _FakeDB()
    svc = CrossCollectionMatchingService(db=db, source_collection="source", target_collection="target", edge_collection="edges")
    with pytest.raises(ValueError, match="cannot all be zero"):
        svc._normalize_weights({"a": 0.0, "b": 0.0})


def test_create_edges_from_matches_inserts_edges_and_sets_inferred() -> None:
    edge = _FakeEdgeCollection()
    db = _FakeDB(edge_collection=edge)
    svc = _configured_service(db)

    created = svc._create_edges_from_matches(
        matches=[{"source_key": "s1", "target_key": "t1", "confidence": 0.91234, "field_scores": {"name": 0.9}}],
        mark_as_inferred=True,
    )
    assert created == 1
    assert len(edge.inserted) == 1
    doc = edge.inserted[0]
    assert doc["_from"] == "target/t1"
    assert doc["_to"] == "source/s1"
    assert doc["inferred"] is True
    assert doc["confidence"] == 0.9123
    assert doc["similarity"] == 0.9123
    assert doc["match_details"]["method"] == "cross_collection_matching"
    # Keyed by pair and written in update mode, so a re-run keeps verdicts.
    assert doc["_key"] == CrossCollectionMatchingService.pair_key("target/t1", "source/s1")
    assert edge.overwrite_mode == "update"


def test_create_edges_from_matches_handles_insert_failure() -> None:
    edge = _FakeEdgeCollection(should_fail=True)
    db = _FakeDB(edge_collection=edge)
    svc = _configured_service(db)

    with pytest.raises(RuntimeError, match="1 of 1 edge"):
        svc._create_edges_from_matches(
            matches=[{"source_key": "s1", "target_key": "t1", "confidence": 0.9}],
            mark_as_inferred=False,
        )


def test_a_failed_batch_is_reported_and_the_run_continues() -> None:
    edge = _FakeEdgeCollection(should_fail=True)
    db = _FakeDB(edge_collection=edge)
    svc = _configured_service(db)

    stats = svc.match_entities(threshold=0.85, batch_size=10, use_bm25=False)

    assert stats["failed_batches"] == 1
    assert "edge(s) not written" in stats["errors"][0]
    assert stats["source_records_processed"] == 3


def test_match_entities_executes_batches_and_creates_edges() -> None:
    edge = _FakeEdgeCollection()
    db = _FakeDB(edge_collection=edge)
    svc = _configured_service(db, search_view=None)

    stats = svc.match_entities(threshold=0.85, batch_size=10, limit=None, use_bm25=False, mark_as_inferred=True)
    assert stats["edges_created"] == 1
    assert stats["candidates_evaluated"] == 1
    assert stats["batches_processed"] == 1
    assert stats["source_records_processed"] == 3
    assert stats["errors"] == []
    assert len(edge.inserted) == 1

    # bind vars used for matching query execution
    match_calls = [c for c in db.aql.calls if c["bind_vars"].get("threshold") == 0.85]
    assert match_calls


def test_clear_inferred_edges_returns_removed_count_and_builds_query() -> None:
    db = _FakeDB()
    svc = _configured_service(db)

    removed = svc.clear_inferred_edges(older_than="2020-01-01T00:00:00")
    assert removed == 2
    last_call = db.aql.calls[-1]
    last = last_call["query"]
    assert "FILTER e.inferred == true" in last
    # older_than must be passed as a bind variable, not interpolated into the
    # query string (AQL injection prevention).
    assert "FILTER e.created_at < @older_than" in last
    assert '"2020-01-01T00:00:00"' not in last
    assert last_call["bind_vars"].get("older_than") == "2020-01-01T00:00:00"



def test_one_collection_is_warned_about_unless_the_filters_are_disjoint():
    """Issue #7: within one collection a record can be matched to itself,
    unless the source and target filters cannot both hold."""
    import warnings as _w

    from test_wiring_conformance import FakeDatabase

    from entity_resolution.services.cross_collection_matching_service import CrossCollectionMatchingService

    fields = dict(source_fields={"name": "name"}, target_fields={"name": "name"}, field_weights={"name": 1.0})
    same = CrossCollectionMatchingService(FakeDatabase(), source_collection="c", target_collection="c", edge_collection="e")
    with pytest.warns(UserWarning, match="as both source and target"):
        same.configure_matching(**fields)
    with pytest.warns(UserWarning, match="as both source and target"):
        same.configure_matching(**fields, custom_filters={"source": {"kind": {"equals": "a"}},
                                                          "target": {"kind": {"equals": "a"}}})
    with _w.catch_warnings():
        _w.simplefilter("error", UserWarning)
        same.configure_matching(**fields, custom_filters={"source": {"kind": {"equals": "local"}},
                                                          "target": {"kind": {"equals": "domain"}}})
        two = CrossCollectionMatchingService(FakeDatabase(), source_collection="a", target_collection="b", edge_collection="e")
        two.configure_matching(**fields)
