"""Parallel edge writes against a real ArangoDB: what a fake cannot vouch for."""

from __future__ import annotations

import uuid

import pytest

from entity_resolution.services.address_er_service import AddressERService
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService

pytestmark = pytest.mark.integration


@pytest.fixture
def edge_name(db_connection):
    name = f"edge_writer_{uuid.uuid4().hex[:8]}"
    db_connection.create_collection(name, edge=True)
    yield name
    db_connection.delete_collection(name)


def _service(db, name):
    return SimilarityEdgeService(db, name, "v", batch_size=100, max_workers=4)


def test_parallel_batches_store_every_edge_once_and_a_rerun_adds_none(db_connection, edge_name):
    matches = [(f"a{i}", f"b{i}", 0.9) for i in range(3000)]
    service = _service(db_connection, edge_name)
    for _ in range(2):
        assert service.create_edges(matches) == 3000
        assert db_connection.collection(edge_name).count() == 3000


def test_a_pair_in_many_batches_keeps_its_last_score_without_conflicts(db_connection, edge_name):
    """Every batch updates the same pair, so running any two together would conflict."""
    matches = []
    for i in range(20):
        matches += [("same", "pair", i / 100)] + [(f"a{i}_{j}", "b", 0.5) for j in range(99)]
    service = _service(db_connection, edge_name)
    assert service.create_edges(matches, update_existing=True) == len(matches)
    edge = db_connection.collection(edge_name).get(service.edge_key("v/same", "v/pair"))
    assert edge["similarity"] == 0.19


def test_edges_written_in_a_transaction_commit_together(db_connection, edge_name):
    transaction = db_connection.begin_transaction(write=[edge_name])
    collection = transaction.collection(edge_name)
    service = _service(db_connection, edge_name)
    service.edge_collection = collection
    assert service.create_edges([(f"a{i}", "b", 0.9) for i in range(1000)]) == 1000
    assert db_connection.collection(edge_name).count() == 0
    transaction.commit_transaction()
    assert db_connection.collection(edge_name).count() == 1000


def test_address_edges_are_all_written(db_connection, edge_name):
    service = AddressERService(db_connection, edge_collection=edge_name,
                               config={"edge_batch_size": 50, "edge_write_workers": 4})
    blocks = {f"k{b}": [f"addresses/{b}_{i}" for i in range(10)] for b in range(20)}
    assert service._create_edges(blocks) == 900
    assert db_connection.collection(edge_name).count() == 900
