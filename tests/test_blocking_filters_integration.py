"""Blocking filters keep every candidate pair inside the filter (real ArangoDB).

The data puts identical records in two scopes, as a shared collection does when
many ontologies live in it. A scope filter must yield only pairs whose *both*
records are in scope. Vector and BM25 used to filter the source record only,
so an in-scope record could pair with its twin in the other scope; each test
first shows that the unfiltered run does cross scopes, so it can tell.

The vector case needs a server started with ``--vector-index`` and skips
otherwise.
"""

from __future__ import annotations

import time
import uuid

import pytest

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.strategies import (
    BM25BlockingStrategy,
    CollectBlockingStrategy,
    LSHBlockingStrategy,
    VectorBlockingStrategy,
)

pytestmark = pytest.mark.integration

SCOPE = {"scope": {"equals": "A"}, "expired": {"in": ["NEVER"]}}


@pytest.fixture
def records(db_connection):
    name = f"bf_docs_{uuid.uuid4().hex[:8]}"
    coll = db_connection.create_collection(name)
    docs = []
    for scope, n in (("A", 6), ("B", 6)):
        for i in range(n):
            docs.append({
                "_key": f"{scope.lower()}{i}", "scope": scope, "expired": "NEVER",
                "label": "Ontology Class Person Record",
                # Near-identical vectors across scopes: nearest neighbours cross them.
                "embedding_vector": [1.0, 0.5 + 0.001 * i, 0.25],
            })
    docs.append({"_key": "a_old", "scope": "A", "expired": "2026-01-01",
                 "label": "Ontology Class Person Record", "embedding_vector": [1.0, 0.5, 0.25]})
    coll.insert_many(docs)
    yield name
    for view in db_connection.views():
        if view["name"].startswith(name):
            db_connection.delete_view(view["name"])
    db_connection.delete_collection(name)


def _in_scope(key: str) -> bool:
    return key.startswith("a") and key != "a_old"


def _assert_scoped(pairs):
    assert pairs, "the filtered run should still find in-scope pairs"
    crossing = [p for p in pairs if not (_in_scope(p["doc1_key"]) and _in_scope(p["doc2_key"]))]
    assert not crossing, f"pairs outside the filter: {crossing[:5]}"


def _crosses(pairs) -> bool:
    return any(not (_in_scope(p["doc1_key"]) and _in_scope(p["doc2_key"])) for p in pairs)


def test_exact_blocking(db_connection, records):
    kwargs = dict(db=db_connection, collection=records, blocking_fields=["label"], max_block_size=50)
    assert _crosses(CollectBlockingStrategy(**kwargs).generate_candidates())
    _assert_scoped(CollectBlockingStrategy(**kwargs, filters=SCOPE).generate_candidates())


def test_exact_blocking_through_pipeline_config(db_connection, records):
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": records,
        "blocking": {"strategy": "exact", "fields": [{"field": "label"}], "max_block_size": 50,
                     "filters": SCOPE},
    }})
    _assert_scoped(ConfigurableERPipeline(db=db_connection, config=config).run_blocking())


def _bm25_view(db, collection):
    view = f"{collection}_search"
    db.create_arangosearch_view(view, properties={
        "commitIntervalMsec": 100,
        "links": {collection: {"fields": {"label": {"analyzers": ["text_en"]}}}},
    })
    deadline = time.time() + 15
    while time.time() < deadline:  # the view indexes asynchronously
        found = list(db.aql.execute(
            "FOR d IN @@v SEARCH ANALYZER(d.label IN TOKENS('person', 'text_en'), 'text_en') "
            "COLLECT WITH COUNT INTO n RETURN n", bind_vars={"@v": view}))
        if found and found[0] >= 13:
            return view
        time.sleep(0.2)
    raise AssertionError("ArangoSearch view never indexed the records")


def test_bm25_blocking(db_connection, records):
    view = _bm25_view(db_connection, records)
    kwargs = dict(db=db_connection, collection=records, search_view=view, search_field="label",
                  limit_per_entity=20, bm25_threshold=0.001)
    assert _crosses(BM25BlockingStrategy(**kwargs).generate_candidates())
    _assert_scoped(BM25BlockingStrategy(**kwargs, filters=SCOPE).generate_candidates())


def test_lsh_blocking(db_connection, records):
    kwargs = dict(db=db_connection, collection=records, embedding_field="embedding_vector",
                  num_hash_tables=4, num_hyperplanes=2, random_seed=7)
    assert _crosses(LSHBlockingStrategy(**kwargs).generate_candidates())
    _assert_scoped(LSHBlockingStrategy(**kwargs, filters=SCOPE).generate_candidates())


def test_vector_blocking(db_connection, records):
    coll = db_connection.collection(records)
    try:
        coll.add_index({"type": "vector", "fields": ["embedding_vector"],
                        "params": {"metric": "cosine", "dimension": 3, "nLists": 1}})
    except Exception as exc:  # server not started with --vector-index
        pytest.skip(f"native vector index unavailable: {exc}")
    kwargs = dict(db=db_connection, collection=records, embedding_field="embedding_vector",
                  similarity_threshold=0.5, limit_per_entity=20)
    assert _crosses(VectorBlockingStrategy(**kwargs).generate_candidates())
    _assert_scoped(VectorBlockingStrategy(**kwargs, filters=SCOPE).generate_candidates())
