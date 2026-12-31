"""Run scope: resolving one slice of a shared collection at a time.

A *scope* is a mapping of record fields to the values that identify one slice
of a collection, for example ``{"ontology_id": "onto_a"}``. A consumer that
keeps many slices in one collection (arango-ontoextract keeps every ontology in
one) resolves one at a time, and a run for one slice must neither read another
slice's records nor overwrite its clusters.

Membership is decided by the *records*, never by a stamp on the edge: an edge
is in scope when both of its endpoint records carry the scope's values. Verdict
edges written by the Steward Workbench, and edges written before a scope was
configured, carry no stamp, and they still have to split or join clusters.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .validation import validate_field_name

#: Scope values must be plain scalars: they are compared for equality and
#: written into cluster keys.
_SCALAR_TYPES = (str, int, float, bool)


def validate_scope(scope: Any) -> Optional[Dict[str, Any]]:
    """Return ``scope`` as a dict, or ``None`` when unset; raise if malformed."""
    if scope is None:
        return None
    if not isinstance(scope, Mapping):
        raise ValueError(f"scope must be a mapping of field to value, got {type(scope).__name__}")
    if not scope:
        return None
    out: Dict[str, Any] = {}
    for field, value in scope.items():
        validate_field_name(field)
        if field.startswith("_"):
            raise ValueError(f"scope field {field!r}: system attributes cannot define a scope")
        if not isinstance(value, _SCALAR_TYPES):
            raise ValueError(
                f"scope value for {field!r} must be a string, number or boolean, "
                f"got {type(value).__name__}"
            )
        out[field] = value
    return out


def scope_slug(scope: Mapping[str, Any], max_length: int = 120) -> str:
    """A key-safe rendering of the scope's values, in field order."""
    raw = "_".join(str(scope[f]) for f in sorted(scope))
    slug = re.sub(r"[^A-Za-z0-9_\-]", "-", raw).strip("-") or "scope"
    return slug[:max_length]


def cluster_key_for(member_keys: Sequence[str], scope: Optional[Mapping[str, Any]] = None) -> str:
    """The stable key of a cluster: who is in it, and which scope it belongs to.

    The member hash is the one ``FeedbackApplicationService`` has always used,
    so a pipeline run and a steward's re-cluster agree on the key of the same
    cluster and replace each other's document instead of duplicating it.
    """
    digest = hashlib.md5("|".join(sorted(member_keys)).encode("utf-8")).hexdigest()[:24]
    prefix = scope_slug(scope) if scope else "c"
    return f"{prefix}_{digest}"


def record_in_scope_conditions(
    var: str, scope: Mapping[str, Any], bind_vars: Dict[str, Any], prefix: str = "scope"
) -> List[str]:
    """AQL conditions that hold when the record bound to ``var`` is in scope.

    Values are bound and field names validated here, so a caller that builds
    a backend directly cannot pass an unchecked name into the query. The same
    bind names are reused for every variable, so a query that checks both
    endpoints of an edge declares each value once.
    """
    scope = validate_scope(scope) or {}
    conditions = []
    for i, field in enumerate(sorted(scope)):
        name = f"{prefix}_{i}"
        bind_vars[name] = scope[field]
        conditions.append(f"{var}.{field} == @{name}")
    return conditions


#: What a record id starts with when the code that wrote it was given no
#: collection. Pipelines before 3.11.0 wrote every edge and cluster this way.
PLACEHOLDER_PREFIX = "vertices/"


def own_id_prefixes(vertex_collection: str) -> List[str]:
    """How the ids of a collection's records may start.

    The placeholder counts as the collection's own: nothing says whose it is,
    and leaving it out would empty the clusters of a database that has not run
    ``scripts/migrations/002_repoint_vertices_edges.py``.
    """
    return [f"{vertex_collection}/", PLACEHOLDER_PREFIX]


def active_edges_query(
    edge_collection: str,
    vertex_collection: Optional[str],
    scope: Optional[Mapping[str, Any]],
    bind_vars: Dict[str, Any],
    tail: str = "RETURN [e._from, e._to]",
) -> str:
    """The query every clustering path uses to read the edges it may follow.

    That is every edge without a "not a match" verdict whose two records are both
    in ``vertex_collection``. Edge collections get shared (through 3.16 the
    pipeline's default was one name for every collection), and clusters are lists of bare keys, so
    following another collection's edges clustered this collection's unrelated
    records that happened to have the same keys. :func:`own_id_prefixes` says
    which ids count. Only with no ``vertex_collection`` is every active edge read.

    Scoped, both records must also be in scope. The scoped form
    starts from the in-scope records, so each edge is read once through the
    edge index on ``_from``, and resolves the other endpoint with ``DOCUMENT``.
    ``tail`` is what to do with each edge ``e``, such as a ``RETURN``.
    """
    bind_vars["@edges"] = edge_collection
    if not scope:
        ours = ""
        if vertex_collection:
            bind_vars["own_prefixes"] = own_id_prefixes(vertex_collection)
            ours = "AND STARTS_WITH(e._from, @own_prefixes) AND STARTS_WITH(e._to, @own_prefixes) "
        return f"FOR e IN @@edges FILTER e.suppressed != true {ours}{tail}"
    if not vertex_collection:
        raise ValueError("a scoped clustering run needs vertex_collection to resolve edge endpoints")
    bind_vars["@vertices"] = vertex_collection
    bind_vars["vertex_prefix"] = f"{vertex_collection}/"
    here = " AND ".join(record_in_scope_conditions("v", scope, bind_vars))
    there = " AND ".join(record_in_scope_conditions("o", scope, bind_vars))
    return (
        "FOR v IN @@vertices FILTER " + here + " "
        "FOR e IN @@edges FILTER e._from == v._id AND e.suppressed != true "
        "AND STARTS_WITH(e._to, @vertex_prefix) "
        "LET o = DOCUMENT(e._to) FILTER " + there + " " + tail
    )
