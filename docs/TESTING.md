# Testing Guide

How to run the tests, and what must pass before a change ships.

---

## Setup

```bash
pip install -e ".[test]"
pip install -e ".[test,mcp,llm,ml,ui]"   # also covers the optional surfaces
```

Tests that need an extra you have not installed are skipped.

## Before You Commit

```bash
make verify
```

This runs the checks that block a merge, in the order CI runs them:

| Check | Command on its own |
|-------|--------------------|
| Syntax errors and undefined names | `make lint-critical` |
| The version agrees everywhere it is stated | `make check-version` |
| No secrets in committed files | `make scan-secrets` |
| Unit tests, with coverage of at least 72% | `pytest -m unit --cov=src/entity_resolution --cov-fail-under=72` |

The unit run includes the conformance tests (`make test-conformance`), which
construct every strategy and compare the documentation with the code, and the
matching-quality F1 floors (`make test-quality`). `make lint`, `make typecheck` and
`make check-scorecards` are advisory.

## Running Tests

```bash
pytest -m unit                       # fast, no database
pytest -m integration                # needs ArangoDB, see below
pytest -m performance                # slow
pytest tests/test_cli.py -v          # one file
```

A test that uses the `db_connection` fixture, or whose file name contains
`integration`, is an integration test, and any other is a unit test. A marker on the
test itself overrides that, and is the only way to make it a `performance` test, which
CI does not run.

## Tests That Need a Database

The simplest way to run everything is the script the pre-push hook uses. It starts a
temporary ArangoDB 3.12 container, runs the suite against it and removes it:

```bash
bash scripts/run_tests_with_temp_arango.sh
```

When you run `pytest` directly, database tests look for a server in this order:

1. `ARANGO_TEST_HOST`, `ARANGO_TEST_PORT` and `ARANGO_TEST_PASSWORD`, if all are set
2. A running container you labelled `entity-resolution-test=true`, to share between runs
3. A new container, started for the session and stopped at the end

They create and drop collections, so they refuse any host that is not local. Set
`ER_ALLOW_REMOTE_TEST_DB=1` only for a remote database you can afford to lose.
`TEST_DB_NAME` changes the database, which is `entity_resolution_test` by default.

[config/test-database.md](../config/test-database.md) describes a longer-lived test
database in Docker Compose.

## What CI Runs

| Workflow | When | What |
|----------|------|------|
| `python-package.yml` | Push and pull request | The blocking checks above, on Python 3.11, 3.12 and 3.13, a package build, and the integration tests on 3.11 |
| `ui-contract.yml` | Push and pull request | The committed OpenAPI schema and TypeScript types match the backend |
| `ui-e2e.yml` | Push and pull request | The Workbench builds and passes its browser smoke tests |
| `runtime-platform-matrix.yml` | Changes to the embedding runtime | Runtime health commands on Linux and Windows |
| `publish.yml` | Release, or started by hand | Builds the frontend and the package, and publishes to PyPI |

CI installs the newest versions the requirements allow, which can differ from your
virtual environment, so check it after pushing. The
[Release Checklist](development/RELEASE_CHECKLIST.md) covers releases.

## Writing Tests

Fake only what is outside the project: the database wire, an LLM API, the network and
the clock. Construct the project's own classes for real.
[CONTRIBUTING.md](../CONTRIBUTING.md) has the rules and how to pin a known defect.

---

Older test reports are kept in [testing/](testing/README.md) and [archive/](archive/)
for reference only.
