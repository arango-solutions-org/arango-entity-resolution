"""Pipeline execution and status endpoints."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from entity_resolution.core.run_log import (  # noqa: F401  (RUNS_COLLECTION: metrics.py, ws.py)
    RUNS_COLLECTION,
    execute_recorded_run,
    start_run_record,
)
from entity_resolution.ui.models.schemas import PipelineRunRequest, PipelineRunResponse

_RUNS_COLLECTION = RUNS_COLLECTION

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


def _db(request: Request):
    return request.app.state.db


@router.get("/status/{collection}")
async def pipeline_status(
    request: Request,
    collection: str,
    edge_collection: str | None = None,
) -> Dict[str, Any]:
    """Collection status: document count, edges, clusters."""
    from entity_resolution.utils.pipeline_utils import count_inferred_edges
    from entity_resolution.utils.validation import validate_collection_name

    validate_collection_name(collection)
    db = _db(request)

    edge_coll = edge_collection or f"{collection}_similarity_edges"
    total_docs = db.collection(collection).count() if db.has_collection(collection) else 0

    edge_stats: Dict[str, Any] = {}
    if db.has_collection(edge_coll):
        try:
            edge_stats = count_inferred_edges(db, edge_collection=edge_coll)
        except Exception as exc:
            edge_stats = {"error": str(exc)}

    cluster_coll = f"{collection}_clusters"
    cluster_count = 0
    if db.has_collection(cluster_coll):
        try:
            cluster_count = db.collection(cluster_coll).count()
        except Exception:
            pass

    return {
        "collection": collection,
        "total_documents": total_docs,
        "edge_collection": edge_coll,
        "edge_stats": edge_stats,
        "cluster_collection": cluster_coll,
        "cluster_count": cluster_count,
    }


@router.get("/history")
async def pipeline_history(
    request: Request,
    limit: int = 20,
    offset: int = 0,
) -> Dict[str, Any]:
    """Query pipeline run history from the er_pipeline_runs collection."""
    db = _db(request)

    if not db.has_collection(_RUNS_COLLECTION):
        return {"runs": [], "total": 0}

    count_cursor = db.aql.execute(
        "FOR r IN @@coll COLLECT WITH COUNT INTO n RETURN n",
        bind_vars={"@coll": _RUNS_COLLECTION},
    )
    total = list(count_cursor)[0]

    cursor = db.aql.execute(
        """
        FOR r IN @@coll
            SORT r.started_at DESC
            LIMIT @offset, @limit
            RETURN r
        """,
        bind_vars={"@coll": _RUNS_COLLECTION, "offset": offset, "limit": limit},
    )
    return {"runs": list(cursor), "total": total}


@router.post("/run")
async def run_pipeline(
    request: Request,
    body: PipelineRunRequest,
    background_tasks: BackgroundTasks,
) -> PipelineRunResponse:
    """Start a pipeline run in the background. Returns a run_id."""
    if request.app.state.readonly:
        raise HTTPException(status_code=403, detail="Read-only mode")

    db = _db(request)
    run_meta = start_run_record(db, body.config)
    run_id = run_meta["_key"]

    request.app.state.pipeline_runs[run_id] = run_meta

    background_tasks.add_task(execute_recorded_run, db, run_id, body.config)

    return PipelineRunResponse(run_id=run_id, status="running")
