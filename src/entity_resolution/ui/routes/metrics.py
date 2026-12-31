"""Evaluation-metrics endpoints (plan 1.2): threshold sweep + cluster quality."""

from __future__ import annotations

import logging

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from entity_resolution.ui.models.schemas import ApplyThresholdRequest
from entity_resolution.ui.routes.pipeline import RUNS_COLLECTION as _RUNS_COLLECTION
from entity_resolution.utils.result_collections import cluster_collection_for, edge_collection_for

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


def _db(request: Request):
    return request.app.state.db


@router.get("/{collection}/threshold-sweep")
async def threshold_sweep(
    request: Request,
    collection: str,
    truth_collection: str = Query(..., description="Ground-truth pair collection."),
    thresholds: Optional[str] = Query(
        None, description="Optional comma-separated threshold grid (else exact curve)."
    ),
) -> Dict[str, Any]:
    """Precision/recall/F1 across thresholds for scored edges vs labeled pairs."""
    from entity_resolution.services.evaluation_service import EvaluationService
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    validate_collection_name(truth_collection)
    db = _db(request)
    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    if not db.has_collection(edge_coll) or not db.has_collection(truth_collection):
        raise HTTPException(status_code=404, detail="Edge or truth collection not found")

    grid: Optional[List[float]] = None
    if thresholds:
        try:
            grid = [float(x) for x in thresholds.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(status_code=400, detail="thresholds must be comma-separated floats")

    service = EvaluationService(db, edge_collection=edge_coll)
    return service.threshold_sweep(truth_collection, thresholds=grid)


@router.get("/{collection}/cluster-quality")
async def cluster_quality(
    request: Request,
    collection: str,
    min_coherence: float = Query(0.5, ge=0.0, le=1.0),
) -> Dict[str, Any]:
    """Unsupervised per-cluster coherence metrics over the similarity graph."""
    from entity_resolution.services.evaluation_service import EvaluationService
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    cluster_coll = resolve_collection_name(request, cluster_collection_for(collection))
    if not db.has_collection(edge_coll) or not db.has_collection(cluster_coll):
        raise HTTPException(status_code=404, detail="Edge or cluster collection not found")

    service = EvaluationService(db, edge_collection=edge_coll)
    return service.cluster_quality(cluster_coll, min_coherence=min_coherence)


@router.get("/{collection}/score-distribution")
async def score_distribution(
    request: Request,
    collection: str,
    bucket: float = Query(0.05, gt=0.0, le=1.0),
) -> Dict[str, Any]:
    """Histogram of non-suppressed similarity-edge scores (for the tuner)."""
    from entity_resolution.services.evaluation_service import EvaluationService
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    if not db.has_collection(edge_coll):
        return {"buckets": [], "bucket": bucket}
    service = EvaluationService(db, edge_collection=edge_coll)
    return {"buckets": service.score_distribution(bucket=bucket), "bucket": bucket}


@router.get("/{collection}/boundary-pairs")
async def boundary_pairs(
    request: Request,
    collection: str,
    score: float = Query(..., ge=0.0, le=1.0),
    window: float = Query(0.05, gt=0.0, le=1.0),
    limit: int = Query(10, ge=1, le=100),
) -> Dict[str, Any]:
    """Candidate pairs with an edge score within ``window`` of ``score``."""
    from entity_resolution.services.evaluation_service import EvaluationService
    from entity_resolution.ui.routes.collections import resolve_collection_name
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)
    edge_coll = resolve_collection_name(request, edge_collection_for(collection))
    if not db.has_collection(edge_coll):
        return {"pairs": []}
    service = EvaluationService(db, edge_collection=edge_coll)
    return {"pairs": service.boundary_pairs(score, window=window, limit=limit)}


def latest_run_for_collection(db, collection: str) -> Optional[Dict[str, Any]]:
    """Most recent er_pipeline_runs doc whose config targets ``collection``.

    The config loader reads the collection from ``collection_name``; this
    matched only ``collection`` through 3.15.0, so it found no run made from a
    real config and the Threshold Tuner's apply always answered 404.
    """
    if not db.has_collection(_RUNS_COLLECTION):
        return None
    cursor = db.aql.execute(
        "FOR r IN @@coll SORT r.started_at DESC RETURN r",
        bind_vars={"@coll": _RUNS_COLLECTION},
    )
    for run in cursor:
        cfg = run.get("config") or {}
        er = cfg.get("entity_resolution", cfg)
        if isinstance(er, dict) and collection in (er.get("collection_name"), er.get("collection")):
            return run
    return None


def run_thresholds(run: Dict[str, Any]) -> Dict[str, Any]:
    """The match threshold and review band a run's config sets (None if unset)."""
    cfg = run.get("config") or {}
    er = cfg.get("entity_resolution", cfg)
    return {
        "threshold": (er.get("similarity") or {}).get("threshold"),
        "low_threshold": (er.get("active_learning") or {}).get("low_threshold"),
        "high_threshold": (er.get("active_learning") or {}).get("high_threshold"),
    }


def persist_run_thresholds(
    db, request: Request, collection: str, run: Dict[str, Any], *,
    threshold: Optional[float] = None, low: Optional[float] = None,
    high: Optional[float] = None, action: str = "apply_threshold",
) -> Dict[str, Any]:
    """Write thresholds into a run's config, so the next run from it uses them.

    Audited. Shared by the Threshold Tuner's apply and the review page's
    Optimize Thresholds. Returns the thresholds after the write.
    """
    from entity_resolution.services.curation_service import CurationService

    cfg = run.get("config") or {}
    er = cfg.get("entity_resolution", cfg)
    before = run_thresholds(run)
    if threshold is not None:
        er.setdefault("similarity", {})["threshold"] = threshold
    if low is not None:
        er.setdefault("active_learning", {})["low_threshold"] = low
    if high is not None:
        er.setdefault("active_learning", {})["high_threshold"] = high
    after = run_thresholds({"config": cfg})
    db.collection(_RUNS_COLLECTION).update({"_key": run["_key"], "config": cfg})

    actor = getattr(request.state, "reviewer", None) or "human"
    try:
        CurationService(db).record(
            actor=actor, action=action, collection=collection,
            entity_key=run["_key"], before=before, after=after,
        )
    except Exception as exc:  # An audit gap must be visible: the mutation is allowed to proceed
        # (auditing must never block a steward action), but swallowing the
        # failure silently means an irreversible merge or golden-record edit
        # can lose its accountability record with no trace anywhere.
        logger.warning("Audit write failed for threshold change: %s", exc)
    return after


@router.post("/{collection}/apply-threshold")
async def apply_threshold(
    request: Request,
    collection: str,
    body: ApplyThresholdRequest,
) -> Dict[str, Any]:
    """Persist chosen thresholds to the run config (audited).

    Writes ``similarity.threshold`` and/or ``active_learning.low/high_threshold``
    into the target pipeline-run config. Because Fellegi-Sunter posteriors are
    stored as the edge ``similarity``, the tuner histogram and these thresholds
    share one scale — no separate score↔posterior band remap is needed.
    """
    from entity_resolution.utils.validation import validate_collection_name

    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    validate_collection_name(collection)
    db = _db(request)

    if body.run_id:
        run = None
        if db.has_collection(_RUNS_COLLECTION):
            run = db.collection(_RUNS_COLLECTION).get(body.run_id)
    else:
        run = latest_run_for_collection(db, collection)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail="No pipeline run found to apply thresholds to. Run a pipeline first.",
        )

    after = persist_run_thresholds(
        db, request, collection, run,
        threshold=body.threshold, low=body.low_threshold, high=body.high_threshold,
    )
    return {"status": "ok", "run_id": run["_key"], "thresholds": after}
