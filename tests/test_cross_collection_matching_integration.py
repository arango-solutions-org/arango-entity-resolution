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
