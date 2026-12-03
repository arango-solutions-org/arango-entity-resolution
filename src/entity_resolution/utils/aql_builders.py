"""
AQL query builder helpers.

These utilities are intentionally pure and side-effect free so they can be reused
across strategies/services and unit tested easily.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .validation import validate_field_name


def declared_bind_vars(query: str, bind_vars: Dict[str, Any]) -> Dict[str, Any]:
    """Only the bind parameters ``query`` declares.

    ArangoDB rejects a parameter the query does not use (ERR 1552), so a shared
    bind-var dict cannot be passed to every query that draws on it. A key
    ``x`` is declared by ``@x``; a collection key ``@c`` by ``@@c``.
    """
    return {
        name: value
        for name, value in bind_vars.items()
        if re.search(rf"@{re.escape(name)}(?![A-Za-z0-9_])", query)
    }


def _normalize_bind_var_fragment(value: str) -> str:
    """
    Normalize an arbitrary string into a safe bind-var name fragment.

    AQL bind var identifiers must be [A-Za-z_][A-Za-z0-9_]*.
    """
    frag = re.sub(r"[^a-zA-Z0-9_]", "_", value)
    frag = re.sub(r"_+", "_", frag).strip("_")
    if not frag:
        frag = "field"
    if frag[0].isdigit():
        frag = f"f_{frag}"
    return frag


#: Every operator a blocking filter may use. A filter naming anything else is
#: rejected rather than skipped: a scope filter that is silently ignored lets
#: candidate pairs cross the scope it was meant to enforce.
FILTER_OPERATORS = ("not_null", "equals", "not_equal", "in", "min_length", "max_length", "contains", "regex")


def validate_field_filters(field_filters: Any) -> Dict[str, Dict[str, Any]]:
    """Check a ``{field: {operator: value}}`` filter spec and return it.

    Raises ``ValueError`` naming the problem: a spec that is not a mapping, a
    field whose filter is not a mapping, an invalid field name, or an operator
    outside :data:`FILTER_OPERATORS`.
    """
    if field_filters is None:
        return {}
    if not isinstance(field_filters, dict):
        raise ValueError(f"filters must be a mapping of field -> {{operator: value}}, got {type(field_filters).__name__}")
    for field_name, filters in field_filters.items():
        if not isinstance(filters, dict):
            raise ValueError(f"filter for field {field_name!r} must be a mapping of operator -> value")
        validate_field_name(field_name, allow_nested=True)
        unknown = sorted(set(filters) - set(FILTER_OPERATORS))
        if unknown:
            raise ValueError(
                f"unknown filter operator(s) {unknown} for field {field_name!r}; "
                f"supported: {', '.join(FILTER_OPERATORS)}"
            )
        if "in" in filters and not isinstance(filters["in"], (list, tuple)):
            raise ValueError(f"filter 'in' for field {field_name!r} must be a list")
        for op in ("min_length", "max_length"):
            if op in filters:
                value = filters[op]
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(
                        f"filter {op} for field {field_name!r} must be a non-negative integer, got {value!r}")
    return field_filters


def build_aql_filter_conditions(
    field_filters: Dict[str, Any],
    *,
    var_name: str,
    computed_field_map: Optional[Dict[str, str]] = None,
    bind_var_prefix: str = "filter",
    field_ref_fn: Optional[Any] = None,
) -> Tuple[List[str], Dict[str, Any]]:
    """
    Build AQL filter conditions using bind variables. The one filter builder:
    every blocking strategy and the ANN adapter call it.

    Args:
        field_filters: Filter specs keyed by field name; see
            :data:`FILTER_OPERATORS`. Validated by :func:`validate_field_filters`.
        var_name: AQL variable name to prefix document fields with (e.g. "d", "doc", "node").
        computed_field_map: Optional mapping of computed field name -> AQL reference (e.g. "_computed_zip5").
            When provided, filters for those fields will use the mapped reference instead of "{var_name}.{field}".
        bind_var_prefix: Prefix for generated bind variable names. Applying
            the same filters to two variables (both sides of a pair) with the
            same prefix yields the same bind names and values, which is safe.
        field_ref_fn: Optional callable mapping a field name to its AQL
            reference; overrides ``var_name`` and ``computed_field_map``.

    Operators:
        - not_null: bool
        - equals: any
        - not_equal: any | list[any]
        - in: list[any]
        - min_length: int (at least this many characters)
        - max_length: int
        - contains: str
        - regex: str

    Returns:
        (conditions, bind_vars). Values are always bind variables.
    """
    validate_field_filters(field_filters)
    computed_field_map = computed_field_map or {}
    conditions: List[str] = []
    bind_vars: Dict[str, Any] = {}
    used_frags: set[str] = set()

    for field_name, filters in (field_filters or {}).items():
        if field_ref_fn is not None:
            field_ref = field_ref_fn(field_name)
        elif field_name in computed_field_map:
            field_ref = computed_field_map[field_name]
        else:
            field_ref = f"{var_name}.{field_name}"
        base_frag = f"{bind_var_prefix}_{_normalize_bind_var_fragment(field_name)}"
        # Fields such as "addr.state" and "addr_state" normalise alike; number
        # the later one so neither value overwrites the other.
        frag, n = base_frag, 1
        while frag in used_frags:
            n += 1
            frag = f"{base_frag}_{n}"
        used_frags.add(frag)

        if filters.get("not_null"):
            conditions.append(f"{field_ref} != null")

        if "equals" in filters:
            bind_vars[f"{frag}_equals"] = filters["equals"]
            conditions.append(f"{field_ref} == @{frag}_equals")

        if "not_equal" in filters:
            values = filters["not_equal"]
            if not isinstance(values, list):
                values = [values]
            for idx, value in enumerate(values):
                bind_vars[f"{frag}_not_equal_{idx}"] = value
                conditions.append(f"{field_ref} != @{frag}_not_equal_{idx}")

        if "in" in filters:
            bind_vars[f"{frag}_in"] = list(filters["in"])
            conditions.append(f"{field_ref} IN @{frag}_in")

        if "min_length" in filters:
            bind_vars[f"{frag}_min_length"] = int(filters["min_length"])
            conditions.append(f"LENGTH({field_ref}) >= @{frag}_min_length")

        if "max_length" in filters:
            bind_vars[f"{frag}_max_length"] = int(filters["max_length"])
            conditions.append(f"LENGTH({field_ref}) <= @{frag}_max_length")

        if "contains" in filters:
            bind_vars[f"{frag}_contains"] = str(filters["contains"])
            conditions.append(f"CONTAINS({field_ref}, @{frag}_contains)")

        if "regex" in filters:
            bind_vars[f"{frag}_regex"] = str(filters["regex"])
            conditions.append(f"REGEX_TEST({field_ref}, @{frag}_regex)")

    return conditions, bind_vars

