"""Relationship (graph-context) features for similarity scoring — plan 3.1.

For a candidate pair, graph evidence is derived from *non-similarity* edge
collections (shared employer / address / device / phone, ...): how many
neighbours the two records share, the Jaccard of their neighbour sets, and
whether they are connected within ``max_hops``.

Design (matches the plan's perf note): **batched, never per-pair**. Fetch one
1-hop neighbour set per record in the candidate set (one query per relation
and direction over all keys), cache it, then join pair features in memory.
The features are continuous scores in ``[0, 1]`` so they slot into the
Fellegi-Sunter comparison vector, or into weighted scoring, as fields.

**Relations** (arango-ontoextract, issue #7, items 2-4). The original context
was one undirected union over every edge collection, with neighbours compared
by ``_id``. A relation names one edge collection with a direction, a weight,
and optional edge and vertex filters, and contributes its own feature,
``graph_<name>``: the Jaccard of the two records' neighbours over that
relation. ``graph_context`` combines the relations by weight. Neighbours can be
compared by an attribute (``neighbor_identity``) rather than ``_id``, so two
classes imported separately, whose parents are different documents with the
same ``uri``, share those parents.

**Unknown is not zero.** When neither record has a neighbour over a relation,
there is no evidence either way, and the relation's score is ``None``: it is
left out of weighted scoring and takes the null level under Fellegi-Sunter.
When only one record has neighbours, the score is ``0.0``.

Neighbour caches map a record key to a set. Without relations or an identity
attribute the set holds neighbour vertex ids, as it always has; with them it
holds ``(relation, identity, vertex_id)`` tuples. Both are sets, so the
collective resolver's cache augmentation works on either.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from ..utils.aql_builders import build_aql_filter_conditions, validate_field_filters
from ..utils.graph_utils import format_vertex_id
from ..utils.validation import validate_collection_name, validate_field_name

logger = logging.getLogger(__name__)

DEFAULT_FEATURES = ("shared_neighbor_count", "neighbor_jaccard", "path_within_k")

#: Graph features are namespaced so they never collide with attribute fields.
FEATURE_PREFIX = "graph_"

#: The weighted combination of every relation's score.
CONTEXT_FEATURE = "context"

DIRECTIONS = ("outbound", "inbound", "any")

#: Paths longer than this are not walked: ``path_within_k`` checks a direct
#: edge and a shared neighbour.
MAX_HOPS = 2

_RELATION_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

#: Bound per query; the edge index makes each lookup cheap, the bind size is
#: what grows.
_CHUNK = 5000


def normalize_relations(
    edge_collections: Sequence[str] = (),
    relations: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Validate relations; ``edge_collections`` become undirected relations.

    Raises ``ValueError`` for anything that cannot be honoured: an unknown
    direction, a non-positive weight, a bad filter or identity attribute, or a
    name that is reused or collides with a built-in feature.
    """
    out: List[Dict[str, Any]] = []
    for name in edge_collections:
        out.append({"name": name, "collection": name, "direction": "any", "weight": 1.0,
                    "edge_filters": {}, "vertex_filters": {}, "neighbor_identity": None,
                    "shorthand": True})
    for i, raw in enumerate(relations or []):
        if not isinstance(raw, Mapping):
            raise ValueError(f"relations[{i}] must be a mapping")
        unknown = set(raw) - {"name", "collection", "direction", "weight",
                              "edge_filters", "vertex_filters", "neighbor_identity"}
        if unknown:
            raise ValueError(f"relations[{i}] has unknown keys {sorted(unknown)}")
        collection = raw.get("collection")
        if not collection:
            raise ValueError(f"relations[{i}] needs a collection")
        name = raw.get("name") or collection
        direction = raw.get("direction", "any")
        if direction not in DIRECTIONS:
            raise ValueError(f"relations[{i}].direction must be one of {DIRECTIONS}, got {direction!r}")
        weight = raw.get("weight", 1.0)
        if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
            raise ValueError(f"relations[{i}].weight must be a positive number, got {weight!r}")
        identity = raw.get("neighbor_identity")
        if identity is not None:
            validate_field_name(identity)
        out.append({
            "name": name, "collection": collection, "direction": direction,
            "weight": float(weight),
            "edge_filters": validate_field_filters(raw.get("edge_filters")) or {},
            "vertex_filters": validate_field_filters(raw.get("vertex_filters")) or {},
            "neighbor_identity": identity, "shorthand": False,
        })
    seen: Set[str] = set()
    for rel in out:
        validate_collection_name(rel["collection"])
        if rel["shorthand"]:
            continue
        if not _RELATION_NAME.match(rel["name"]):
            raise ValueError(f"relation name {rel['name']!r} must be letters, digits and underscores")
        if rel["name"] in seen:
            raise ValueError(f"relation name {rel['name']!r} is used twice")
        if rel["name"] in DEFAULT_FEATURES or rel["name"] == CONTEXT_FEATURE:
            raise ValueError(f"relation name {rel['name']!r} is a built-in graph feature")
        seen.add(rel["name"])
    return out


class GraphContextSimilarity:
    """Compute batched graph-evidence features for candidate pairs."""

    def __init__(
        self,
        db: Any,
        vertex_collection: str,
        edge_collections: Sequence[str] = (),
        *,
        max_hops: int = 2,
        features: Sequence[str] = DEFAULT_FEATURES,
        count_saturation: int = 5,
        relations: Optional[Sequence[Mapping[str, Any]]] = None,
        neighbor_identity: str = "_id",
    ) -> None:
        self.db = db
        self.vertex_collection = vertex_collection
        self.edge_collections = list(edge_collections)
        self.max_hops = int(max_hops)
        if not 1 <= self.max_hops <= MAX_HOPS:
            # 3 used to be accepted and silently walked as 2.
            raise ValueError(f"max_hops must be 1 or {MAX_HOPS}: longer paths are not walked")
        self.features = list(features)
        self.count_saturation = max(1, int(count_saturation))
        self.neighbor_identity = validate_field_name(neighbor_identity) if neighbor_identity != "_id" else "_id"
        self.relations = normalize_relations(self.edge_collections, relations)
        #: Explicit relations score individually; the edge_collections
        #: shorthand feeds only the original union features.
        self.scored_relations = [r for r in self.relations if not r["shorthand"]]
        self._tagged = bool(self.scored_relations) or self.neighbor_identity != "_id"

    def feature_field_names(self) -> List[str]:
        """The field-score keys this service contributes (namespaced)."""
        names = [FEATURE_PREFIX + f for f in self.features]
        if self.scored_relations:
            names += [FEATURE_PREFIX + r["name"] for r in self.scored_relations]
            names.append(FEATURE_PREFIX + CONTEXT_FEATURE)
        return names

    def _vid(self, key: str) -> str:
        return format_vertex_id(key, self.vertex_collection)

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def batch_fetch_neighbor_sets(self, keys: Iterable[str]) -> Dict[str, Set[Any]]:
        """Return ``{key: neighbours}`` for every key, one query per relation.

        A configured edge collection that does not exist raises: it used to be
        skipped with a debug message, and the relation it carried silently
        contributed nothing.
        """
        unique_keys = sorted({k for k in keys if k})
        cache: Dict[str, Set[Any]] = {k: set() for k in unique_keys}
        if not unique_keys:
            return cache
        by_vid = {self._vid(k): k for k in unique_keys}
        vids = list(by_vid)

        for rel in self.relations:
            if not self.db.has_collection(rel["collection"]):
                raise ValueError(
                    f"graph_context: edge collection {rel['collection']!r} "
                    f"(relation {rel['name']!r}) does not exist"
                )
            identity = rel["neighbor_identity"] or self.neighbor_identity
            sides = {"outbound": [("_from", "_to")], "inbound": [("_to", "_from")],
                     "any": [("_from", "_to"), ("_to", "_from")]}[rel["direction"]]
            for own, other in sides:
                for start in range(0, len(vids), _CHUNK):
                    for src, nid, ident in self._fetch(rel, own, other, identity, vids[start:start + _CHUNK]):
                        key = by_vid.get(src)
                        if key is None:
                            continue
                        if self._tagged:
                            cache[key].add((rel["name"], ident if ident is not None else nid, nid))
                        else:
                            cache[key].add(nid)
        return cache

    def _fetch(self, rel: Dict[str, Any], own: str, other: str, identity: str,
               vids: List[str]) -> List[Tuple[str, str, Any]]:
        """``(record id, neighbour id, neighbour identity)`` over one relation side.

        Reads the edge collection through its ``_from``/``_to`` index and the
        neighbour with ``DOCUMENT``, so no traversal and no ``WITH`` clause is
        needed, and a cluster deployment cannot reject it for an undeclared
        vertex collection. Filters are bound; field names were validated.
        """
        bind: Dict[str, Any] = {"@edges": rel["collection"], "vids": vids}
        edge_conds, edge_bind = build_aql_filter_conditions(
            rel["edge_filters"], var_name="e", bind_var_prefix="ef")
        vertex_conds, vertex_bind = build_aql_filter_conditions(
            rel["vertex_filters"], var_name="n", bind_var_prefix="vf")
        bind.update(edge_bind)
        bind.update(vertex_bind)
        need_doc = bool(vertex_conds) or identity != "_id"
        lines = [f"FOR e IN @@edges FILTER e.{own} IN @vids"]
        lines += [f"FILTER {c}" for c in edge_conds]
        if need_doc:
            lines.append(f"LET n = DOCUMENT(e.{other}) FILTER n != null")
            lines += [f"FILTER {c}" for c in vertex_conds]
            ident = "n._id" if identity == "_id" else f"n.{identity}"
        else:
            ident = f"e.{other}"
        lines.append(f"RETURN [e.{own}, e.{other}, {ident}]")
        return [tuple(row) for row in self.db.aql.execute(" ".join(lines), bind_vars=bind)]

    # ------------------------------------------------------------------
    # Pair features
    # ------------------------------------------------------------------

    @staticmethod
    def _ids(neighbours: Set[Any]) -> Set[str]:
        return {n[2] if isinstance(n, tuple) else n for n in neighbours}

    @staticmethod
    def _identities(neighbours: Set[Any], relation: Optional[str] = None) -> Set[Any]:
        if relation is None:
            return {n[1] if isinstance(n, tuple) else n for n in neighbours}
        return {n[1] for n in neighbours if isinstance(n, tuple) and n[0] == relation}

    def pair_features(
        self,
        key_a: str,
        key_b: str,
        cache: Dict[str, Set[Any]],
    ) -> Dict[str, Optional[float]]:
        """Graph feature scores for one pair, from a prefetched neighbour cache."""
        na = cache.get(key_a, set())
        nb = cache.get(key_b, set())
        ia, ib = self._identities(na), self._identities(nb)
        inter = ia & ib
        union = ia | ib

        out: Dict[str, Optional[float]] = {}
        if "shared_neighbor_count" in self.features:
            out[FEATURE_PREFIX + "shared_neighbor_count"] = min(
                len(inter), self.count_saturation
            ) / self.count_saturation
        if "neighbor_jaccard" in self.features:
            out[FEATURE_PREFIX + "neighbor_jaccard"] = (
                len(inter) / len(union) if union else 0.0
            )
        if "path_within_k" in self.features:
            # A direct edge (length 1) or a shared neighbour (length 2),
            # compared by vertex id: a path runs through documents.
            ids_a, ids_b = self._ids(na), self._ids(nb)
            direct = self._vid(key_b) in ids_a
            connected = direct or (self.max_hops >= 2 and bool(ids_a & ids_b))
            out[FEATURE_PREFIX + "path_within_k"] = 1.0 if connected else 0.0

        if self.scored_relations:
            total = weight = 0.0
            for rel in self.scored_relations:
                ra = self._identities(na, rel["name"])
                rb = self._identities(nb, rel["name"])
                if not ra and not rb:
                    score = None  # no evidence either way
                else:
                    score = len(ra & rb) / len(ra | rb)
                    total += rel["weight"] * score
                    weight += rel["weight"]
                out[FEATURE_PREFIX + rel["name"]] = score
            out[FEATURE_PREFIX + CONTEXT_FEATURE] = total / weight if weight else None
        return out
