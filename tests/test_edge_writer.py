"""The parallel edge writer and the two services that write through it.

``ServerCollection`` stands in for the database wire. It behaves like the server where
it matters here: a write that meets a ``_key`` another request is writing at that moment
is refused with a write-write conflict, returned in the result list as python-arango does.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List

import pytest
from test_wiring_conformance import FakeCollection, FakeDatabase

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.core.address_pipeline import AddressERPipeline
from entity_resolution.services.address_er_service import AddressERService
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService
from entity_resolution.utils.constants import DEFAULT_EDGE_BATCH_SIZE, DEFAULT_EDGE_WRITE_WORKERS
from entity_resolution.utils.edge_writer import write_edges


class ServerCollection(FakeCollection):
    def __init__(self, name="e", context="default", delay=0.0, fail_batches_with=None):
        super().__init__(name)
        self.context = context
        self.delay = delay
        self.fail_batches_with = fail_batches_with
        self.stored: Dict[str, Dict[str, Any]] = {}
        self.batch_sizes: List[int] = []
        self.running = 0
        self.most_running = 0
        self._writing: set = set()
        self._lock = threading.Lock()

    def truncate(self):
        self.stored.clear()

    def insert_many(self, documents, overwrite_mode=None):
        if self.fail_batches_with and any(d["_key"] == self.fail_batches_with for d in documents):
            raise ConnectionError("connection reset")
        with self._lock:
            self.batch_sizes.append(len(documents))
            self.running += 1
            self.most_running = max(self.most_running, self.running)
            busy = set(self._writing)
            self._writing |= {d["_key"] for d in documents}
        time.sleep(self.delay)
        results = []
        with self._lock:
            for doc in documents:
                key = doc["_key"]
                if key in busy:
                    results.append(RuntimeError("[ERR 1200] write-write conflict"))
                    continue
                if key not in self.stored or overwrite_mode == "update":
                    self.stored[key] = {**self.stored.get(key, {}), **doc}
                results.append({"_key": key})
            self._writing -= {d["_key"] for d in documents}
            self.running -= 1
        return results


class ServerDatabase(FakeDatabase):
    def __init__(self, edges: ServerCollection, results=None):
        super().__init__(results)
        self.edges = edges

    def collection(self, name):
        return self.edges


def _edges(n, **attributes):
    return [{"_key": str(i), "_from": f"v/{i}", "_to": "v/x", **attributes} for i in range(n)]


def test_batches_run_in_parallel_up_to_the_limit():
    collection = ServerCollection(delay=0.02)
    result = write_edges(collection, _edges(100), batch_size=10, max_workers=3)
    assert (result.written, result.failed, result.batches) == (100, 0, 10)
    assert len(collection.stored) == 100
    assert collection.most_running == 3


@pytest.mark.parametrize("mode, kept", [("ignore", 0), ("update", 7)])
def test_a_pair_repeated_across_batches_ends_as_in_a_sequential_write(mode, kept):
    """Batches that share a key must not overlap: the server refuses one of them."""
    collection = ServerCollection(delay=0.01)
    edges = [{"_key": "same" if i % 2 else f"k{i}", "round": i // 2} for i in range(16)]
    result = write_edges(collection, edges, batch_size=2, max_workers=4, overwrite_mode=mode)
    assert (result.written, result.failed) == (16, 0)
    assert collection.stored["same"]["round"] == kept


def test_a_failed_batch_and_a_refused_edge_are_counted_and_the_rest_written(caplog):
    collection = ServerCollection(fail_batches_with="3")
    collection._writing.add("9")  # another client is writing this edge
    result = write_edges(collection, _edges(12), batch_size=2, max_workers=4)
    assert (result.written, result.failed, result.batches) == (9, 3, 5)
    assert set(collection.stored) == {str(i) for i in range(12)} - {"2", "3", "9"}
    assert "connection reset" in caplog.text
    assert "1 of 2 edge(s) not written: [ERR 1200]" in caplog.text


@pytest.mark.parametrize("context", ["transaction", "async", "batch"])
def test_a_transaction_or_job_context_gets_one_request_at_a_time(context):
    collection = ServerCollection(context=context, delay=0.005)
    write_edges(collection, _edges(20), batch_size=2, max_workers=4)
    assert collection.most_running == 1
    assert len(collection.stored) == 20


def test_edges_are_read_as_they_are_written():
    """A generator of millions of edges must not be read into memory first."""
    collection = ServerCollection(delay=0.002)
    ahead = []

    def edges():
        for i, edge in enumerate(_edges(200)):
            ahead.append(i - len(collection.stored))
            yield edge

    write_edges(collection, edges(), batch_size=5, max_workers=2)
    assert max(ahead) <= 5 * (2 + 2)


@pytest.mark.parametrize("option", ["batch_size", "max_workers"])
def test_a_size_below_one_is_refused(option):
    with pytest.raises(ValueError, match=option):
        write_edges(ServerCollection(), _edges(1), **{option: 0})


# --- the callers ------------------------------------------------------------


def test_the_pipeline_writes_default_sized_batches_in_parallel():
    """It passed batch_size=1000 itself, so a new default would never have reached it."""
    collection = ServerCollection(delay=0.05)
    pipeline = ConfigurableERPipeline(
        db=ServerDatabase(collection),
        config=ERPipelineConfig.from_dict({"entity_resolution": {
            "entity_type": "company", "collection_name": "companies",
            "blocking": {"strategy": "exact", "fields": [{"field": "name"}]},
            "similarity": {"field_weights": {"name": 1.0}},
        }}),
    )
    n = DEFAULT_EDGE_BATCH_SIZE * 2 + 1
    assert pipeline.run_edge_creation([(f"a{i}", f"b{i}", 0.9) for i in range(n)]) == n
    assert sorted(collection.batch_sizes) == [1, DEFAULT_EDGE_BATCH_SIZE, DEFAULT_EDGE_BATCH_SIZE]
    assert collection.most_running > 1


def test_create_edges_does_not_count_an_edge_the_server_refused():
    collection = ServerCollection()
    service = SimilarityEdgeService(ServerDatabase(collection), "e", "v", batch_size=1)
    collection._writing.add(service.edge_key("v/1", "v/2"))
    assert service.create_edges([("1", "2", 0.9), ("3", "4", 0.8)]) == 1
    assert service.get_statistics()["edges_created"] == 1


def test_address_edges_are_the_same_whatever_order_a_block_arrives_in():
    """A cluster returns a block's members in a different order on each run."""
    stored = []
    for members in (["a/1", "a/2", "a/3"], ["a/3", "a/1", "a/2"]):
        collection = ServerCollection()
        AddressERService(ServerDatabase(collection))._create_edges({"k": members})
        stored.append({k: (e["_from"], e["_to"]) for k, e in collection.stored.items()})
    assert stored[0] == stored[1]
    assert len(stored[0]) == 3


def test_address_edges_have_the_key_the_similarity_service_gives_the_pair():
    collection = ServerCollection()
    db = ServerDatabase(collection)
    AddressERService(db)._create_edges({"k": ["a/2", "a/1"]})
    assert list(collection.stored) == [SimilarityEdgeService(db, "e").edge_key("a/1", "a/2")]


def test_address_pipeline_passes_the_write_settings_on():
    config = {"collection": "addresses",
              "field_mapping": {"street": "S", "city": "C", "state": "T", "postal_code": "Z"}}
    default = AddressERPipeline(FakeDatabase(), config).service
    assert (default.edge_batch_size, default.edge_write_workers) == (
        DEFAULT_EDGE_BATCH_SIZE, DEFAULT_EDGE_WRITE_WORKERS)
    service = AddressERPipeline(
        FakeDatabase(), {**config, "edge_batch_size": 500, "edge_write_workers": 2}).service
    assert (service.edge_batch_size, service.edge_write_workers) == (500, 2)
