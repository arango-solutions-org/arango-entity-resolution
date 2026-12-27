"""scripts/publish.sh uploads to PyPI only what its public repository already holds."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish.sh"
TESTPYPI, PYPI, CANCEL = "1", "2", "3"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None, reason="needs bash and git"
)


def _env(**extra: str) -> dict[str, str]:
    """The environment without Git's own variables. A Git hook that runs these tests sets
    ``GIT_DIR``, which would point every command here at the real repository."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **extra}


def _git(cwd: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=cwd, env=_env(), check=True, capture_output=True)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project whose one commit is on the default branch of the repository its
    ``Homepage`` link names, with a ``pytest``, ``python3`` and ``twine`` on the path
    that record where and how they were called instead of testing, building or uploading."""
    remote, repo, bin_dir = tmp_path / "remote.git", tmp_path / "repo", tmp_path / "bin"
    _git(tmp_path, "init", "--bare", "--initial-branch=main", str(remote))
    _git(tmp_path, "init", "--initial-branch=main", str(repo))
    for folder in ("scripts", "src", "tests"):
        (repo / folder).mkdir()
    shutil.copy(SCRIPT, repo / "scripts")
    (repo / "src" / "mod.py").write_text("")
    (repo / "tests" / "test_mod.py").write_text("")
    (repo / "pyproject.toml").write_text(f'[project.urls]\nHomepage = "{remote.as_uri()}"\n')
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "one")
    _git(repo, "push", str(remote), "main")
    bin_dir.mkdir()
    for tool in ("pytest", "python3", "twine"):
        stub = bin_dir / tool
        stub.write_text(f'#!/bin/sh\necho "$PWD: {tool} $*" >> "{tmp_path / "calls"}"\n')
        stub.chmod(0o755)
    return repo


def _publish(repo: Path, choice: str = PYPI) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run the script from another directory; return the result and the recorded calls."""
    elsewhere = repo.parent / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    done = subprocess.run(
        ["bash", str(repo / "scripts" / "publish.sh")],
        check=False,
        cwd=elsewhere,
        env=_env(PATH=f"{repo.parent / 'bin'}{os.pathsep}{os.environ['PATH']}"),
        input=f"{choice}\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    calls = repo.parent / "calls"
    return done, calls.read_text() if calls.exists() else ""


def _refused(repo: Path, reason: str) -> None:
    done, calls = _publish(repo)
    assert done.returncode != 0
    assert reason in done.stderr
    assert "twine upload" not in calls


def test_a_commit_on_the_public_default_branch_is_uploaded(project: Path) -> None:
    done, calls = _publish(project)
    assert done.returncode == 0, done.stderr
    assert "twine upload dist/*" in calls


def test_an_older_commit_of_the_default_branch_is_uploaded(project: Path) -> None:
    _git(project, "commit", "--allow-empty", "-m", "two")
    _git(project, "push", str(project.parent / "remote.git"), "main")
    _git(project, "checkout", "HEAD~1")
    done, calls = _publish(project)
    assert done.returncode == 0, done.stderr
    assert "twine upload dist/*" in calls


def test_the_scripts_own_project_is_built_from_any_directory(project: Path) -> None:
    _, calls = _publish(project)
    assert {line.split(": ")[0] for line in calls.splitlines()} == {str(project.resolve())}


def test_a_repository_that_does_not_exist_is_refused(project: Path) -> None:
    shutil.rmtree(project.parent / "remote.git")
    _refused(project, "without signing in")


def test_a_commit_that_was_not_pushed_is_refused(project: Path) -> None:
    _git(project, "commit", "--allow-empty", "-m", "two")
    _refused(project, "not on the default branch")


def test_a_commit_only_on_another_branch_is_refused(project: Path) -> None:
    _git(project, "commit", "--allow-empty", "-m", "two")
    _git(project, "push", str(project.parent / "remote.git"), "main:dev")
    _refused(project, "not on the default branch")


@pytest.mark.parametrize("name", ["src/mod.py", "src/new.py", "tests/new.py", "pyproject.toml"])
def test_an_uncommitted_file_that_would_be_packaged_is_refused(project: Path, name: str) -> None:
    with (project / name).open("a") as file:
        file.write("\n")
    _refused(project, "Uncommitted changes")


def test_an_untracked_file_outside_the_packages_is_allowed(project: Path) -> None:
    (project / "notes.md").write_text("")
    done, _ = _publish(project)
    assert done.returncode == 0, done.stderr


def test_a_project_without_a_homepage_link_is_refused(project: Path) -> None:
    (project / "pyproject.toml").write_text("[project.urls]\n")
    _refused(project, "no Homepage link")


@pytest.mark.parametrize("choice", [TESTPYPI, CANCEL])
def test_a_rehearsal_does_not_need_the_commit_to_be_public(project: Path, choice: str) -> None:
    shutil.rmtree(project.parent / "remote.git")
    done, calls = _publish(project, choice)
    assert done.returncode == 0, done.stderr
    assert ("twine upload --repository testpypi" in calls) is (choice == TESTPYPI)
    assert "twine upload dist/*" not in calls
