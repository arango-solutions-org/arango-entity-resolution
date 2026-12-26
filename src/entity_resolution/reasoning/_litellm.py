"""LiteLLM, imported without letting it read a ``.env`` file.

On import LiteLLM loads the nearest ``.env`` into ``os.environ``, unless
``LITELLM_MODE`` says production. Importing this package was therefore enough to
put a project's ``ARANGO_ENDPOINT`` and credentials into the process, and a
connection meant for one server could go to another. The mode is set for the
import alone; a ``LITELLM_MODE`` you set yourself is left as it is.
"""

from __future__ import annotations

import os

_unset = "LITELLM_MODE" not in os.environ
if _unset:
    os.environ["LITELLM_MODE"] = "PRODUCTION"
try:
    import litellm
finally:
    if _unset:
        os.environ.pop("LITELLM_MODE", None)

__all__ = ["litellm"]
