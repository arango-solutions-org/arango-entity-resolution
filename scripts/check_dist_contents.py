#!/usr/bin/env python3
"""Refuse to publish a wheel or sdist that lacks the built Workbench.

The Workbench's frontend is built from ``ui/`` into
``src/entity_resolution/ui/static``, which is gitignored. Through 3.15.1 the
publish job never built it and the packaging config would have left it out
anyway, so every wheel on PyPI served no page: ``arango-er ui`` and
``arango-er demo`` answered ``{"detail": "Not found"}``. Nothing noticed,
because every check ran from a checkout where someone had built the frontend
by hand.

Usage: ``python scripts/check_dist_contents.py dist/`` (exit 1 on a problem).
"""

from __future__ import annotations

import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Iterable, List

STATIC = "entity_resolution/ui/static/"


def problems_in(names: Iterable[str], label: str) -> List[str]:
    """What is missing from an archive with these member names."""
    static = [n for n in names if STATIC in n]
    found = []
    if not any(n.endswith(STATIC + "index.html") for n in static):
        found.append(f"{label}: no {STATIC}index.html")
    if not any(STATIC + "assets/" in n and n.endswith(".js") for n in static):
        found.append(f"{label}: no JavaScript under {STATIC}assets/")
    return found


def check(dist: Path) -> List[str]:
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    found = [] if wheels else [f"{dist}: no wheel"]
    if not sdists:
        found.append(f"{dist}: no sdist")
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            found += problems_in(archive.namelist(), wheel.name)
    for sdist in sdists:
        with tarfile.open(sdist) as archive:
            found += problems_in(archive.getnames(), sdist.name)
    return found


def main(argv: List[str]) -> int:
    dist = Path(argv[1] if len(argv) > 1 else "dist")
    found = check(dist)
    for problem in found:
        print(f"ERROR: {problem}", file=sys.stderr)
    if found:
        print("Build the Workbench first: cd ui && npm ci && npm run build", file=sys.stderr)
        return 1
    print(f"OK: the wheel and sdist in {dist} include the built Workbench.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
