"""A demo of entity resolution on fictional multi-source company data.

``arango-er demo`` loads the data into a database of its own, resolves it, and
opens the Workbench on the result. See :mod:`.runner` and :mod:`.dataset`.
"""

from .dataset import LOOKALIKES, SINGLETONS, demo_ground_truth, demo_records
from .runner import (
    DEMO_DATABASE,
    DEMO_MARKER,
    check_demo_database,
    demo_pipeline_config,
    detect_ollama_model,
    load_demo,
    pin_connection_env,
    resolve_demo,
    start_demo_container,
)

__all__ = [
    "DEMO_DATABASE",
    "DEMO_MARKER",
    "LOOKALIKES",
    "SINGLETONS",
    "check_demo_database",
    "demo_ground_truth",
    "demo_pipeline_config",
    "demo_records",
    "detect_ollama_model",
    "load_demo",
    "pin_connection_env",
    "resolve_demo",
    "start_demo_container",
]
