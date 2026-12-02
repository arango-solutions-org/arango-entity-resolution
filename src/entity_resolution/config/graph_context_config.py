"""``similarity.graph_context``: relationship evidence for similarity scoring."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..similarity.graph_context import (
    CONTEXT_FEATURE,
    DEFAULT_FEATURES,
    FEATURE_PREFIX,
    MAX_HOPS,
    normalize_relations,
)
from ..utils.validation import validate_field_name

#: Graph-context feature names (Phase 3.1). Values are continuous scores in
#: [0, 1] so they enter the Fellegi-Sunter comparison vector like any other field.
GRAPH_CONTEXT_FEATURES = DEFAULT_FEATURES


class GraphContextConfig:
    """Relationship (graph) features for similarity scoring (plan 3.1).

    Adds graph evidence — shared neighbours and short-path connectivity over
    configured *non-similarity* edge collections (shared employer / address /
    device / phone, etc.) — as extra comparison fields.

    ``relations`` describe edges one at a time, each scored on its own as
    ``graph_<name>`` and combined by weight as ``graph_context``::

        graph_context:
          neighbor_identity: uri
          relations:
            - {name: parents, collection: subclass_of, direction: outbound, weight: 2,
               edge_filters: {expired: {equals: NEVER}}}
            - {name: properties, collection: rdfs_domain, direction: inbound}

    ``edge_collections`` is the original shorthand: undirected, unweighted,
    feeding only the union features in ``features``.
    """

    def __init__(
        self,
        edge_collections: Optional[List[str]] = None,
        max_hops: int = 2,
        features: Optional[List[str]] = None,
        count_saturation: int = 5,
        relations: Optional[List[Dict[str, Any]]] = None,
        neighbor_identity: str = "_id",
    ):
        self.edge_collections = list(edge_collections or [])
        self.max_hops = int(max_hops)
        # Omitted means the defaults; an explicit [] means none, so a
        # relations-only context does not also carry the union features.
        self.features = list(GRAPH_CONTEXT_FEATURES if features is None else features)
        # shared_neighbor_count is normalised to [0,1] by dividing by this cap.
        self.count_saturation = int(count_saturation)
        self.relations = [dict(r) if isinstance(r, dict) else r for r in (relations or [])]
        self.neighbor_identity = neighbor_identity or "_id"

    @property
    def enabled(self) -> bool:
        return bool(self.edge_collections or self.relations) and bool(
            self.features or self.relations
        )

    def feature_field_names(self) -> List[str]:
        """Every field-score key the configured context contributes."""
        names = [FEATURE_PREFIX + f for f in self.features]
        named = [r.get("name") or r.get("collection") for r in self.relations if isinstance(r, dict)]
        if named:
            names += [FEATURE_PREFIX + n for n in named] + [FEATURE_PREFIX + CONTEXT_FEATURE]
        return names

    @classmethod
    def from_dict(cls, config_dict: Optional[Dict[str, Any]]) -> Optional["GraphContextConfig"]:
        if not config_dict:
            return None
        return cls(
            edge_collections=config_dict.get("edge_collections", []),
            max_hops=config_dict.get("max_hops", 2),
            features=config_dict.get("features"),
            count_saturation=config_dict.get("count_saturation", 5),
            relations=config_dict.get("relations"),
            neighbor_identity=config_dict.get("neighbor_identity", "_id"),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "edge_collections": self.edge_collections,
            "max_hops": self.max_hops,
            "features": self.features,
            "count_saturation": self.count_saturation,
        }
        if self.relations:
            out["relations"] = [dict(r) for r in self.relations]
        if self.neighbor_identity != "_id":
            out["neighbor_identity"] = self.neighbor_identity
        return out

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.max_hops < 1 or self.max_hops > MAX_HOPS:
            # 3 used to be accepted and silently walked as 2.
            errors.append(
                f"similarity.graph_context.max_hops must be 1 or {MAX_HOPS}: "
                "path_within_k checks a direct edge and a shared neighbour"
            )
        unknown = set(self.features) - set(GRAPH_CONTEXT_FEATURES)
        if unknown:
            errors.append(
                f"similarity.graph_context.features has unknown entries {sorted(unknown)}; "
                f"valid: {', '.join(GRAPH_CONTEXT_FEATURES)}"
            )
        if self.count_saturation < 1:
            errors.append("similarity.graph_context.count_saturation must be >= 1")
        if self.neighbor_identity != "_id":
            try:
                validate_field_name(self.neighbor_identity)
            except ValueError as exc:
                errors.append(f"similarity.graph_context.neighbor_identity: {exc}")
        try:
            normalize_relations(self.edge_collections, self.relations)
        except ValueError as exc:
            errors.append(f"similarity.graph_context: {exc}")
        return errors
