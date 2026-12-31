"""Move results out of the edge and cluster collections 3.16 and earlier shared.

Through 3.16 the pipeline stored every collection's edges in ``similarTo`` and
clusters in ``entity_clusters``. They now default to a pair per source collection
(:mod:`entity_resolution.utils.result_collections`).

This is not in the numbered registry, which ``arango-er run`` applies by itself:
it moves data people have reviewed, so it runs when someone asks for it.

Each step handles a few thousand documents and removes only those whose copy is
in place, so an interrupted run loses nothing and can be repeated.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, Iterator, List, Optional

from ..utils.result_collections import (
    OWN_CLUSTER,
    OWN_EDGE,
    SHARED_CLUSTER_COLLECTION,
    SHARED_EDGE_COLLECTION,
    cluster_collection_for,
    edge_collection_for,
)
from ..utils.validation import validate_collection_name

_BATCH = 2000

_VERDICT_FIELDS = (
    "suppressed", "suppressed_by", "suppressed_at",
    "confirmed", "confirmed_by", "confirmed_at",
)

_SAME_PAIR = (
    "((e._from == t._from AND e._to == t._to) OR (e._from == t._to AND e._to == t._from))"
)


def _keys(db: Any, collection: str, var: str, own: str, prefix: str) -> Iterator[List[str]]:
    """The keys of one collection's documents, a batch at a time.

    A streaming cursor reads a snapshot, so removing documents meanwhile is safe.
    """
    cursor = db.aql.execute(
        f"FOR {var} IN @@old FILTER {own} RETURN {var}._key",
        bind_vars={"@old": collection, "prefix": prefix},
        stream=True, batch_size=_BATCH, ttl=3600,
    )
    batch: List[str] = []
    for key in cursor:
        batch.append(key)
        if len(batch) == _BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _create_like(db: Any, old: str, new: str, *, edge: bool) -> None:
    """Create ``new`` with the shard and replica counts of ``old``, if missing."""
    if db.has_collection(new):
        return
    properties = db.collection(old).properties()
    settings = {k: properties[k] for k in ("shard_count", "replication_factor") if properties.get(k)}
    db.create_collection(new, edge=edge, **settings)


def _move_edges(db: Any, collection: str) -> int:
    new = edge_collection_for(collection)
    _create_like(db, SHARED_EDGE_COLLECTION, new, edge=True)
    both = {"@old": SHARED_EDGE_COLLECTION, "@new": new}
    # The new collection may already hold a pair, from a run that named it. The
    # existing edge stays, and takes the old one's verdict if that is the later.
    has_verdict = "({0}.suppressed == true OR {0}.confirmed == true)"
    decided_at = "MAX([{0}.suppressed_at || '', {0}.confirmed_at || ''])"
    verdict = ", ".join(f"{field}: e.{field}" for field in _VERDICT_FIELDS)
    moved = 0
    for keys in _keys(db, SHARED_EDGE_COLLECTION, "e", OWN_EDGE, f"{collection}/"):
        db.aql.execute(
            "FOR e IN @@old FILTER e._key IN @keys "
            "INSERT UNSET(e, '_id', '_rev') INTO @@new OPTIONS { overwriteMode: 'ignore' }",
            bind_vars={**both, "keys": keys},
        )
        db.aql.execute(
            "FOR e IN @@old FILTER e._key IN @keys "
            f"FILTER {has_verdict.format('e')} "
            f"FOR t IN @@new FILTER t._key == e._key AND {_SAME_PAIR} "
            f"FILTER NOT {has_verdict.format('t')} OR {decided_at.format('e')} > {decided_at.format('t')} "
            f"UPDATE t WITH {{ {verdict} }} IN @@new OPTIONS {{ keepNull: false }}",
            bind_vars={**both, "keys": keys},
        )
        moved += len(list(db.aql.execute(
            "FOR e IN @@old FILTER e._key IN @keys "
            f"FOR t IN @@new FILTER t._key == e._key AND {_SAME_PAIR} "
            "REMOVE e IN @@old RETURN 1",
            bind_vars={**both, "keys": keys},
        )))
    return moved


def _has_clusters_of_its_own(db: Any, collection: str) -> bool:
    """Whether a later run already filled the new cluster collection.

    Clusters an interrupted move copied do not count: they are still in both.
    """
    new = cluster_collection_for(collection)
    if not db.has_collection(new):
        return False
    return bool(list(db.aql.execute(
        "FOR t IN @@new "
        "LET copied = FIRST(FOR c IN @@old FILTER c._key == t._key AND c.members == t.members RETURN 1) "
        "FILTER copied == null LIMIT 1 RETURN 1",
        bind_vars={"@new": new, "@old": SHARED_CLUSTER_COLLECTION},
    )))


def _move_clusters(db: Any, collection: str) -> int:
    new = cluster_collection_for(collection)
    _create_like(db, SHARED_CLUSTER_COLLECTION, new, edge=False)
    both = {"@old": SHARED_CLUSTER_COLLECTION, "@new": new}
    moved = 0
    for keys in _keys(db, SHARED_CLUSTER_COLLECTION, "c", OWN_CLUSTER, f"{collection}/"):
        db.aql.execute(
            "FOR c IN @@old FILTER c._key IN @keys "
            "INSERT UNSET(c, '_id', '_rev') INTO @@new OPTIONS { overwriteMode: 'ignore' }",
            bind_vars={**both, "keys": keys},
        )
        moved += len(list(db.aql.execute(
            "FOR c IN @@old FILTER c._key IN @keys "
            "FOR t IN @@new FILTER t._key == c._key AND t.members == c.members "
            "REMOVE c IN @@old RETURN 1",
            bind_vars={**both, "keys": keys},
        )))
    return moved


def _owners(db: Any) -> Dict[str, Dict[tuple, int]]:
    """How many edges and clusters the shared collections hold, by owner.

    An owner is the collections a document's records are in. Results that can be
    moved have exactly one.
    """
    counts: Dict[str, Dict[tuple, int]] = {"edges": defaultdict(int), "clusters": defaultdict(int)}
    queries = {
        "edges": (SHARED_EDGE_COLLECTION, "[e._from, e._to]"),
        "clusters": (SHARED_CLUSTER_COLLECTION, "(e.members || [])"),
    }
    for kind, (name, ids) in queries.items():
        if not db.has_collection(name):
            continue
        for row in db.aql.execute(
            f"FOR e IN @@old LET owners = SORTED_UNIQUE(FOR id IN {ids} RETURN SPLIT(id, '/', 1)[0]) "
            "COLLECT o = owners WITH COUNT INTO n RETURN {o, n}",
            bind_vars={"@old": name}, stream=True, ttl=3600,
        ):
            counts[kind][tuple(row["o"])] += row["n"]
    return counts


def _why_left(db: Any, owners: tuple) -> str:
    if not owners:
        return "it has no members"
    if len(owners) > 1:
        return "it joins records of different collections"
    if owners[0] == "vertices":
        return ("its records are named 'vertices/<key>', as 3.10.2 and earlier wrote them: run "
                "scripts/migrations/002_repoint_vertices_edges.py first")
    return "its source collection does not exist"


def _refuse_smart(db: Any) -> None:
    if db.has_collection(SHARED_EDGE_COLLECTION) and db.collection(
        SHARED_EDGE_COLLECTION
    ).properties().get("smart"):
        raise ValueError(
            f"'{SHARED_EDGE_COLLECTION}' belongs to a SmartGraph, and a new edge collection has to be "
            "added to that graph. Create it there yourself, or keep the old name by setting "
            f"edge_collection: {SHARED_EDGE_COLLECTION} in the pipeline configuration."
        )


def migrate_shared_collections(
    db: Any,
    collections: Optional[Iterable[str]] = None,
    *,
    apply: bool = False,
) -> Dict[str, Any]:
    """Move results from the shared collections to one pair per source collection.

    Every field and key is kept. Where the new edge collection already has a pair,
    its edge stays and the later of the two verdicts wins. Clusters are left alone
    if a later run has already written newer ones.

    Stop pipelines and the Workbench first: a verdict given on an edge while it is
    being moved can be lost.

    Args:
        db: ArangoDB database connection.
        collections: Source collections to move. Default: every one with results.
        apply: Move them. Without it, only report what would move.

    Returns:
        ``applied``; ``collections``, with the edges and clusters moved for each;
        ``left``, what stays behind and why; and ``graphs``, the named graphs that
        use a shared collection and will not see the new ones.

    Raises:
        ValueError: A named collection does not exist, or ``similarTo`` belongs to
            a SmartGraph.
    """
    counts = _owners(db)
    if counts["edges"]:
        _refuse_smart(db)
    found = {o[0] for kind in counts.values() for o in kind if len(o) == 1}
    movable = {name for name in found if db.has_collection(name)}
    if collections is None:
        chosen = sorted(movable)
    else:
        chosen = sorted({validate_collection_name(name) for name in collections})
        missing = [name for name in chosen if not db.has_collection(name)]
        if missing:
            raise ValueError(f"No such collection: {', '.join(missing)}")

    report: Dict[str, Any] = {"applied": apply, "collections": [], "left": [], "graphs": []}
    for name in chosen:
        owner = (name,)
        edges, clusters = counts["edges"].get(owner, 0), counts["clusters"].get(owner, 0)
        keep = bool(clusters) and _has_clusters_of_its_own(db, name)
        entry = {
            "collection": name,
            "edge_collection": edge_collection_for(name),
            "cluster_collection": cluster_collection_for(name),
            "edges": edges,
            "clusters": 0 if keep else clusters,
        }
        if apply:
            entry["edges"] = _move_edges(db, name) if edges else 0
            entry["clusters"] = _move_clusters(db, name) if entry["clusters"] else 0
            if entry["edges"] < edges:
                report["left"].append({
                    "in": SHARED_EDGE_COLLECTION, "owners": [name], "count": edges - entry["edges"],
                    "reason": f"'{edge_collection_for(name)}' has a different edge under the same key",
                })
        if keep:
            report["left"].append({
                "in": SHARED_CLUSTER_COLLECTION, "owners": [name], "count": clusters,
                "reason": f"'{cluster_collection_for(name)}' already has newer clusters",
            })
        report["collections"].append(entry)

    for kind, old in (("edges", SHARED_EDGE_COLLECTION), ("clusters", SHARED_CLUSTER_COLLECTION)):
        for owners, count in sorted(counts[kind].items()):
            if len(owners) == 1 and owners[0] in movable:
                continue
            report["left"].append({
                "in": old, "owners": list(owners), "count": count, "reason": _why_left(db, owners),
            })

    if any(entry["edges"] or entry["clusters"] for entry in report["collections"]):
        shared = {SHARED_EDGE_COLLECTION, SHARED_CLUSTER_COLLECTION}
        for graph in db.graphs():
            used = set(graph.get("orphan_collections") or [])
            for definition in graph.get("edge_definitions") or []:
                used.add(definition["edge_collection"])
                used.update(definition["from_vertex_collections"], definition["to_vertex_collections"])
            if used & shared:
                report["graphs"].append(graph["name"])
    return report
