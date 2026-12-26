"""Two collections resolved in one database must not touch each other's results.

The pipeline's default edge and cluster collections are one name for every
collection. Clusters are lists of bare keys, so reading another collection's
edges clustered unrelated records that shared keys, and truncating the cluster
collection deleted the other collection's clusters.
"""

from __future__ import annotations

import uuid
from urllib.parse import urlsplit

import pytest

from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline
from entity_resolution.mcp.tools.cluster import run_get_clusters
from entity_resolution.services.clustering_backends.gae_wcc import GAEWCCBackend
from entity_resolution.services.wcc_clustering_service import WCCClusteringService

LOCAL_BACKENDS = ["auto", "python_union_find", "python_dfs", "python_sparse", "aql_graph"]


@pytest.fixture
def two(db_connection):
    """customers 1-2 and products 3-4 are duplicates; products 1 and 2 are unrelated."""
    db, tag = db_connection, uuid.uuid4().hex[:8]
    names = {
        "customers": f"iso_customers_{tag}", "products": f"iso_products_{tag}",
        "edges": f"iso_edges_{tag}", "clusters": f"iso_clusters_{tag}",
    }
    db.create_collection(names["customers"]).insert_many([
        {"_key": "1", "name": "Acme Ltd", "grp": "a"}, {"_key": "2", "name": "Acme Ltd", "grp": "a"}])
    db.create_collection(names["products"]).insert_many([
        {"_key": "1", "name": "Steel bolt", "grp": "p"}, {"_key": "2", "name": "Garden hose", "grp": "q"},
        {"_key": "3", "name": "Rake", "grp": "r"}, {"_key": "4", "name": "Rake", "grp": "r"}])
    yield db, names
    for name in names.values():
        if db.has_collection(name):
            db.delete_collection(name)


def _resolve(db, names, which, backend="auto"):
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "entity_type": "generic", "collection_name": names[which],
        "edge_collection": names["edges"], "cluster_collection": names["clusters"],
        "blocking": {"strategy": "exact", "fields": ["grp"]},
        "similarity": {"threshold": 0.8, "field_weights": {"name": 1.0}},
        "clustering": {"backend": backend, "store_results": True},
    }})
    ConfigurableERPipeline(db=db, config=config).run()


def _connection(db):
    """The arguments the MCP tools take, for the database the fixture connected to."""
    url = urlsplit(db.conn._hosts[0])
    return {"host": url.hostname, "port": url.port, "username": db.conn.username,
            "password": db.conn._auth[1], "database": db.name}


def _stored(db, names):
    return sorted(sorted(c["members"]) for c in db.collection(names["clusters"]))


def _expected(names):
    return sorted([
        [f"{names['customers']}/1", f"{names['customers']}/2"],
        [f"{names['products']}/3", f"{names['products']}/4"],
    ])


@pytest.mark.parametrize("backend", LOCAL_BACKENDS)
def test_a_second_collection_neither_borrows_nor_deletes_the_firsts_clusters(two, backend):
    db, names = two
    _resolve(db, names, "customers", backend)
    _resolve(db, names, "products", backend)
    assert _stored(db, names) == _expected(names)
    # Rerunning either one replaces its own clusters and no others.
    _resolve(db, names, "customers", backend)
    assert _stored(db, names) == _expected(names)
    _resolve(db, names, "products", backend)
    assert _stored(db, names) == _expected(names)


@pytest.mark.parametrize("backend", LOCAL_BACKENDS)
def test_a_cross_collection_edge_does_not_join_two_records_of_one_collection(two, backend):
    db, names = two
    c, p = names["customers"], names["products"]
    db.create_collection(names["edges"], edge=True).insert_many([
        {"_from": f"{p}/1", "_to": f"{c}/1", "similarity": 0.9},
        {"_from": f"{c}/1", "_to": f"{p}/2", "similarity": 0.9},
        {"_from": f"{p}/3", "_to": f"{p}/4", "similarity": 0.9},
    ])
    service = WCCClusteringService(
        db, edge_collection=names["edges"], cluster_collection=names["clusters"],
        vertex_collection=p, backend=backend)
    assert [sorted(m) for m in service.cluster(store_results=False)] == [["3", "4"]]


# aql_graph is left out: it cannot traverse a "vertices" collection that does not exist.
@pytest.mark.parametrize("backend", [b for b in LOCAL_BACKENDS if b != "aql_graph"])
def test_edges_written_before_records_were_named_still_cluster(two, backend):
    """Before 3.11.0 a pipeline wrote ``vertices/<key>``; not every database is migrated."""
    db, names = two
    db.create_collection(names["edges"], edge=True).insert_many([
        {"_from": "vertices/3", "_to": "vertices/4", "similarity": 0.9},
        {"_from": f"{names['customers']}/1", "_to": f"{names['customers']}/2", "similarity": 0.9},
    ])
    service = WCCClusteringService(
        db, edge_collection=names["edges"], cluster_collection=names["clusters"],
        vertex_collection=names["products"], backend=backend)
    assert [sorted(m) for m in service.cluster(store_results=False)] == [["3", "4"]]


def test_gae_loads_a_projection_without_the_other_collections_edges(two):
    db, names = two
    _resolve(db, names, "customers")
    _resolve(db, names, "products")
    backend = GAEWCCBackend(db, names["edges"], names["products"])
    source = backend._prepare_edge_source()
    try:
        assert source != names["edges"]
        assert [e["_from"].split("/")[0] for e in db.collection(source)] == [names["products"]]
    finally:
        backend._drop_temp_edge_collection()


def test_validation_ignores_other_collections_and_rejected_pairs(two):
    db, names = two
    _resolve(db, names, "customers")
    _resolve(db, names, "products")
    p = names["products"]
    db.collection(names["edges"]).insert(
        {"_from": f"{p}/1", "_to": f"{p}/3", "similarity": 0.8, "suppressed": True})
    service = WCCClusteringService(
        db, edge_collection=names["edges"], cluster_collection=names["clusters"], vertex_collection=p)
    report = service.validate_clusters()
    assert report["issues"] == []
    assert (report["entities_checked"], report["edges_checked"]) == (2, 1)


def test_get_clusters_does_not_answer_with_another_collections_clusters(db_connection):
    """``entity_clusters`` is the shared default, so it is the name under test."""
    db, tag = db_connection, uuid.uuid4().hex[:8]
    created = not db.has_collection("entity_clusters")
    if created:
        db.create_collection("entity_clusters")
    mine, other = f"iso_mine_{tag}", f"iso_other_{tag}"
    key = db.collection("entity_clusters").insert({"members": [f"{mine}/1", f"{mine}/2"]})["_key"]
    try:
        connection = _connection(db)
        assert [c["members"] for c in run_get_clusters(**connection, collection=mine)] == [
            [f"{mine}/1", f"{mine}/2"]]
        assert run_get_clusters(**connection, collection=other) == []
    finally:
        db.collection("entity_clusters").delete(key)
        if created:
            db.delete_collection("entity_clusters")
