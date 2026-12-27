# Release Checklist

`X.Y.Z` stands for the version being released.

## Checklist

- Bump the version source of truth in `src/entity_resolution/utils/constants.py`.
- Move the `CHANGELOG.md` entries from `[Unreleased]` to a dated `[X.Y.Z]` heading.
- Update the version where it is restated: the `README.md` badge, `docs/README.md`
  (Current Version) and `docs/PRD.md` (Current Release).
- Run `make ui-types` to regenerate `ui/openapi.json`, which carries the version.
- Run `make verify`. It includes `make check-version`, which fails if any of the
  places above disagree.
- Confirm package metadata and console scripts in `pyproject.toml`.
- Run the integration tests against a disposable ArangoDB
  (`scripts/run_tests_with_temp_arango.sh`).
- Verify `arango-er`, `arango-er-mcp`, `arango-er-mcp --demo` and `arango-er demo` still start correctly.
- Push, and wait for CI to pass on the release commit before tagging.
- Create and push the git tag (for example, `vX.Y.Z`).
- Create a GitHub Release from that tag.
- Confirm the GitHub Release triggers `.github/workflows/publish.yml`. If it does
  not start, dispatch the workflow on the tag.
- Verify the version appears on PyPI.
- Verify `pip install arango-entity-resolution==X.Y.Z` succeeds in a clean environment.

## Important

PyPI publication is triggered by creating a GitHub Release. Pushing a tag alone does not publish the package.

`scripts/publish.sh` is a manual fallback. Its PyPI upload is refused unless the commit is
on the default branch of the public repository that `pyproject.toml`'s `Homepage` link
names and nothing is uncommitted. Its TestPyPI upload does not need that.
