"""
``arangoimport`` helper for bulk-loading JSONL files into ArangoDB.

Consolidates the connection-args extraction previously scattered across
``AddressERService`` and ad-hoc migration scripts into a single reusable
function.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from typing import Any, Optional

from ..utils.constants import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_USERNAME, DEFAULT_DATABASE

logger = logging.getLogger(__name__)

_CREATED_RE = re.compile(r"created:\s*(\d+)")
_ERRORS_RE = re.compile(r"errors:\s*(\d+)")
_IGNORED_RE = re.compile(r"ignored:\s*(\d+)")
_UPDATED_RE = re.compile(r"updated:\s*(\d+)")

#: Environment variable that carries the password to an ``arangoimport`` child
#: process. ArangoDB's client tools replace ``@NAME@`` in an option value with
#: the variable ``NAME`` from their own environment.
ARANGOIMPORT_PASSWORD_ENV = "AER_ARANGOIMPORT_PASSWORD"


def arangoimport_password_args(password: str) -> tuple[list[str], dict[str, str]]:
    """Return the password option and environment for an ``arangoimport`` call.

    The command line of a running process is visible to every user on the
    machine (``ps``), so the password must not appear in it. The option passes
    ``@AER_ARANGOIMPORT_PASSWORD@`` instead, and the returned environment, a
    copy of this process's with that variable set, carries the value. A
    process's environment is readable only by its owner and root.

    Returns
    -------
    tuple
        ``(argv_fragment, env)``: extend the command with ``argv_fragment``
        and pass ``env=env`` to :func:`subprocess.run`.
    """
    env = dict(os.environ)
    env[ARANGOIMPORT_PASSWORD_ENV] = password or ""
    return ["--server.password", f"@{ARANGOIMPORT_PASSWORD_ENV}@"], env


def _connection_args_from_db(db: Any) -> dict[str, str]:
    """Read the server, credentials and database from a python-arango database.

    python-arango exposes no public accessor for the host URL or the password,
    so this reads the connection's ``_hosts`` and ``_auth``/``_password``.
    ``tests/test_arangoimport_helper.py`` constructs real python-arango
    connections, so a python-arango release that renames them fails there
    rather than here.

    Raises
    ------
    ValueError
        If *db* is not a python-arango database, or it authenticates with a
        superuser token, which ``arangoimport`` cannot use.
    """
    conn = getattr(db, "conn", None) or getattr(db, "_conn", None)
    hosts = getattr(conn, "_hosts", None)
    if not hosts or not isinstance(hosts, (list, tuple)):
        raise ValueError(
            "Cannot read the server address from the database object "
            f"({type(db).__name__}); pass connection_args explicitly."
        )
    if len(hosts) > 1:
        logger.info("Database has %d hosts; arangoimport uses the first", len(hosts))

    auth = getattr(conn, "_auth", None)
    if isinstance(auth, tuple) and len(auth) == 2:  # BasicConnection
        username, password = auth
    elif getattr(conn, "_password", None) is not None:  # JwtConnection
        username, password = conn._username, conn._password
    else:
        raise ValueError(
            "The database connection has no username and password (it uses a "
            "token), and arangoimport needs both; pass connection_args explicitly."
        )

    return {
        "endpoint": str(hosts[0]).rstrip("/"),
        "username": str(username),
        "password": "" if password is None else str(password),
        "database": db.name,
    }


def get_arangoimport_connection_args(
    db: Any = None,
) -> dict[str, str]:
    """Return the ArangoDB connection parameters for ``arangoimport``.

    With *db*, every value comes from that python-arango database: the import
    goes to the same server, as the same user, as the caller's own connection.
    Environment variables do not override it, because an ``ARANGO_HOST`` meant
    for something else would send the import to a different server than the
    caller is reading from.

    Without *db*, the values come from environment variables (``ARANGO_HOST``,
    ``ARANGO_PORT``, ``ARANGO_USERNAME``, ``ARANGO_PASSWORD``,
    ``ARANGO_DATABASE`` and their ``ARANGO_DB_*``/``ARANGO_ROOT_*`` aliases),
    then the defaults (``localhost:8529``, ``root``, empty password,
    ``_system``).

    Returns
    -------
    dict
        Keys: ``endpoint``, ``username``, ``password``, ``database``.

    Raises
    ------
    ValueError
        If *db* is given but its connection cannot be read; see
        :func:`_connection_args_from_db`. Guessing would import into
        whichever server the defaults point at.
    """
    if db is not None:
        return _connection_args_from_db(db)

    host = os.getenv("ARANGO_HOST", os.getenv("ARANGO_DB_HOST", DEFAULT_HOST))
    port = int(os.getenv("ARANGO_PORT", os.getenv("ARANGO_DB_PORT", str(DEFAULT_PORT))))
    username = os.getenv("ARANGO_USERNAME", os.getenv("ARANGO_ROOT_USERNAME", DEFAULT_USERNAME))
    password = os.getenv("ARANGO_PASSWORD", os.getenv("ARANGO_ROOT_PASSWORD", ""))
    database = os.getenv("ARANGO_DATABASE", os.getenv("ARANGO_DB_NAME", DEFAULT_DATABASE))

    return {
        "endpoint": f"http://{host}:{port}",
        "username": username,
        "password": password,
        "database": database,
    }


def arangoimport_jsonl(
    file_path: str,
    collection: str,
    db: Any = None,
    connection_args: Optional[dict[str, str]] = None,
    collection_type: str = "document",
    on_duplicate: str = "replace",
    threads: int = 4,
    arangoimport_bin: str = "arangoimport",
    timeout: int = 3600,
) -> dict[str, int]:
    """Run ``arangoimport`` on a JSONL file.

    Parameters
    ----------
    file_path : str
        Path to the ``.jsonl`` file.
    collection : str
        Target collection name.
    db : Any
        Optional python-arango database; the import goes to the same server,
        user and database (see :func:`get_arangoimport_connection_args`).
    connection_args : dict | None
        Explicit ``{endpoint, username, password, database}``; takes priority
        over *db*.
    collection_type : str
        ``"document"`` or ``"edge"``.
    on_duplicate : str
        ``"replace"``, ``"update"``, ``"ignore"``, or ``"error"``.
    threads : int
        Number of import threads.
    arangoimport_bin : str
        Path or name of the ``arangoimport`` binary.
    timeout : int
        Subprocess timeout in seconds.

    Returns
    -------
    dict
        ``{created, errors, ignored, updated}``.

    Raises
    ------
    FileNotFoundError
        If the ``arangoimport`` binary cannot be found.
    subprocess.CalledProcessError
        If ``arangoimport`` exits with a non-zero status.
    """
    if shutil.which(arangoimport_bin) is None:
        raise FileNotFoundError(
            f"'{arangoimport_bin}' not found on PATH. "
            "Install ArangoDB client tools or set arangoimport_bin."
        )

    args = connection_args or get_arangoimport_connection_args(db)

    password_args, env = arangoimport_password_args(args["password"])
    cmd = [
        arangoimport_bin,
        "--server.endpoint", args["endpoint"],
        "--server.username", args["username"],
        *password_args,
        "--server.database", args["database"],
        "--collection", collection,
        "--type", "jsonl",
        "--file", str(file_path),
        "--create-collection", "false",
        "--on-duplicate", on_duplicate,
        "--threads", str(threads),
    ]

    if collection_type == "edge":
        cmd.extend(["--create-collection-type", "edge"])

    logger.info(
        "Running arangoimport: collection=%s type=%s file=%s",
        collection,
        collection_type,
        file_path,
    )

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
        env=env,
    )

    output = result.stdout + "\n" + result.stderr

    def _parse(pattern: re.Pattern[str]) -> int:
        m = pattern.search(output)
        return int(m.group(1)) if m else 0

    stats = {
        "created": _parse(_CREATED_RE),
        "errors": _parse(_ERRORS_RE),
        "ignored": _parse(_IGNORED_RE),
        "updated": _parse(_UPDATED_RE),
    }

    logger.info("arangoimport result: %s", stats)
    return stats
