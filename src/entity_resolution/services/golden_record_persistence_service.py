"""
Golden record persistence service.

Persists GoldenRecord documents and resolvedTo edges from cluster outputs.

Design goals:
- Generic (no domain-specific schema assumptions)
- Deterministic / idempotent reruns (safe to run multiple times)
- Works on ArangoDB single server and cluster/managed (AMP)
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from arango.database import StandardDatabase

from ..utils.graph_utils import extract_key_from_vertex_id, format_vertex_id
from ..utils.scope import record_in_scope_conditions, validate_scope


SYSTEM_FIELDS = {"_key", "_id", "_rev", "_from", "_to"}

#: Golden-record metadata that must never be supplied by a source document or a
#: steward override. Consolidated values used to be spread LAST into the golden
#: document, so a source column named ``method``, ``stale`` or ``clusterSize``
#: silently overwrote the record's own metadata — and those are plausible real
#: column names (payment method, shipping method). Overwriting ``method`` breaks
#: manual-edit detection; overwriting ``sourceClusterHash`` or ``stale`` breaks
#: staleness detection. These names are excluded from consolidation and the
#: metadata is written last so it always wins.
GOLDEN_METADATA_FIELDS = {
    "clusterId",
    "clusterSize",
    "memberIds",
    "memberKeys",
    "sourceClusterHash",
    "stale",
    "staleReason",
    "staleAt",
    "runId",
    "updatedAt",
    "method",
    "mergeStrategy",
    "fieldProvenance",
    "fieldOverrides",
    "editedBy",
    "resolutionScope",
}

MERGE_STRATEGIES = ("field_voting", "most_complete", "most_recent", "source_priority")


def member_ids_for(member_keys: Sequence[str], source_collection: str) -> List[str]:
    """Vertex ids for member keys; values that are already ids pass through."""
    return [str(k) if "/" in str(k) else format_vertex_id(str(k), source_collection) for k in member_keys]


def golden_key_for(member_ids: Sequence[str]) -> str:
    """The one key a golden record has, derived from its members' vertex ids.

    Every writer must use this. The Workbench's apply route used to hash bare
    member keys instead, so a steward's correction landed in a second document
    that no ``resolvedTo`` edge pointed at, while the record entities actually
    resolve to kept the machine value. Pass ids, not keys: use
    :func:`member_ids_for` when all you have are keys.
    """
    return hashlib.md5("|".join(sorted(member_ids)).encode("utf-8")).hexdigest()


class GoldenRecordPersistenceService:
    """
    Persist GoldenRecord vertices + resolvedTo edges from clusters.

    Inputs:
    - `source_collection`: the entity collection being resolved (e.g. Person)
    - `cluster_collection`: output of WCCClusteringService (docs with `members` / `member_keys`)

    Outputs:
    - `golden_collection`: golden record vertices (default "golden_records")
    - `resolved_edge_collection`: edges from source -> golden (default "resolvedTo")

    To make the records editable in the Steward Workbench, pass
    ``golden_collection=f"{source_collection}_golden_records"``, the name its
    routes read and write. Keys come from :func:`golden_key_for`, which the
    Workbench also uses, so a steward's edit lands on the record entities resolve
    to. Each run also removes ``resolvedTo`` edges and flags ``stale`` the golden
    records that no current cluster produced.

    Survivorship: `merge_strategy` selects how conflicting field values are
    resolved, with optional per-field overrides via `field_strategies`:
    - "field_voting" (default): most frequent value, tie-break longest string
    - "most_complete": longest / most informative value
    - "most_recent": value from the member doc with the latest `recency_field`
    - "source_priority": value from the doc whose `source_field` value ranks
      earliest in `source_priority`
    """

    def __init__(
        self,
        db: StandardDatabase,
        source_collection: str,
        cluster_collection: str,
        golden_collection: str = "golden_records",
        resolved_edge_collection: str = "resolvedTo",
        include_fields: Optional[Sequence[str]] = None,
        include_provenance: bool = False,
        merge_strategy: str = "field_voting",
        field_strategies: Optional[Dict[str, str]] = None,
        recency_field: Optional[str] = None,
        source_field: Optional[str] = None,
        source_priority: Optional[Sequence[str]] = None,
        scope: Optional[Dict[str, Any]] = None,
    ):
        self.db = db
        #: ``{field: value}``: build golden records from this scope's clusters
        #: only, and retire only this scope's records and edges. Unscoped, a
        #: run treats every cluster of the source collection as its own.
        self.scope = validate_scope(scope)
        self.source_collection_name = source_collection
        self.cluster_collection_name = cluster_collection
        self.golden_collection_name = golden_collection
        self.resolved_edge_collection_name = resolved_edge_collection
        self.include_fields = list(include_fields) if include_fields else None
        self.include_provenance = include_provenance

        self.merge_strategy = merge_strategy
        self.field_strategies = dict(field_strategies) if field_strategies else {}
        self.recency_field = recency_field
        self.source_field = source_field
        self.source_priority = list(source_priority) if source_priority else []

        used_strategies = {self.merge_strategy, *self.field_strategies.values()}
        unknown = used_strategies - set(MERGE_STRATEGIES)
        if unknown:
            raise ValueError(
                f"Unknown merge strategy {sorted(unknown)}; "
                f"valid strategies: {', '.join(MERGE_STRATEGIES)}"
            )
        if "most_recent" in used_strategies and not self.recency_field:
            raise ValueError("merge_strategy 'most_recent' requires recency_field")
        if "source_priority" in used_strategies and not (
            self.source_field and self.source_priority
        ):
            raise ValueError(
                "merge_strategy 'source_priority' requires source_field and source_priority"
            )

        if not self.db.has_collection(self.golden_collection_name):
            self.db.create_collection(self.golden_collection_name, edge=False)
        if not self.db.has_collection(self.resolved_edge_collection_name):
            self.db.create_collection(self.resolved_edge_collection_name, edge=True)

        self.source_collection = self.db.collection(self.source_collection_name)
        self.cluster_collection = self.db.collection(self.cluster_collection_name)
        self.golden_collection = self.db.collection(self.golden_collection_name)
        self.resolved_edge_collection = self.db.collection(self.resolved_edge_collection_name)

    def run(
        self,
        run_id: Optional[str] = None,
        min_cluster_size: int = 2,
        method: str = "golden_record_persistence",
    ) -> Dict[str, Any]:
        """
        Create/update GoldenRecords and resolvedTo edges.

        Returns summary counts only (safe for logs).
        """
        rid = run_id or datetime.now(timezone.utc).isoformat(timespec="seconds")

        clusters_processed = 0
        golden_upserted = 0
        edges_upserted = 0

        golden_docs: List[Dict[str, Any]] = []
        resolved_edges: List[Dict[str, Any]] = []

        for cluster in self._clusters():
            member_ids = self._get_cluster_member_ids(cluster)
            if len(member_ids) < min_cluster_size:
                continue

            clusters_processed += 1
            member_docs = self._fetch_member_docs(member_ids)
            if not member_docs:
                continue

            golden_key = self._golden_key(member_ids)
            golden_id = f"{self.golden_collection_name}/{golden_key}"

            consolidated, provenance = self._consolidate(member_docs)

            # Re-apply steward field overrides on top of the recomputed values.
            # Without this, a rerun silently reverts every manual correction:
            # overwrite_mode="update" merges the freshly consolidated fields over
            # the stored ones, so an analyst-supplied value is replaced by the
            # machine's choice. Worse, `editedBy` is not recomputed and therefore
            # survives, leaving a record that claims a human authored values the
            # pipeline actually produced.
            #
            # This mirrors how pairwise adjudication already works: a verdict
            # lives on the edge as suppressed/confirmed and re-clustering honours
            # it, rather than being recomputed away.
            overrides = self._load_field_overrides(golden_key)
            for field, value in overrides.items():
                consolidated[field] = value
                if self.include_provenance:
                    provenance[field] = {
                        "strategy": "manual_override",
                        "chosenFrom": "steward",
                        "distinctValues": 1,
                        "sources": 1,
                    }

            member_keys = [extract_key_from_vertex_id(mid) for mid in member_ids]
            # Consolidated values first, metadata second: metadata must win any
            # name collision (see GOLDEN_METADATA_FIELDS).
            golden_doc: Dict[str, Any] = {
                **consolidated,
                "_key": golden_key,
                "clusterId": cluster.get("cluster_id", cluster.get("_key")),
                "clusterSize": len(member_ids),
                "memberIds": list(member_ids),
                "memberKeys": member_keys,
                # Content hash of the source cluster's members. When the cluster
                # later changes, this no longer matches any live cluster and the
                # record can be detected as stale (see FeedbackApplicationService).
                "sourceClusterHash": self.cluster_hash(member_keys),
                "stale": False,
                "runId": rid,
                "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "method": method,
                "mergeStrategy": self.merge_strategy,
            }
            if self.scope:
                golden_doc["resolutionScope"] = dict(self.scope)
            if self.include_provenance:
                golden_doc["fieldProvenance"] = provenance

            golden_docs.append(golden_doc)

            for mid in member_ids:
                resolved_edges.append(
                    {
                        "_key": self._edge_key(mid, golden_id),
                        "_from": mid,
                        "_to": golden_id,
                        "runId": rid,
                        "method": method,
                        "inferred": True,
                        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }
                )

        if golden_docs:
            # Update semantics => safe reruns (refresh metadata, no duplicates).
            self.golden_collection.insert_many(golden_docs, overwrite_mode="update")
            golden_upserted = len(golden_docs)

        if resolved_edges:
            # Deterministic keys + ignore => idempotent edge creation.
            self.resolved_edge_collection.insert_many(resolved_edges, overwrite_mode="ignore")
            edges_upserted = len(resolved_edges)

        edges_removed, flagged_stale = self._retire_superseded(
            {d["_key"] for d in golden_docs}, {e["_key"] for e in resolved_edges}
        )

        return {
            "clusters_processed": clusters_processed,
            "golden_records_upserted": golden_upserted,
            "resolved_edges_upserted": edges_upserted,
            "resolved_edges_removed": edges_removed,
            "golden_records_flagged_stale": flagged_stale,
        }

    def _clusters(self):
        """The clusters this run builds from: all, or those of its scope."""
        if not self.scope:
            return iter(self.cluster_collection)
        return self.db.aql.execute(
            "FOR c IN @@clusters FILTER c.scope == @scope RETURN c",
            bind_vars={"@clusters": self.cluster_collection_name, "scope": self.scope},
        )

    def _scope_filters(self, bind_vars: Dict[str, Any]) -> Tuple[str, str]:
        """AQL filters limiting retirement to this run's scope.

        An edge belongs to the scope when its source record does. A golden
        record does when it is stamped with the scope, or is unstamped and its
        first member is a record in the scope, which covers records written
        before the scope was configured.
        """
        if not self.scope:
            return "", ""
        bind_vars["scope"] = self.scope
        record = " AND ".join(record_in_scope_conditions("r", self.scope, bind_vars))
        first = " AND ".join(record_in_scope_conditions("m", self.scope, bind_vars))
        edge_filter = (
            "FILTER (LET r = DOCUMENT(e._from) RETURN r != null AND " + record + ")[0]"
        )
        golden_filter = (
            "FILTER g.resolutionScope == @scope OR (g.resolutionScope == null AND "
            "(LET m = DOCUMENT(FIRST(g.memberIds || [])) RETURN m != null AND " + first + ")[0])"
        )
        return edge_filter, golden_filter

    def _retire_superseded(self, live_golden_keys: set, live_edge_keys: set) -> Tuple[int, int]:
        """Bring the graph in line with the clusters as they are now.

        Upserting alone is idempotent only while clusters never change. When one
        did, the old golden record stayed, its members kept their edges to it,
        and they gained edges to the new one: a record resolved to two entities,
        and a record removed from a cluster still resolved to it.

        Edges from this source collection that no live cluster produced are
        removed. Golden records built from this source collection that no live
        cluster produced are flagged ``stale``, not deleted, because they may
        carry steward overrides and an audit history. This is the convention
        FeedbackApplicationService already uses for a cluster changed by a verdict.
        """
        prefix = f"{self.source_collection_name}/"
        scope_binds: Dict[str, Any] = {}
        edge_scope, golden_scope = self._scope_filters(scope_binds)
        superseded_edges = [
            key for key in self.db.aql.execute(
                "FOR e IN @@edges FILTER STARTS_WITH(e._from, @prefix) " + edge_scope + " RETURN e._key",
                bind_vars={"@edges": self.resolved_edge_collection_name, "prefix": prefix,
                           **{k: v for k, v in scope_binds.items() if k != "scope"}},
            )
            if key not in live_edge_keys
        ]
        if superseded_edges:
            self.resolved_edge_collection.delete_many([{"_key": k} for k in superseded_edges])

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        orphaned = [
            key for key in self.db.aql.execute(
                """
                FOR g IN @@golden
                    FILTER g.stale != true
                    FILTER LENGTH(FOR m IN (g.memberIds || []) FILTER STARTS_WITH(m, @prefix) LIMIT 1 RETURN 1) > 0
                    """ + golden_scope + """
                    RETURN g._key
                """,
                bind_vars={"@golden": self.golden_collection_name, "prefix": prefix, **scope_binds},
            )
            if key not in live_golden_keys
        ]
        if orphaned:
            self.golden_collection.update_many([
                {"_key": k, "stale": True, "staleAt": now,
                 "staleReason": "no current cluster has this member set"}
                for k in orphaned
            ])
        return len(superseded_edges), len(orphaned)

    def _load_field_overrides(self, golden_key: str) -> Dict[str, Any]:
        """Steward-supplied field values that must outlive a rebuild.

        Stored as ``fieldOverrides`` on the golden record itself, so they travel
        with the entity and are keyed by the same deterministic cluster hash. A
        cluster whose membership changes gets a different key and therefore does
        not inherit overrides from a different entity — which is the correct
        behaviour, and the staleness flag already surfaces that case.
        """
        try:
            existing = self.golden_collection.get(golden_key)
        except Exception:
            return {}
        if not existing:
            return {}
        overrides = existing.get("fieldOverrides")
        if not isinstance(overrides, dict):
            return {}
        return {
            field: value
            for field, value in overrides.items()
            if field not in SYSTEM_FIELDS
            and field not in GOLDEN_METADATA_FIELDS
            and not field.startswith("_")
        }

    def _get_cluster_member_ids(self, cluster: Dict[str, Any]) -> List[str]:
        """
        Extract member vertex IDs from a cluster doc.

        Supports:
        - `members`: list of vertex ids (preferred, produced by WCCClusteringService)
        - `member_keys`: list of keys (will be formatted into vertex ids)
        """
        members = cluster.get("members")
        if isinstance(members, list) and members:
            out: List[str] = []
            for m in members:
                s = str(m)
                out.append(s if "/" in s else format_vertex_id(s, self.source_collection_name))
            return out

        member_keys = cluster.get("member_keys")
        if isinstance(member_keys, list) and member_keys:
            return [format_vertex_id(str(k), self.source_collection_name) for k in member_keys]

        return []

    def _fetch_member_docs(self, member_ids: Sequence[str]) -> List[Dict[str, Any]]:
        docs: List[Dict[str, Any]] = []
        for vid in member_ids:
            key = extract_key_from_vertex_id(vid)
            try:
                d = self.source_collection.get(key)
            except Exception:
                d = None
            if d:
                d.setdefault("_id", format_vertex_id(key, self.source_collection_name))
                docs.append(d)
        return docs

    def _golden_key(self, member_ids: Sequence[str]) -> str:
        return golden_key_for(member_ids)

    @staticmethod
    def cluster_hash(member_keys: Sequence[str]) -> str:
        """Order-independent content hash of a cluster's member keys.

        Stamped on each golden record and recomputed by the feedback service
        to detect when a golden record's source cluster has changed.
        """
        return hashlib.md5("|".join(sorted(member_keys)).encode("utf-8")).hexdigest()

    def _edge_key(self, from_id: str, to_id: str) -> str:
        # Deterministic, order-independent.
        a, b = (from_id, to_id) if from_id < to_id else (to_id, from_id)
        return hashlib.md5(f"{a}->{b}".encode("utf-8")).hexdigest()

    def _consolidate(self, member_docs: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Per-field consolidation using the configured survivorship strategy
        (with per-field overrides), with optional provenance.
        """
        all_fields = set()
        for d in member_docs:
            all_fields.update(d.keys())

        fields = [
            f for f in all_fields
            if f not in SYSTEM_FIELDS
            and f not in GOLDEN_METADATA_FIELDS
            and not f.startswith("_")
        ]
        if self.include_fields:
            allowed = set(self.include_fields)
            fields = [f for f in fields if f in allowed]

        consolidated: Dict[str, Any] = {}
        provenance: Dict[str, Any] = {}

        for field in fields:
            # (value, source_id, owning_doc) for every doc that has the field
            vals: List[Tuple[Any, str, Dict[str, Any]]] = []
            for d in member_docs:
                v = d.get(field)
                if v is None:
                    continue
                if isinstance(v, str) and not v.strip():
                    continue
                vals.append((v, d.get("_id") or d.get("_key") or "unknown", d))

            if not vals:
                continue

            strategy = self.field_strategies.get(field, self.merge_strategy)
            chosen, chosen_from = self._apply_strategy(strategy, vals)
            consolidated[field] = chosen

            if self.include_provenance:
                distinct = len(set(repr(v) for v, _, _ in vals))
                provenance[field] = {
                    "distinctValues": distinct,
                    "sources": len({src for _, src, _ in vals}),
                    "chosenFrom": chosen_from,
                    "strategy": strategy,
                }

        return consolidated, provenance

    def _apply_strategy(
        self, strategy: str, vals: List[Tuple[Any, str, Dict[str, Any]]]
    ) -> Tuple[Any, str]:
        """Resolve one field's conflicting values; returns (value, source_id)."""
        if strategy == "most_complete":
            v, src, _ = max(vals, key=lambda t: len(str(t[0])))
            return v, src

        if strategy == "most_recent":
            with_ts = [t for t in vals if t[2].get(self.recency_field) is not None]
            if with_ts:
                # ISO-8601 strings and numeric epochs both order correctly via str()
                v, src, _ = max(with_ts, key=lambda t: str(t[2][self.recency_field]))
                return v, src
            return self._field_voting(vals)

        if strategy == "source_priority":
            rank = {s: i for i, s in enumerate(self.source_priority)}
            ranked = [t for t in vals if t[2].get(self.source_field) in rank]
            if ranked:
                v, src, _ = min(ranked, key=lambda t: rank[t[2][self.source_field]])
                return v, src
            return self._field_voting(vals)

        return self._field_voting(vals)

    @staticmethod
    def _field_voting(vals: List[Tuple[Any, str, Dict[str, Any]]]) -> Tuple[Any, str]:
        """Most frequent value (by repr), tie-break by longest string."""
        counts: Dict[str, int] = {}
        for v, _, _ in vals:
            counts[repr(v)] = counts.get(repr(v), 0) + 1
        max_count = max(counts.values())
        top = [v for v, _, _ in vals if counts.get(repr(v), 0) == max_count]

        chosen = top[0]
        if isinstance(chosen, str) and len(top) > 1:
            chosen = max(top, key=lambda x: len(x))

        chosen_from = next((src for v, src, _ in vals if v == chosen), "unknown")
        return chosen, chosen_from

