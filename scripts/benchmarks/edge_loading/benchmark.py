"""Time ways of turning blocks of matching records into sameAs edges.

Every method starts from the same records in the database and ends with the same edges,
so each time includes finding the blocks and making the pairs. The stored edges are
counted after every run. Run it through run.sh, which starts the servers.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from arango import ArangoClient
from arango.http import DefaultHTTPClient

from entity_resolution.services.address_er_service import AddressERService
from entity_resolution.services.similarity_edge_service import SimilarityEdgeService

DATABASE, RECORDS, EDGES = "edge_loading_benchmark", "records", "same_as"
BLOCK_SIZE = 11  # 55 pairs
PAIRS_PER_BLOCK = BLOCK_SIZE * (BLOCK_SIZE - 1) // 2

# SORTED: on a cluster COLLECT returns a group's members in a different order on each
# run, and a pair that comes out the other way round gets another _key.
AQL_PAIRS = """
FOR r IN records {where} COLLECT block = r.block INTO members = r._id
  LET ids = SORTED(members)
  FOR i IN 0..LENGTH(ids) - 2 FOR j IN i + 1..LENGTH(ids) - 1
    LET edge = {{_from: ids[i], _to: ids[j], block_key: block, type: "address_sameAs"}}
"""
AQL_INSERT = 'INSERT MERGE(edge, {{_key: MD5(CONCAT(ids[i], "->", ids[j]))}}) INTO same_as OPTIONS {options}'
IGNORE = '{overwriteMode: "ignore"}'
EXCLUSIVE = '{overwriteMode: "ignore", exclusive: true}'
AQL_UPSERT = "UPSERT {_from: edge._from, _to: edge._to} INSERT edge UPDATE {} INTO same_as"


class Benchmark:
    def __init__(self, args: argparse.Namespace):
        self.host = args.host
        self.options = {}
        if args.shards > 1:
            self.options = {"shard_count": args.shards, "replication_factor": args.replication}
        self.blocks = args.edges // PAIRS_PER_BLOCK
        self.edges = self.blocks * PAIRS_PER_BLOCK
        client = ArangoClient(hosts=f"http://{args.host}:8529",
                              http_client=DefaultHTTPClient(request_timeout=1800))
        self._wait_until_ready(client)
        system = client.db("_system", username="root", password="")
        if system.has_database(DATABASE):
            system.delete_database(DATABASE)
        system.create_database(DATABASE)
        self.db = client.db(DATABASE, username="root", password="")
        self.version = self.db.version()
        self.db.create_collection(RECORDS, **self.options)
        self.db.aql.execute(
            "FOR i IN 0..@n - 1 INSERT {_key: TO_STRING(i), block: CONCAT('78701|', FLOOR(i / @size))} INTO records",
            bind_vars={"n": self.blocks * BLOCK_SIZE, "size": BLOCK_SIZE})
        self.db.collection(RECORDS).add_index({"type": "persistent", "fields": ["block"]})

    def _wait_until_ready(self, client: ArangoClient) -> None:
        """A cluster answers before its servers have joined; creating a collection proves they have."""
        deadline = time.time() + 180
        while True:
            try:
                system = client.db("_system", username="root", password="")
                if system.has_collection("ready"):
                    system.delete_collection("ready")
                system.create_collection("ready", **self.options)
                system.delete_collection("ready")
                return
            except Exception:
                if time.time() > deadline:
                    raise
                time.sleep(2)

    # --- in Python ---------------------------------------------------------

    def read_blocks(self) -> Iterator[Tuple[str, List[str]]]:
        rows = self.db.aql.execute(
            "FOR r IN records COLLECT block = r.block INTO members = r._id RETURN [block, members]",
            stream=True, batch_size=5000)
        for block, members in rows:
            yield block, sorted(members)

    def similarity_service(self, **settings: Any) -> None:
        matches = [(a, b, 0.9) for _, ids in self.read_blocks() for a, b in combinations(ids, 2)]
        SimilarityEdgeService(self.db, EDGES, **settings).create_edges(matches)

    def address_service(self, method: str) -> None:
        service = AddressERService(self.db, RECORDS, edge_collection=EDGES)
        getattr(service, method)(dict(self.read_blocks()))

    def stream_to_arangoimport(self, threads: int) -> None:
        command = ["arangoimport", "--server.endpoint", f"tcp://{self.host}:8529",
                   "--server.authentication", "false", "--server.database", DATABASE,
                   "--collection", EDGES, "--type", "jsonl", "--file", "-", "--progress", "false",
                   "--threads", str(threads), "--on-duplicate", "ignore"]
        key = SimilarityEdgeService(self.db, EDGES).edge_key
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True) as p:
            for block, ids in self.read_blocks():
                for a, b in combinations(ids, 2):
                    p.stdin.write(json.dumps({"_key": key(a, b), "_from": a, "_to": b,
                                              "block_key": block, "type": "address_sameAs"}) + "\n")
        if p.returncode:
            raise RuntimeError(f"arangoimport exited with {p.returncode}")

    # --- in AQL ------------------------------------------------------------

    def aql(self, write: str, where: str = "", commit_every: Optional[int] = None, **bind_vars: Any) -> None:
        self.db.aql.execute(AQL_PAIRS.format(where=where) + write, bind_vars=bind_vars,
                            intermediate_commit_count=commit_every)

    def aql_in_parts(self, edges_per_query: int, parallel: int, commit_every: Optional[int] = None) -> None:
        blocks = list(self.db.aql.execute("FOR r IN records COLLECT b = r.block RETURN b", batch_size=100_000))
        step = math.ceil(edges_per_query / PAIRS_PER_BLOCK)
        parts = [(blocks[i], blocks[min(i + step, len(blocks)) - 1]) for i in range(0, len(blocks), step)]
        insert = AQL_INSERT.format(options=IGNORE)
        with ThreadPoolExecutor(parallel) as pool:
            list(pool.map(lambda p: self.aql(insert, "FILTER r.block >= @lo AND r.block <= @hi",
                                             commit_every, lo=p[0], hi=p[1]), parts))

    # --- measuring ---------------------------------------------------------

    def methods(self) -> Dict[str, Callable[[], None]]:
        cores = os.cpu_count() or 1
        return {
            "SimilarityEdgeService, 1k x1": lambda: self.similarity_service(batch_size=1000, max_workers=1),
            "SimilarityEdgeService, 1k x4": lambda: self.similarity_service(batch_size=1000, max_workers=4),
            "SimilarityEdgeService, 10k x1": lambda: self.similarity_service(batch_size=10_000, max_workers=1),
            "SimilarityEdgeService, 10k x4": lambda: self.similarity_service(batch_size=10_000, max_workers=4),
            "AddressERService, api": lambda: self.address_service("_create_edges"),
            "AddressERService, csv": lambda: self.address_service("_create_edges_via_csv"),
            "stream to arangoimport, 2 threads": lambda: self.stream_to_arangoimport(2),
            f"stream to arangoimport, {cores} threads": lambda: self.stream_to_arangoimport(cores),
            "AQL, 25k edges per query x8": lambda: self.aql_in_parts(25_000, 8),
            "AQL, 4 queries at once, commit every 1,000":
                lambda: self.aql_in_parts(math.ceil(self.edges / 4), 4, commit_every=1000),
            "AQL, one query, commit every 1,000":
                lambda: self.aql(AQL_INSERT.format(options=IGNORE), commit_every=1000),
        }

    def large_transactions(self) -> Dict[str, Callable[[], None]]:
        """Apart from the others: one of these can end a server that is short of memory."""
        return {
            "AQL, one query, exclusive": lambda: self.aql(AQL_INSERT.format(options=EXCLUSIVE)),
            "AQL, one query": lambda: self.aql(AQL_INSERT.format(options=IGNORE)),
        }

    def upsert(self) -> Dict[str, Callable[[], None]]:
        return {"AQL UPSERT": lambda: self.aql(AQL_UPSERT)}

    def time(self, method: Callable[[], None]) -> float:
        if self.db.has_collection(EDGES):
            self.db.delete_collection(EDGES)
        self.db.create_collection(EDGES, edge=True, **self.options)
        start = time.time()
        method()
        seconds = time.time() - start
        stored = self.db.collection(EDGES).count()
        if stored != self.edges:
            raise RuntimeError(f"{stored:,} edges stored, expected {self.edges:,}")
        return seconds


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--edges", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--replication", type=int, default=1)
    parser.add_argument("--group", choices=["methods", "large_transactions", "upsert"], default="methods")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    bench = Benchmark(args)
    methods = getattr(bench, args.group)()
    times: Dict[str, List[float]] = {name: [] for name in methods}
    failures: List[Dict[str, str]] = []
    for repeat in range(args.repeats):
        order = list(methods)
        if args.group == "methods":
            random.Random(repeat).shuffle(order)
        for name in order:
            try:
                times[name].append(round(bench.time(methods[name]), 2))
            except Exception as e:
                if args.group == "methods":
                    raise
                failures.append({"method": name, "error": str(e)[:200]})
                print(f"{args.label} {bench.edges:,} {name}: FAILED {e}", flush=True)
                break
            print(f"{args.label} {bench.edges:,} {name}: {times[name][-1]}s", flush=True)

    results = json.loads(args.output.read_text()) if args.output.exists() else {
        "command": "scripts/benchmarks/edge_loading/run.sh", "cpus": os.cpu_count(), "runs": []}
    results["runs"].append({
        "target": args.label, "arangodb": bench.version, "edges": bench.edges,
        "shards": args.shards, "replication_factor": args.replication,
        "methods": [
            {"method": name, "median_seconds": statistics.median(t), "seconds": t,
             "edges_per_second": round(bench.edges / statistics.median(t))}
            for name, t in sorted(((n, t) for n, t in times.items() if t), key=lambda item: statistics.median(item[1]))
        ],
        "failures": failures,
    })
    args.output.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
