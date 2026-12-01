"""What this package makes its users install must be licensed compatibly with it.

The package is Apache-2.0, yet until 3.10.2 two of its *required* dependencies
were GPL: ``fuzzywuzzy`` (GPLv2, imported nowhere) and ``python-Levenshtein``
(GPL-2.0-or-later, used for one ``distance`` call). Every ``pip install`` pulled
them in, and no gate looked. The second check exists because the same audit
found six third-party packages imported under ``src/`` but declared nowhere,
reaching users only by accident of someone else's dependency tree.

Both checks read the declarations in ``pyproject.toml`` and the metadata of
whatever is installed, so they cover what CI installs (``.[test,ml,llm,mcp,ui]``);
an extra that is not installed is checked wherever it is.
"""

from __future__ import annotations

import ast
import re
import sys
from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

tomllib = pytest.importorskip("tomllib")  # Python 3.11+; 3.10 runs skip

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

# Extras a user installs to run the library. test and dev are for working on it.
RUNTIME_EXTRAS = sorted(set(PROJECT.get("optional-dependencies", {})) - {"test", "dev"})

# GPL and AGPL, but not LGPL, whose linking exception covers use as a library.
_COPYLEFT = re.compile(r"(?<![L\w])A?GPL|GNU (?:Affero )?General Public", re.I)


def _requirements(groups) -> list:
    reqs = []
    for group in groups:
        lines = PROJECT["dependencies"] if group is None else PROJECT["optional-dependencies"][group]
        reqs += [Requirement(line) for line in lines]
    return reqs


def _licence(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    if classifiers:
        return "; ".join(classifiers)
    # Some packages paste the whole licence text here; its first line names it.
    return (meta.get("License") or "").strip().splitlines()[0][:200] if meta.get("License") else ""


def _installed_closure(roots: list) -> dict:
    """Every installed distribution reachable from ``roots``: name -> (licence, path)."""
    seen: dict = {}
    stack = [(req, (str(req.name),)) for req in roots]
    while stack:
        req, path = stack.pop()
        if req.marker is not None and not req.marker.evaluate({"extra": ""}):
            continue
        name = canonicalize_name(req.name)
        if name in seen:
            continue
        try:
            dist = metadata.distribution(req.name)
        except metadata.PackageNotFoundError:
            continue  # an extra or platform this environment did not install
        seen[name] = (_licence(dist), " -> ".join(path))
        for line in dist.requires or []:
            child = Requirement(line)
            if req.extras and child.marker is not None:
                # Follow the extras the parent asked for, e.g. uvicorn[standard].
                if any(child.marker.evaluate({"extra": e}) for e in req.extras):
                    child.marker = None
            stack.append((child, path + (child.name,)))
    return seen


def test_licence_classifier_tells_gpl_from_lgpl_and_permissive() -> None:
    assert _COPYLEFT.search("GPL-2.0-or-later")
    assert _COPYLEFT.search("GNU General Public License v2 (GPLv2)")
    assert _COPYLEFT.search("AGPL-3.0-only")
    assert not _COPYLEFT.search("LGPL-3.0-or-later")
    assert not _COPYLEFT.search("GNU Lesser General Public License v3 (LGPLv3)")
    assert not _COPYLEFT.search("MIT AND (Apache-2.0 OR BSD-2-Clause)")


def test_required_dependencies_are_all_installed() -> None:
    # Otherwise the closure below would silently check less than it claims.
    missing = []
    for req in _requirements([None]):
        try:
            metadata.distribution(req.name)
        except metadata.PackageNotFoundError:
            missing.append(req.name)
    assert not missing, f"required dependencies not installed: {missing}"


@pytest.mark.parametrize("group", [None, *RUNTIME_EXTRAS], ids=lambda g: g or "required")
def test_no_gpl_licence_in_what_users_install(group) -> None:
    closure = _installed_closure(_requirements([group]))
    flagged = {name: f"{lic} (via {path})" for name, (lic, path) in closure.items() if _COPYLEFT.search(lic)}
    assert not flagged, f"GPL-licensed packages in {group or 'the required dependencies'}: {flagged}"


def _third_party_imports() -> dict:
    """Top-level module -> first file importing it, across src/ (guarded imports included)."""
    local = {"entity_resolution", "__future__"}
    found: dict = {}
    for path in sorted((REPO_ROOT / "src" / "entity_resolution").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in local and top not in sys.stdlib_module_names:
                    found.setdefault(top, str(path.relative_to(REPO_ROOT)))
    return found


def test_every_third_party_import_in_src_is_declared() -> None:
    declared = {canonicalize_name(r.name) for r in _requirements([None, *PROJECT["optional-dependencies"]])}
    providers = metadata.packages_distributions()
    undeclared = {}
    for module, where in _third_party_imports().items():
        # An installed module maps to the distributions providing it; one that is
        # not installed here is assumed to share its distribution's name.
        dists = {canonicalize_name(d) for d in providers.get(module, [module])}
        if not dists & declared:
            undeclared[module] = where
    assert not undeclared, f"imported under src/ but declared in no dependency list: {undeclared}"
