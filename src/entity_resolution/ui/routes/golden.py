"""Golden record management endpoints."""

from __future__ import annotations

import logging

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request

from entity_resolution.ui.models.schemas import (
    GoldenApplyRequest,
    GoldenRecordPreviewRequest,
    SurvivorshipPreviewRequest,
)
from entity_resolution.utils.result_collections import cluster_collection_for

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/golden", tags=["golden"])


def _db(request: Request):
    return request.app.state.db


def _golden_collection(collection: str) -> str:
    return f"{collection}_golden_records"


@router.post("/{collection}/preview")
async def preview_merge(
    request: Request,
    collection: str,
    body: GoldenRecordPreviewRequest,
) -> Dict[str, Any]:
    """Preview a golden record merge without persisting."""
    from entity_resolution.mcp.tools.cluster import run_merge_entities
    from entity_resolution.ui.routes.collections import _conn_from_db
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    conn = _conn_from_db(db, request)

    return run_merge_entities(
        **conn,
        collection=collection,
        entity_keys=body.entity_keys,
        strategy=body.strategy,
    )


@router.post("/{collection}/merge")
async def merge_records(
    request: Request,
    collection: str,
    body: GoldenRecordPreviewRequest,
) -> Dict[str, Any]:
    """Execute a golden record merge and persist the result."""
    from entity_resolution.mcp.tools.cluster import run_merge_entities
    from entity_resolution.ui.routes.collections import _conn_from_db
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    db = _db(request)
    conn = _conn_from_db(db, request)

    result = run_merge_entities(
        **conn,
        collection=collection,
        entity_keys=body.entity_keys,
        strategy=body.strategy,
    )

    from entity_resolution.services.golden_record_persistence_service import (
        SYSTEM_FIELDS,
        golden_key_for,
        member_ids_for,
    )

    golden_coll_name = f"{collection}_golden_records"
    if not db.has_collection(golden_coll_name):
        db.create_collection(golden_coll_name)

    # The merge result is a copy of the canonical member, system fields
    # included, so it used to be stored under that MEMBER's _key: a third key
    # scheme, beside the persistence service's and the apply route's. Key it
    # like every other writer, and merge rather than replace so steward
    # overrides on an existing record survive.
    member_ids = member_ids_for(body.entity_keys, collection)
    golden = {k: v for k, v in result.get("golden_record", {}).items() if k not in SYSTEM_FIELDS}
    golden["_key"] = golden_key_for(member_ids)
    golden["memberIds"] = member_ids
    golden["memberKeys"] = list(body.entity_keys)
    golden["_merged_keys"] = body.entity_keys
    golden["_strategy"] = body.strategy
    db.collection(golden_coll_name).insert(golden, overwrite_mode="update")
    result["persisted"] = True
    result["golden_collection"] = golden_coll_name

    return result


@router.post("/{collection}/survivorship-preview")
async def survivorship_preview(
    request: Request,
    collection: str,
    body: SurvivorshipPreviewRequest,
) -> Dict[str, Any]:
    """Preview a golden record from member keys using a survivorship strategy.

    Uses the same per-field consolidation engine as the pipeline
    (``GoldenRecordPersistenceService``) and returns field-level provenance and
    the set of conflicting fields, plus the source records so the UI can offer
    per-field overrides. Nothing is persisted.
    """
    from entity_resolution.services.golden_record_persistence_service import (
        GoldenRecordPersistenceService,
    )
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    if not db.has_collection(collection):
        raise HTTPException(status_code=404, detail="Source collection not found")

    coll = db.collection(collection)
    member_docs = [coll.get(k) for k in body.member_keys]
    member_docs = [d for d in member_docs if d is not None]
    if not member_docs:
        raise HTTPException(status_code=404, detail="No source records found for member_keys")

    try:
        service = GoldenRecordPersistenceService(
            db=db,
            source_collection=collection,
            cluster_collection=cluster_collection_for(collection),
            golden_collection=_golden_collection(collection),
            resolved_edge_collection=f"{collection}_resolvedTo",
            include_provenance=True,
            merge_strategy=body.merge_strategy,
            field_strategies=body.field_strategies,
            recency_field=body.recency_field,
            source_field=body.source_field,
            source_priority=body.source_priority,
        )
        consolidated, provenance = service._consolidate(member_docs)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    conflicts = [f for f, p in provenance.items() if p.get("distinctValues", 1) > 1]
    return {
        "golden_record": consolidated,
        "provenance": provenance,
        "conflicts": conflicts,
        "sources": member_docs,
        "merged_keys": body.member_keys,
    }


@router.post("/{collection}/apply")
async def apply_golden_record(
    request: Request,
    collection: str,
    body: GoldenApplyRequest,
) -> Dict[str, Any]:
    """Persist a steward-edited golden record and write an audit entry."""
    from entity_resolution.services.curation_service import CurationService
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    db = _db(request)
    golden_coll = _golden_collection(collection)
    if not db.has_collection(golden_coll):
        db.create_collection(golden_coll)

    from datetime import datetime, timezone
    from entity_resolution.services.golden_record_persistence_service import (
        GOLDEN_METADATA_FIELDS,
        SYSTEM_FIELDS,
        golden_key_for,
        member_ids_for,
    )

    # The same key the persistence service gives this member set. This route
    # used to hash bare member keys, so every steward edit landed in a second
    # document no resolvedTo edge pointed at, and the record entities resolve
    # to kept the machine value.
    member_ids = member_ids_for(body.member_keys, collection)
    key = body.golden_key or golden_key_for(member_ids)

    coll = db.collection(golden_coll)
    before = coll.get(key)

    # The API accepts arbitrary domain fields, but never lets them replace the
    # golden record's own control metadata. Use the same denylist as persistence
    # so UI edits and pipeline rebuilds enforce one invariant.
    reserved_fields = SYSTEM_FIELDS | GOLDEN_METADATA_FIELDS
    clean_fields = {
        k: v
        for k, v in body.fields.items()
        if k not in reserved_fields and not k.startswith("_")
    }

    # Record the edit as an OVERRIDE as well as a flat value. The flat value is
    # what readers consume; the override is what survives the next pipeline run.
    # GoldenRecordPersistenceService recomputes every consolidated field and
    # merges it over the stored record, so a value written only in flat form is
    # silently reverted — while `editedBy` persists, leaving the record claiming
    # a human authored machine-generated values. Carrying prior overrides
    # forward keeps earlier corrections intact when a later edit touches only
    # some fields.
    prior_overrides = (before or {}).get("fieldOverrides") or {}
    if not isinstance(prior_overrides, dict):
        prior_overrides = {}
    prior_overrides = {
        k: v
        for k, v in prior_overrides.items()
        if k not in reserved_fields and not k.startswith("_")
    }
    field_overrides = {**prior_overrides, **clean_fields}

    doc = {
        **clean_fields,
        "_key": key,
        "memberIds": member_ids,
        "memberKeys": body.member_keys,
        "_merged_keys": body.member_keys,
        "stale": False,
        "editedBy": getattr(request.state, "reviewer", None) or "human",
        "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "manual_edit",
        "fieldOverrides": field_overrides,
        **({"mergeStrategy": body.merge_strategy} if body.merge_strategy else {}),
    }
    # Merge, not replace: the record usually came from the persistence service,
    # and a replace erased its cluster id, provenance and every other
    # consolidated field until the next pipeline run.
    coll.insert(doc, overwrite_mode="update")
    doc = {**(before or {}), **doc}  # what the update-mode write leaves stored

    actor = getattr(request.state, "reviewer", None) or "human"
    try:
        CurationService(db).record(
            actor=actor, action="golden_edit", collection=collection,
            entity_key=key, before=before, after=doc,
        )
    except Exception as exc:  # An audit gap must be visible: the mutation is allowed to proceed
        # (auditing must never block a steward action), but swallowing the
        # failure silently means an irreversible merge or golden-record edit
        # can lose its accountability record with no trace anywhere.
        logger.warning("Audit write failed for golden-record edit: %s", exc)

    return {"status": "ok", "golden_key": key, "golden_record": doc}


@router.get("/{collection}/{entity_key}")
async def get_golden_record(
    request: Request,
    collection: str,
    entity_key: str,
) -> Dict[str, Any]:
    """Retrieve a golden record by key."""
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)

    golden_coll_name = f"{collection}_golden_records"
    if not db.has_collection(golden_coll_name):
        raise HTTPException(status_code=404, detail="Golden record collection not found")

    doc = db.collection(golden_coll_name).get(entity_key)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"Golden record '{entity_key}' not found")

    return doc


@router.get("/{collection}/{entity_key}/provenance")
async def golden_provenance(
    request: Request,
    collection: str,
    entity_key: str,
) -> Dict[str, Any]:
    """Return source records and provenance for a golden record."""
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)

    golden_coll_name = f"{collection}_golden_records"
    if not db.has_collection(golden_coll_name):
        raise HTTPException(status_code=404, detail="Golden record collection not found")

    golden_doc = db.collection(golden_coll_name).get(entity_key)
    if golden_doc is None:
        raise HTTPException(status_code=404, detail=f"Golden record '{entity_key}' not found")

    from entity_resolution.services.golden_record_persistence_service import (
        GOLDEN_METADATA_FIELDS,
        SYSTEM_FIELDS,
    )

    # The Workbench's merge and apply routes record members in `_merged_keys`;
    # GoldenRecordPersistenceService, which builds every pipeline golden
    # record, records them in `memberKeys`/`memberIds`. Reading only
    # `_merged_keys` listed no source records for any pipeline-built record.
    merged_keys = (
        golden_doc.get("_merged_keys")
        or golden_doc.get("memberKeys")
        or [str(i).split("/", 1)[-1] for i in golden_doc.get("memberIds") or []]
    )
    source_docs: List[Dict[str, Any]] = []
    if db.has_collection(collection):
        coll = db.collection(collection)
        for key in merged_keys:
            doc = coll.get(key)
            if doc is not None:
                source_docs.append(doc)

    # The record's own values, without the metadata the persistence service
    # stores beside them, so a reader can show one without the other.
    fields = {
        k: v
        for k, v in golden_doc.items()
        if k not in SYSTEM_FIELDS and k not in GOLDEN_METADATA_FIELDS and not k.startswith("_")
    }
    field_provenance = golden_doc.get("fieldProvenance") or {}
    conflicts = sorted(
        f for f, p in field_provenance.items()
        if isinstance(p, dict) and (p.get("distinctValues") or 1) > 1
    )

    return {
        "golden_record": golden_doc,
        "fields": fields,
        "field_provenance": field_provenance,
        "conflicts": conflicts,
        "source_records": source_docs,
        "merged_keys": merged_keys,
    }
