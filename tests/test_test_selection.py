"""Which run each test belongs to, and which database it may borrow.

CI runs ``-m unit`` and ``-m integration``. A test in neither never runs there,
and a test that needs a database inside the unit run makes that run depend on
Docker. Both happened while the marker was guessed from words in the test's name.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import conftest
import pytest

REPO = Path(__file__).resolve().parent.parent


def _selected(expression: str, *files: str) -> set[str]:
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=",
         "-p", "no:cacheprovider", "-m", expression, *(f"tests/{f}" for f in files)],
        cwd=REPO, capture_output=True, text=True, timeout=120, env=dict(os.environ),
    ).stdout
    return {line.split("::", 1)[1] for line in out.splitlines() if "::" in line}


def test_a_name_containing_benchmark_does_not_leave_the_unit_run() -> None:
    selected = _selected("unit", "test_published_results_conformance.py", "test_runtime_benchmark_service.py")
    assert "test_readme_performance_table_matches_artifact" in selected
    assert "test_run_benchmark_rejects_invalid_repeats" in selected


def test_a_test_that_needs_the_database_is_an_integration_test_wherever_it_lives() -> None:
    files = ("test_ann_adapter.py", "test_field_scoring_options.py", "test_multi_strategy_blocking.py")
    database_tests = {
        "TestANNAdapterInit::test_init_defaults",
        "test_zero_and_false_are_compared_not_dropped",
        "test_union_and_intersection_on_a_real_database",
    }
    assert not database_tests & _selected("unit", *files)
    assert database_tests <= _selected("integration", *files)


def test_a_container_started_for_one_session_is_not_offered_to_another(monkeypatch) -> None:
    """The session that started it stops it, taking the borrower's database away."""
    commands: list[list[str]] = []

    def docker(command, **_kwargs):
        commands.append(command)
        if command[1] == "run":
            raise RuntimeError("the command is all this test needs")
        return ""

    monkeypatch.setattr(subprocess, "check_output", docker)
    conftest._find_labelled_container()
    with pytest.raises(RuntimeError):
        conftest._start_arango_container()

    search, run = commands
    wanted = search[search.index("--filter") + 1].removeprefix("label=")
    labels = [run[i + 1] for i, arg in enumerate(run) if arg == "-l"]
    assert labels and wanted not in labels
