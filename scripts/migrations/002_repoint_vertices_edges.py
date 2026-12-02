#!/usr/bin/env python3
"""
Migration 002: repoint pipeline output from "vertices/<key>" to the real collection.

Through 3.10.2, ConfigurableERPipeline wrote similarity edges and cluster members
without a vertex collection, so every id became ``vertices/<key>``. The
Workbench addresses the same pair as ``<collection>/<key>``, which hashes to a
different deterministic edge key: a steward's "no_match" suppressed a second
edge while the pipeline's edge stayed active and kept the pair clustered.
Golden records inherited the wrong ids, so their keys differed from the ones
the Workbench computes, and stale-record retirement never matched them.

The code is fixed; this script repairs data written before the fix.

* Similarity edges: endpoints are repointed and the deterministic key is
  recomputed. Where an edge already exists under the new key (one a verdict
  created), the two are merged and the verdict's flags win.
* Cluster members (--cluster-collection): repointed in place.
* Golden records (--golden-collection, --resolved-edge-collection): re-keyed
  from the repointed member ids, keeping every field, including steward
  ``fieldOverrides``. ``resolvedTo`` edges follow.

Idempotent: a second run finds nothing to change. Run it, then re-run
clustering so verdicts take effect.

Usage:
    python scripts/migrations/002_repoint_vertices_edges.py \\
        --database er_db --vertex-collection companies \\
        --edge-collection companies_similarTo \\
        --cluster-collection companies_clusters \\
        --golden-collection companies_golden_records \\
        --resolved-edge-collection companies_resolvedTo [--dry-run]

Connection settings come from --host/--port/--username/--password or the
ARANGO_HOST / ARANGO_PORT / ARANGO_USERNAME / ARANGO_PASSWORD env vars.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from typing import Any, Dict, List, Optional

LEGACY_PREFIX = "vertices/"


def _repoint(vid: str, vertex_collection: str) -> str:
    return f"{vertex_collection}/{vid[len(LEGACY_PREFIX):]}" if vid.startswith(LEGACY_PREFIX) else vid


def _pair_key(a: str, b: str) -> str:
    """The order-independent key SimilarityEdgeService and resolvedTo edges use."""
    lo, hi = (a, b) if a < b else (b, a)
    return hashlib.md5(f"{lo}->{hi}".encode("utf-8")).hexdigest()


def _golden_key(member_ids: List[str]) -> str:
    """Same formula as golden_record_persistence_service.golden_key_for."""
    return hashlib.md5("|".join(sorted(member_ids)).encode("utf-8")).hexdigest()


def _payload(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in doc.items() if k not in ("_key", "_id", "_rev", "_from", "_to")}


def _legacy(db, collection: str, query: str) -> List[Dict[str, Any]]:
    if not collection or not db.has_collection(collection):
        return []
    return list(db.aql.execute(query, bind_vars={"@c": collection, "p": LEGACY_PREFIX}))


def repair(
    db,
    *,
    edge_collection: str,
    vertex_collection: str,
    cluster_collection: Optional[str] = None,
    golden_collection: Optional[str] = None,
    resolved_edge_collection: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, int]:
    """Repoint legacy ids. Returns counts of what was (or would be) changed."""
    if vertex_collection == "vertices":
        raise ValueError("vertex collection is literally 'vertices': nothing is mislabelled")
    counts = {"edges_repointed": 0, "edges_merged": 0, "clusters_repointed": 0,
              "golden_rekeyed": 0, "golden_merged": 0, "resolved_edges_repointed": 0}

    edges = _legacy(db, edge_collection,
                    "FOR e IN @@c FILTER STARTS_WITH(e._from, @p) OR STARTS_WITH(e._to, @p) RETURN e")
    if any(":" in e["_key"] for e in edges):
        raise RuntimeError("SmartGraph edge keys are not supported by this script; repair them by hand")
    coll = db.collection(edge_collection) if edges else None
    for e in edges:
        new_from, new_to = _repoint(e["_from"], vertex_collection), _repoint(e["_to"], vertex_collection)
        new_key = _pair_key(new_from, new_to)
        existing = coll.get(new_key)
        if existing:
            # A verdict created this edge: its flags (suppressed/confirmed and
            # who/when) win; the pipeline edge contributes its score and metadata.
            merged = {**_payload(e), **_payload(existing)}
            counts["edges_merged"] += 1
            if not dry_run:
                coll.update({"_key": new_key, **merged})
        elif not dry_run:
            coll.insert({"_key": new_key, "_from": new_from, "_to": new_to, **_payload(e)})
        counts["edges_repointed"] += 1
        if not dry_run:
            coll.delete(e["_key"])

    for c in _legacy(db, cluster_collection or "",
                     "FOR c IN @@c FILTER LENGTH(FOR m IN (c.members || []) "
                     "FILTER STARTS_WITH(m, @p) LIMIT 1 RETURN 1) > 0 RETURN c"):
        counts["clusters_repointed"] += 1
        if not dry_run:
            db.collection(cluster_collection).update(
                {"_key": c["_key"], "members": [_repoint(m, vertex_collection) for m in c["members"]]})

    rekeyed: Dict[str, str] = {}
    goldens = _legacy(db, golden_collection or "",
                      "FOR g IN @@c FILTER LENGTH(FOR m IN (g.memberIds || []) "
                      "FILTER STARTS_WITH(m, @p) LIMIT 1 RETURN 1) > 0 RETURN g")
    for g in goldens:
        gcoll = db.collection(golden_collection)
        member_ids = [_repoint(m, vertex_collection) for m in g["memberIds"]]
        new_key = _golden_key(member_ids)
        rekeyed[g["_key"]] = new_key
        existing = gcoll.get(new_key)
        if existing:
            # The Workbench already wrote this entity under the right key. Keep
            # it, and carry over steward input it does not have.
            carried = {f: g[f] for f in ("fieldOverrides", "editedBy") if g.get(f) and not existing.get(f)}
            counts["golden_merged"] += 1
            if carried and not dry_run:
                gcoll.update({"_key": new_key, **carried})
        elif not dry_run:
            gcoll.insert({**_payload(g), "_key": new_key, "memberIds": member_ids})
        counts["golden_rekeyed"] += 1
        if not dry_run:
            gcoll.delete(g["_key"])

    if resolved_edge_collection and db.has_collection(resolved_edge_collection):
        rcoll = db.collection(resolved_edge_collection)
        old_ids = [f"{golden_collection}/{k}" for k in rekeyed]
        for r in db.aql.execute(
            "FOR r IN @@c FILTER STARTS_WITH(r._from, @p) OR r._to IN @old RETURN r",
            bind_vars={"@c": resolved_edge_collection, "p": LEGACY_PREFIX, "old": old_ids},
        ):
            new_from = _repoint(r["_from"], vertex_collection)
            golden_coll_name, old_golden_key = r["_to"].split("/", 1)
            new_to = f"{golden_coll_name}/{rekeyed.get(old_golden_key, old_golden_key)}"
            counts["resolved_edges_repointed"] += 1
            if not dry_run:
                rcoll.insert({"_key": _pair_key(new_from, new_to), "_from": new_from, "_to": new_to,
                              **_payload(r)}, overwrite_mode="ignore")
                rcoll.delete(r["_key"])
    return counts


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1].strip())
    p.add_argument("--host", default=os.environ.get("ARANGO_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.environ.get("ARANGO_PORT", "8529")))
    p.add_argument("--username", default=os.environ.get("ARANGO_USERNAME", "root"))
    p.add_argument("--password", default=os.environ.get("ARANGO_PASSWORD"))
    p.add_argument("--database", required=True)
    p.add_argument("--vertex-collection", required=True, help="The collection the records live in")
    p.add_argument("--edge-collection", required=True, help="The pipeline's similarity edge collection")
    p.add_argument("--cluster-collection")
    p.add_argument("--golden-collection")
    p.add_argument("--resolved-edge-collection")
    p.add_argument("--dry-run", action="store_true", help="Report what would change without writing")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.password is None:
        print("error: no password (use --password or ARANGO_PASSWORD)", file=sys.stderr)
        return 2
    from arango import ArangoClient

    db = ArangoClient(hosts=f"http://{args.host}:{args.port}").db(
        args.database, username=args.username, password=args.password)
    counts = repair(
        db, edge_collection=args.edge_collection, vertex_collection=args.vertex_collection,
        cluster_collection=args.cluster_collection, golden_collection=args.golden_collection,
        resolved_edge_collection=args.resolved_edge_collection, dry_run=args.dry_run,
    )
    prefix = "would change" if args.dry_run else "changed"
    for name, n in counts.items():
        print(f"{prefix}: {name} = {n}")
    if not args.dry_run and counts["edges_repointed"]:
        print("Re-run clustering so verdicts on repaired edges take effect.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
