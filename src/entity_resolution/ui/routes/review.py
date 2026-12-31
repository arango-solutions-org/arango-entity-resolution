"""Review queue and human correction endpoints."""

from __future__ import annotations

import logging

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request, Response

from entity_resolution.ui.models.schemas import BatchVerdictRequest, VerdictRequest
from entity_resolution.utils.result_collections import cluster_collection_for, edge_collection_for

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/review", tags=["review"])


def _db(request: Request):
    return request.app.state.db


def _feedback_collection(collection: str) -> str:
    return f"{collection}_llm_feedback"


@router.get("/{collection}")
async def list_verdicts(
    request: Request,
    collection: str,
    status: Optional[str] = None,
    min_score: Optional[float] = None,
    max_score: Optional[float] = None,
    source: Optional[str] = None,
    sort_by: str = "score",
    sort_order: str = "asc",
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """List verdicts from FeedbackStore, filterable by decision status and score range."""
    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    fb_coll = _feedback_collection(collection)

    if not db.has_collection(fb_coll):
        return {"verdicts": [], "total": 0, "offset": offset, "limit": limit}

    store = FeedbackStore(db, collection=fb_coll)

    # FeedbackStore.query_verdicts handles filtering, sorting, and pagination in
    # AQL and returns {"items", "total", "limit", "offset"}.
    result = store.query_verdicts(
        status=status,
        score_min=min_score,
        score_max=max_score,
        source=source,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )

    return {
        "verdicts": result.get("items", []),
        "total": result.get("total", 0),
        "offset": result.get("offset", offset),
        "limit": result.get("limit", limit),
    }


@router.get("/{collection}/stats")
async def verdict_stats(request: Request, collection: str) -> Dict[str, Any]:
    """Verdict counts by decision type."""
    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    fb_coll = _feedback_collection(collection)

    if not db.has_collection(fb_coll):
        return {"by_decision": [], "total": 0, "pending": 0, "resolved": 0}

    store = FeedbackStore(db, collection=fb_coll)
    # One definition of "pending" for every view (dashboard, sidebar badge,
    # review page): model verdicts no person has confirmed or corrected.
    return {**store.stats(), **store.review_counts()}


@router.get("/{collection}/pair/{key_a}/{key_b}")
async def pair_comparison(
    request: Request,
    collection: str,
    key_a: str,
    key_b: str,
) -> Dict[str, Any]:
    """Full pair comparison with field-level scoring and document data."""
    from entity_resolution.mcp.tools.entity import run_explain_match
    from entity_resolution.ui.routes.collections import _conn_from_db
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    conn = _conn_from_db(db, request)

    explanation = run_explain_match(
        **conn,
        collection=collection,
        key_a=key_a,
        key_b=key_b,
    )

    coll = db.collection(collection)
    doc_a = coll.get(key_a)
    doc_b = coll.get(key_b)

    return {
        "explanation": explanation,
        "doc_a": doc_a,
        "doc_b": doc_b,
    }


@router.post("/{collection}/pair/{key_a}/{key_b}/verdict")
async def submit_verdict(
    request: Request,
    collection: str,
    key_a: str,
    key_b: str,
    body: VerdictRequest,
) -> Dict[str, Any]:
    """Record a human correction for a pair and apply it to the graph.

    The verdict is persisted (for threshold optimization) and then applied:
    a ``no_match`` suppresses the similarity edge, a ``match`` confirms it, and
    the affected connected component is re-clustered. ``clusters_changed`` lets
    the frontend invalidate its cluster caches.
    """
    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.services.curation_service import CurationService
    from entity_resolution.services.feedback_application_service import (
        FeedbackApplicationError,
        FeedbackApplicationService,
    )
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    db = _db(request)
    fb_coll = _feedback_collection(collection)
    store = FeedbackStore(db, collection=fb_coll)
    actor = getattr(request.state, "reviewer", None) or "human"

    # Persist the verdict (training data for threshold optimization).
    doc_key = store.record_human_correction(
        key_a=key_a,
        key_b=key_b,
        correct_decision=body.decision,
        confidence=body.confidence if body.confidence is not None else 1.0,
        reviewer=actor,
    )

    # Audit the verdict (attribution trail).
    try:
        CurationService(db).record(
            actor=actor,
            action="verdict",
            collection=collection,
            entity_key=doc_key,
            after={"key_a": key_a, "key_b": key_b, "decision": body.decision},
        )
    except Exception as exc:
        # The verdict still applies — auditing must never block a steward
        # action — but a swallowed failure would let an adjudication lose its
        # accountability record with no trace anywhere.
        logger.warning("Audit write failed for verdict %s/%s: %s", key_a, key_b, exc)

    # Apply it to the similarity graph and re-cluster the affected component.
    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    cluster_coll = resolve_collection_name(request, cluster_collection_for(collection))
    golden_coll = resolve_collection_name(request, f"{collection}_golden_records")

    response: Dict[str, Any] = {"status": "ok", "verdict_key": doc_key}

    if db.has_collection(edge_coll):
        applier = FeedbackApplicationService(
            db=db,
            edge_collection=edge_coll,
            vertex_collection=collection,
            cluster_collection=cluster_coll,
            golden_collection=golden_coll,
        )
        try:
            result = applier.apply_and_recluster(
                key_a, key_b, body.decision, actor=actor
            )
            response["applied"] = result["verdict"]["action"]
            response["clusters_changed"] = result["recluster"]["cluster_keys"]
            response["recluster"] = result["recluster"]
        except FeedbackApplicationError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
    else:
        response["applied"] = None
        response["clusters_changed"] = []

    return response


@router.post("/{collection}/batch-verdict")
async def batch_verdict(
    request: Request,
    collection: str,
    body: BatchVerdictRequest,
) -> Dict[str, Any]:
    """Apply many verdicts in one call (bulk actions from the review queue).

    Each verdict is persisted and applied to the graph exactly like the
    single-pair endpoint; results are aggregated and every applied pair writes
    its own audit row. Per-pair failures (e.g. lock contention) are reported
    without aborting the batch.
    """
    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.services.curation_service import CurationService
    from entity_resolution.services.feedback_application_service import (
        FeedbackApplicationError,
        FeedbackApplicationService,
    )
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    for v in body.verdicts:
        if v.decision not in ("match", "no_match"):
            raise HTTPException(status_code=422, detail="decision must be match or no_match")

    db = _db(request)
    fb_coll = _feedback_collection(collection)
    store = FeedbackStore(db, collection=fb_coll)
    curation = CurationService(db)
    actor = getattr(request.state, "reviewer", None) or "human"

    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    cluster_coll = resolve_collection_name(request, cluster_collection_for(collection))
    golden_coll = resolve_collection_name(request, f"{collection}_golden_records")
    applier = None
    if db.has_collection(edge_coll):
        applier = FeedbackApplicationService(
            db=db, edge_collection=edge_coll, vertex_collection=collection,
            cluster_collection=cluster_coll, golden_collection=golden_coll,
        )

    results: List[Dict[str, Any]] = []
    clusters_changed: set = set()
    applied_count = 0
    for v in body.verdicts:
        doc_key = store.record_human_correction(
            key_a=v.key_a, key_b=v.key_b, correct_decision=v.decision,
            confidence=v.confidence if v.confidence is not None else 1.0, reviewer=actor,
        )
        try:
            curation.record(actor=actor, action="verdict", collection=collection,
                            entity_key=doc_key,
                            after={"key_a": v.key_a, "key_b": v.key_b, "decision": v.decision})
        except Exception as exc:
            logger.warning(
                "Audit write failed for batch verdict %s/%s: %s", v.key_a, v.key_b, exc
            )
        if applier is None:
            results.append({"key_a": v.key_a, "key_b": v.key_b, "applied": None})
            continue
        try:
            r = applier.apply_and_recluster(v.key_a, v.key_b, v.decision, actor=actor)
            clusters_changed.update(r["recluster"]["cluster_keys"])
            applied_count += 1
            results.append({"key_a": v.key_a, "key_b": v.key_b, "applied": r["verdict"]["action"]})
        except FeedbackApplicationError as exc:
            results.append({"key_a": v.key_a, "key_b": v.key_b, "error": str(exc)})

    return {
        "status": "ok",
        "count": len(results),
        "applied": applied_count,
        "clusters_changed": sorted(clusters_changed),
        "results": results,
    }


@router.get("/{collection}/export.csv")
async def export_verdicts_csv(
    request: Request,
    collection: str,
    status: Optional[str] = None,
    source: Optional[str] = None,
    min_score: Optional[float] = None,
    max_score: Optional[float] = None,
) -> Response:
    """Export the (filtered) review queue as CSV."""
    import csv
    import io

    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    fb_coll = _feedback_collection(collection)

    columns = ["key_a", "key_b", "score", "decision", "confidence", "source", "reviewer", "ts"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    if db.has_collection(fb_coll):
        store = FeedbackStore(db, collection=fb_coll)
        result = store.query_verdicts(
            status=status, score_min=min_score, score_max=max_score,
            source=source, limit=100000, offset=0,
        )
        for row in result.get("items", []):
            writer.writerow({c: row.get(c) for c in columns})

    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={collection}_review.csv"},
    )


@router.post("/{collection}/optimize")
async def optimize_thresholds(
    request: Request, collection: str
) -> Dict[str, Any]:
    """Choose the review band from people's verdicts, and use it on the next run.

    Through 3.15.0 this fitted a band to every stored verdict, the model's own
    included, so it tuned the band to agree with the model it routes pairs to;
    and it saved nothing, so the button changed nothing. It now derives the
    band with :func:`select_review_band` from human verdicts only (the
    narrowest band holding 80% of the matcher's errors among them), declines
    with a reason when there are too few, and otherwise writes the band into
    the latest pipeline run's config.
    """
    from entity_resolution.learning.review_band import (
        labelled_scores_from_feedback,
        select_review_band,
    )
    from entity_resolution.reasoning.feedback import FeedbackStore
    from entity_resolution.ui.routes.metrics import (
        latest_run_for_collection,
        persist_run_thresholds,
        run_thresholds,
    )
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    db = _db(request)
    run = latest_run_for_collection(db, collection)
    from entity_resolution.utils.constants import DEFAULT_SIMILARITY_THRESHOLD

    # The threshold the matcher decides at: errors are judged against it.
    threshold = (run_thresholds(run)["threshold"] if run else None) or DEFAULT_SIMILARITY_THRESHOLD
    fb_coll = _feedback_collection(collection)
    scores, labels = (
        labelled_scores_from_feedback(FeedbackStore(db, collection=fb_coll))
        if db.has_collection(fb_coll) else ({}, {})
    )
    selection = select_review_band(scores, labels, threshold)
    result: Dict[str, Any] = {
        **selection.to_dict(),
        "human_verdicts": len(labels),
        "match_threshold": threshold,
        "applied": False,
        "run_id": run["_key"] if run else None,
    }
    if selection.method != "labelled_errors":
        return result
    if run is None:
        result["warning"] = "No pipeline run found to apply the band to. Run a pipeline first."
        return result
    persist_run_thresholds(
        db, request, collection, run, low=selection.low, high=selection.high,
        action="optimize_review_band",
    )
    result["applied"] = True
    return result


@router.get("/{collection}/thresholds")
async def current_thresholds(
    request: Request, collection: str
) -> Dict[str, Any]:
    """The review band the next pipeline run will use, and where it came from.

    ``source`` is ``configured`` when the latest run's config sets the band
    (Optimize Thresholds or the Threshold Tuner wrote it, or the config did),
    else ``default``: the unmeasured 0.55-0.80. Through 3.15.0 this re-fitted a
    band from stored verdicts on every call and reported that, though no run
    ever used it.
    """
    from entity_resolution.learning.review_band import DEFAULT_REVIEW_BAND
    from entity_resolution.ui.routes.metrics import latest_run_for_collection, run_thresholds
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    run = latest_run_for_collection(db, collection)
    configured = run_thresholds(run) if run else {}
    low, high = configured.get("low_threshold"), configured.get("high_threshold")
    if low is None or high is None:
        return {"low_threshold": DEFAULT_REVIEW_BAND[0], "high_threshold": DEFAULT_REVIEW_BAND[1],
                "source": "default", "run_id": run["_key"] if run else None}
    return {"low_threshold": low, "high_threshold": high, "source": "configured", "run_id": run["_key"]}
