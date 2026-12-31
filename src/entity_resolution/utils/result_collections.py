"""Where a collection's similarity edges and clusters are stored by default.

``<collection>_similarity_edges`` and ``<collection>_clusters``. The Workbench,
the MCP tools and the CLI always looked there, while the pipeline and the services
wrote to ``similarTo`` and ``entity_clusters``, one pair of names for every
collection. Every default comes from this module, so they cannot disagree again.
"""

from __future__ import annotations

from typing import Any, Optional, Tuple

#: The defaults through 3.16, shared by every source collection.
SHARED_EDGE_COLLECTION = "similarTo"
SHARED_CLUSTER_COLLECTION = "entity_clusters"

#: An edge ``e``, or a cluster ``c``, that belongs to one collection alone.
#: ``@prefix`` is ``"<collection>/"``.
OWN_EDGE = "STARTS_WITH(e._from, @prefix) AND STARTS_WITH(e._to, @prefix)"
OWN_CLUSTER = (
    "LENGTH(c.members || []) > 0 AND "
    "LENGTH(FOR m IN (c.members || []) FILTER NOT STARTS_WITH(m, @prefix) LIMIT 1 RETURN 1) == 0"
)


class UnmigratedResultsError(ValueError):
    """The collection's results are still in the collections 3.16 shared."""


def edge_collection_for(collection: str) -> str:
    """The default similarity edge collection of a source collection."""
    return f"{collection}_similarity_edges"


def cluster_collection_for(collection: str) -> str:
    """The default cluster collection of a source collection."""
    return f"{collection}_clusters"


def _any(db: Any, query: str, **bind_vars: Any) -> bool:
    return bool(list(db.aql.execute(query, bind_vars=bind_vars)))


def require_migrated(db: Any, collection: str, *, edges: bool = True, clusters: bool = True) -> None:
    """Raise if ``collection`` still has results under the shared names.

    Call it with ``edges``/``clusters`` true for each name that was defaulted.
    Carrying on would start an empty edge collection beside the old one, and the
    pairs a steward rejected there would be merged again without a word.

    Clusters are rebuilt by every run, so old ones matter only until the new
    collection has some.
    """
    prefix = f"{collection}/"
    found = []
    if edges and db.has_collection(SHARED_EDGE_COLLECTION) and _any(
        db, f"FOR e IN @@old FILTER {OWN_EDGE} LIMIT 1 RETURN 1",
        **{"@old": SHARED_EDGE_COLLECTION, "prefix": prefix},
    ):
        found.append((SHARED_EDGE_COLLECTION, "edge_collection", edge_collection_for(collection)))
    if clusters and db.has_collection(SHARED_CLUSTER_COLLECTION) and _any(
        db, f"FOR c IN @@old FILTER {OWN_CLUSTER} LIMIT 1 RETURN 1",
        **{"@old": SHARED_CLUSTER_COLLECTION, "prefix": prefix},
    ):
        new = cluster_collection_for(collection)
        if not db.has_collection(new) or not _any(db, "FOR c IN @@new LIMIT 1 RETURN 1", **{"@new": new}):
            found.append((SHARED_CLUSTER_COLLECTION, "cluster_collection", new))
    if not found:
        return
    raise UnmigratedResultsError(
        f"Results for '{collection}' are still in "
        + " and ".join(f"'{old}'" for old, _, _ in found)
        + ", the defaults before 3.17. The defaults are now "
        + " and ".join(f"'{new}'" for _, _, new in found)
        + f". Move them with `arango-er migrate-collections --collection {collection} --apply` "
        "(without --apply it only reports), or keep the old location by setting "
        + " and ".join(f"{setting}: {old}" for old, setting, _ in found)
        + "."
    )


def resolve_result_collections(
    db: Any,
    collection: Optional[str],
    edge_collection: Optional[str] = None,
    cluster_collection: Optional[str] = None,
    *,
    clusters: bool = True,
) -> Tuple[str, str]:
    """The edge and cluster collections to use, defaulting the ones not given.

    Without a source collection there is nothing to name them after, so they keep
    the shared names. ``clusters=False`` is for callers that only use edges.

    Raises:
        UnmigratedResultsError: See :func:`require_migrated`.
    """
    if not collection:
        return (edge_collection or SHARED_EDGE_COLLECTION,
                cluster_collection or SHARED_CLUSTER_COLLECTION)
    need_clusters = clusters and not cluster_collection
    if not edge_collection or need_clusters:
        require_migrated(db, collection, edges=not edge_collection, clusters=need_clusters)
    return (edge_collection or edge_collection_for(collection),
            cluster_collection or cluster_collection_for(collection))
