"""What the pipeline writes on each similarity edge (``edges:`` in pipeline config)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ..utils.validation import validate_field_name

#: Attributes the edge writer or a steward verdict owns. Caller metadata that
#: reused one would overwrite a score or erase a verdict.
RESERVED_EDGE_FIELDS = frozenset({
    "similarity", "field_scores", "timestamp",
    "suppressed", "suppressed_by", "suppressed_at",
    "confirmed", "confirmed_by", "confirmed_at",
})


class EdgesConfig:
    """Edge metadata written by the pipeline.

    ``metadata`` is a fixed mapping stamped on every edge the run writes, such
    as ``{run_id: r42}``. ``include_field_scores`` adds the per-field
    similarity scores (``field_scores``) behind each edge's ``similarity``.
    Both used to be available only through ``SimilarityEdgeService`` called
    directly; the pipeline wrote ``similarity`` alone.
    """

    def __init__(self, metadata: Optional[Mapping[str, Any]] = None, include_field_scores: bool = False):
        self.metadata = dict(metadata or {})
        self.include_field_scores = bool(include_field_scores)

    @classmethod
    def from_dict(cls, config_dict: Optional[Mapping[str, Any]]) -> "EdgesConfig":
        config_dict = config_dict or {}
        return cls(
            metadata=config_dict.get("metadata"),
            include_field_scores=config_dict.get("include_field_scores", False),
        )

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if self.metadata:
            out["metadata"] = dict(self.metadata)
        if self.include_field_scores:
            out["include_field_scores"] = True
        return out

    def validate(self) -> List[str]:
        errors: List[str] = []
        for field in self.metadata:
            try:
                validate_field_name(field, allow_nested=False)
            except ValueError as exc:
                errors.append(f"edges.metadata: {exc}")
                continue
            if field.startswith("_") or field in RESERVED_EDGE_FIELDS:
                errors.append(
                    f"edges.metadata: {field!r} is written by the pipeline or by a "
                    "steward verdict and cannot be set as metadata"
                )
        return errors
