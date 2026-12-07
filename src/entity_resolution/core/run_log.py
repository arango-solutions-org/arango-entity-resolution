"""The pipeline run log the Workbench reads.

A run started from the Workbench's Pipeline page, or by ``arango-er demo``, is
recorded here: its config, status, result and stage progress events. The
Pipeline page lists it, the dashboard shows recent runs, and the WebSocket
streams its progress. Kept apart from the web routes so recording a run does
not need the UI extra.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict

#: Run log collection. It must not start with an underscore: ArangoDB reserves
#: that for system collections, and creating "_er_pipeline_runs" failed with
#: ERR 1208 on the first run in every database, so no deployment can hold data
#: under the old name.
RUNS_COLLECTION = "er_pipeline_runs"
_RUNS_COLLECTION = RUNS_COLLECTION


def start_run_record(db, config_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Record a pipeline run as started. Returns the run record."""
    run_meta: Dict[str, Any] = {
        "_key": str(uuid.uuid4()),
        "status": "running",
        "config": config_dict,
        "started_at": time.time(),
        "completed_at": None,
        "result": None,
        "error": None,
        # Stage progress events appended during the run; streamed by the WS.
        "progress_events": [],
    }
    if not db.has_collection(_RUNS_COLLECTION):
        db.create_collection(_RUNS_COLLECTION)
    db.collection(_RUNS_COLLECTION).insert(run_meta)
    return run_meta


def execute_recorded_run(db, run_id: str, config_dict: Dict[str, Any]) -> None:
    """Run the pipeline and record its outcome on the run record."""
    from entity_resolution.config.er_config import ERPipelineConfig
    from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline

    def on_progress(event: Dict[str, Any]) -> None:
        # Persist each stage event so the WebSocket can stream it to the UI.
        _append_event(db, run_id, event)

    try:
        er_config = ERPipelineConfig.from_dict(config_dict)
        pipeline = ConfigurableERPipeline(db=db, config=er_config)
        result = pipeline.run(on_progress=on_progress)

        _update_run(db, run_id, status="completed", result=result)
    except Exception as exc:
        _update_run(db, run_id, status="failed", error=str(exc))


def _append_event(db, run_id: str, event: Dict[str, Any]) -> None:
    """Atomically append a progress event to the run document."""
    if not db.has_collection(_RUNS_COLLECTION):
        return
    try:
        db.aql.execute(
            """
            FOR r IN @@coll
                FILTER r._key == @key
                UPDATE r WITH {
                    progress_events: PUSH(r.progress_events != null ? r.progress_events : [], @event)
                } IN @@coll
            """,
            bind_vars={"@coll": _RUNS_COLLECTION, "key": run_id, "event": event},
        )
    except Exception:
        pass


def _update_run(db, run_id: str, **fields: Any) -> None:
    """Patch a pipeline run document."""
    fields["completed_at"] = time.time()
    if db.has_collection(_RUNS_COLLECTION):
        try:
            db.collection(_RUNS_COLLECTION).update({"_key": run_id, **fields})
        except Exception:
            pass
