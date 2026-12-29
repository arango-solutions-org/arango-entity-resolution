"""Write edges to ArangoDB in batches, several batches at a time.

Writing in parallel is what makes bulk edge writes fast, more than the batch size or
the loading tool; see "Writing edges" in docs/BENCHMARKS.md.
"""

from __future__ import annotations

import logging
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from itertools import chain, islice
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set

from .constants import DEFAULT_EDGE_BATCH_SIZE, DEFAULT_EDGE_WRITE_WORKERS


@dataclass
class EdgeWriteResult:
    """What a bulk write did."""

    #: Edges the server accepted. With ``overwrite_mode="ignore"`` this includes
    #: edges that were already stored.
    written: int = 0
    #: Edges the server refused, or that were in a batch whose request failed.
    failed: int = 0
    #: Batches whose request succeeded.
    batches: int = 0

    def add(self, other: "EdgeWriteResult") -> None:
        self.written += other.written
        self.failed += other.failed
        self.batches += other.batches


def write_edges(
    collection: Any,
    edges: Iterable[Dict[str, Any]],
    *,
    batch_size: int = DEFAULT_EDGE_BATCH_SIZE,
    max_workers: int = DEFAULT_EDGE_WRITE_WORKERS,
    overwrite_mode: Optional[str] = None,
    logger: Optional[logging.Logger] = None,
) -> EdgeWriteResult:
    """Insert ``edges`` into ``collection``, up to ``max_workers`` batches at once.

    The result is the same as writing the batches one after another. Two batches
    holding the same ``_key`` never run at the same time: the server would refuse
    one of them as a write-write conflict, and which one came first would be left
    to chance. The later batch waits for the earlier one.

    ``edges`` is read as it is written, so a generator keeps memory use to a few
    batches. A failed batch, or an edge the server refuses, is logged and counted
    in ``failed``; the rest are still written.

    Batches run one at a time when the collection belongs to a transaction or to
    an async or batch execution context, which do not take parallel requests.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    if max_workers < 1:
        raise ValueError("max_workers must be at least 1")
    log = logger or logging.getLogger(__name__)
    if getattr(collection, "context", "default") != "default":
        max_workers = 1

    total = EdgeWriteResult()
    batches = _batched(edges, batch_size)
    # One batch needs no thread pool, and most small runs are one batch.
    head = list(islice(batches, 2))
    if max_workers == 1 or len(head) < 2:
        for batch in chain(head, batches):
            total.add(_insert_batch(collection, batch, overwrite_mode, log))
        return total

    with ThreadPoolExecutor(max_workers, thread_name_prefix="edge-writer") as pool:
        running: Dict["Future[EdgeWriteResult]", Set[str]] = {}
        for batch in chain(head, batches):
            keys = {edge["_key"] for edge in batch if "_key" in edge}
            while len(running) >= max_workers or any(
                not keys.isdisjoint(other) for other in running.values()
            ):
                _collect_finished(running, total)
            running[pool.submit(_insert_batch, collection, batch, overwrite_mode, log)] = keys
        while running:
            _collect_finished(running, total)
    return total


def _batched(edges: Iterable[Dict[str, Any]], size: int) -> Iterator[List[Dict[str, Any]]]:
    source = iter(edges)
    while batch := list(islice(source, size)):
        yield batch


def _collect_finished(
    running: Dict["Future[EdgeWriteResult]", Set[str]], total: EdgeWriteResult
) -> None:
    """Wait until at least one batch finishes, and add up those that have."""
    finished, _ = wait(running, return_when=FIRST_COMPLETED)
    for future in finished:
        del running[future]
        total.add(future.result())


def _insert_batch(
    collection: Any,
    batch: List[Dict[str, Any]],
    overwrite_mode: Optional[str],
    log: logging.Logger,
) -> EdgeWriteResult:
    try:
        results = collection.insert_many(batch, overwrite_mode=overwrite_mode)
    except Exception as e:
        log.error(f"Failed to insert edge batch of {len(batch):,}: {e}", exc_info=True)
        return EdgeWriteResult(failed=len(batch))
    # python-arango returns a refused document's error in the result list instead
    # of raising it.
    errors = [r for r in results if isinstance(r, Exception)] if isinstance(results, list) else []
    if errors:
        log.error(f"{len(errors):,} of {len(batch):,} edge(s) not written: {errors[0]}")
    return EdgeWriteResult(written=len(batch) - len(errors), failed=len(errors), batches=1)
