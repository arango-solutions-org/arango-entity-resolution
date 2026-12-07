"""Releases ship the built Workbench, and an installation without it says so.

No wheel or sdist through 3.15.1 contained the frontend: the publish job never
built it, and hatch leaves the gitignored build output out unless it is named
as an artifact. `arango-er ui` and `arango-er demo` from PyPI served
`{"detail": "Not found"}`. Every check passed, because each ran in a checkout
where someone had built the frontend by hand.
"""

from __future__ import annotations

import importlib.util
import io
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
STATIC = "src/entity_resolution/ui/static"


def _checker():
    spec = importlib.util.spec_from_file_location("check_dist_contents", ROOT / "scripts" / "check_dist_contents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _dist(tmp_path, *, with_frontend):
    members = ["entity_resolution/__init__.py"]
    if with_frontend:
        members += ["entity_resolution/ui/static/index.html", "entity_resolution/ui/static/assets/index-abc.js"]
    with zipfile.ZipFile(tmp_path / "pkg-1.0-py3-none-any.whl", "w") as wheel:
        for name in members:
            wheel.writestr(name, "x")
    with tarfile.open(tmp_path / "pkg-1.0.tar.gz", "w:gz") as sdist:
        for name in members:
            info = tarfile.TarInfo(f"pkg-1.0/src/{name}")
            info.size = 1
            sdist.addfile(info, io.BytesIO(b"x"))
    return tmp_path


def test_a_release_without_the_frontend_is_refused(tmp_path) -> None:
    problems = _checker().check(_dist(tmp_path, with_frontend=False))
    assert len(problems) == 4  # index.html and assets, in the wheel and the sdist
    assert _checker().main(["check", str(tmp_path)]) == 1


def test_a_release_with_the_frontend_passes(tmp_path) -> None:
    assert _checker().check(_dist(tmp_path, with_frontend=True)) == []


def test_an_empty_dist_is_refused(tmp_path) -> None:
    assert _checker().check(tmp_path) == [f"{tmp_path}: no wheel", f"{tmp_path}: no sdist"]


def test_both_package_targets_name_the_build_output_as_an_artifact() -> None:
    build = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["targets"]
    assert STATIC in [a.lstrip("/") for a in build["wheel"]["artifacts"]]
    assert STATIC in [a.lstrip("/") for a in build["sdist"]["artifacts"]]


def test_the_publish_job_builds_the_frontend_and_checks_before_uploading() -> None:
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text())["jobs"]["deploy"]["steps"]
    runs = [str(step.get("run", "")) for step in steps]

    def first(text):
        return next(i for i, run in enumerate(runs) if text in run)

    assert first("npm run build") < first("python -m build")
    assert first("python -m build") < first("check_dist_contents.py dist") < first("twine upload")


def test_without_the_frontend_the_workbench_explains_instead_of_a_bare_404(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from entity_resolution.ui import app as app_module

    monkeypatch.setattr(app_module, "_STATIC_DIR", tmp_path / "static")  # an installation without it
    assert app_module.frontend_installed() is False
    response = TestClient(app_module.create_app(None)).get("/")
    assert response.status_code == 404
    assert response.json()["detail"] == app_module.FRONTEND_MISSING
    assert "npm run build" in app_module.FRONTEND_MISSING


def test_with_the_frontend_it_is_served(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from entity_resolution.ui import app as app_module

    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>Workbench</title>")
    monkeypatch.setattr(app_module, "_STATIC_DIR", static)
    assert app_module.frontend_installed() is True
    response = TestClient(app_module.create_app(None)).get("/")
    assert response.status_code == 200 and "Workbench" in response.text
