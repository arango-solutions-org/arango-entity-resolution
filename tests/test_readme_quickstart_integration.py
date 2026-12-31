"""The README's "Try it in five minutes" snippet runs and prints what it promises.

It is the first code most visitors copy, and it has to work from a bare
`pip install`: it creates its own data, so nothing from the repository is
needed. This runs the snippet as printed against the test server. The one line
that connects to `localhost:8529` is swapped for the test database handle, and
its text is checked instead, so a changed host or password is still noticed.
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
CONNECT = (
    'db = ArangoClient(hosts="http://localhost:8529").db("_system", '
    'username="root", password="letmein")'
)
# The collections the snippet writes: its own, and the pipeline's defaults.
WRITES = ("customers", "customers_similarity_edges", "customers_clusters")


def _snippet() -> str:
    section = README.split("### Try it in five minutes", 1)[1].split("\n### ", 1)[0]
    (code,) = re.findall(r"```python\n(.*?)```", section, re.S)
    return code


def test_the_five_minute_quickstart_resolves_what_it_says(db_connection) -> None:
    code = _snippet()
    assert CONNECT in code, "the snippet's connection line changed; update this test with it"
    for name in WRITES:
        if db_connection.has_collection(name):
            db_connection.delete_collection(name)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(code.replace(CONNECT, "db = __test_db__"), "README quick start", "exec"),
                 {"__test_db__": db_connection})
    finally:
        for name in WRITES:
            if db_connection.has_collection(name):
                db_connection.delete_collection(name)
    clusters = sorted(out.getvalue().split("\n"))
    assert [c for c in clusters if c] == ["['1', '2', '3']", "['4', '5']"]
    # The comment beside the print tells the reader what to expect.
    assert "# ['1', '2', '3'] and ['4', '5']" in code
