# Contributing

Thanks for your interest in arango-entity-resolution, an open-source accelerator
for entity resolution on ArangoDB. Bug reports, questions, benchmark results on
your own data, and pull requests are all welcome.

## Contributor License Agreement

Contributions from outside Arango are welcome. Before we can accept a pull
request, you must have signed the applicable agreement:

- [Individual Contributor License Agreement](https://arango.ai/contributor-license)
- [Corporate Contributor License Agreement](https://arango.ai/corporate-cla), if
  you contribute on behalf of your employer

These are the same agreements as for ArangoDB itself. To sign, fill in and sign
the agreement, then email a scan of it as a PDF to
[cla@arangodb.com](mailto:cla@arangodb.com). The agreement itself lists the fax
and postal alternatives. Sign before you open the pull request, and mention in
the pull request that you have sent it. We cannot merge a pull request from a
contributor who has not signed.

## Reporting a bug or asking a question

Open an issue at
[arango-solutions-org/arango-entity-resolution](https://github.com/arango-solutions-org/arango-entity-resolution/issues).
A useful report includes:

- the version (`arango-er --version`) and your ArangoDB version;
- the pipeline configuration, with any private values removed;
- what you expected, what happened, and the full error message or log line.

Report a security problem privately, as [SECURITY.md](SECURITY.md) describes,
not in a public issue.

## Setting up

```bash
git clone https://github.com/arango-solutions-org/arango-entity-resolution.git
cd arango-entity-resolution
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,test,mcp,llm,ml]"
./scripts/setup-git-hooks.sh
```

## Running the checks

`make verify` runs every blocking check that CI runs:
- critical lint;
- version consistency;
- a secret scan;
- the unit tests, with a coverage floor.

Run it before you open a pull request.

Integration tests run against a real ArangoDB and are not part of `make verify`.
Start a disposable server and point the tests at it:

```bash
docker run -d --name arango-er-test -p 127.0.0.1::8529 -e ARANGO_ROOT_PASSWORD=testpassword arangodb:3.12
export ARANGO_TEST_HOST=localhost ARANGO_TEST_PASSWORD=testpassword
export ARANGO_TEST_PORT=$(docker port arango-er-test 8529 | cut -d: -f2)
pytest -m integration
```

The tests refuse to run against a non-local database. Never point them at one
that holds data you care about.

## What a pull request needs

- **A test that fails without your change.** For a bug fix, write the test
  first and watch it fail.
- **Real objects in tests.** Fake only what is outside the project: the
  database wire, an LLM API, the network, the clock. `FakeDatabase` in
  `tests/test_wiring_conformance.py` stands in for ArangoDB, and unlike a
  `MagicMock` it raises on a typo or a method that does not exist. Do not patch
  a method of the class you are testing.
- **New entry points constructed for real** in at least one test, with the
  arguments their signature actually takes.
- **A CHANGELOG entry** under `[Unreleased]` for anything a user would notice.
- **Documentation** for user-facing changes. README config examples are tested
  against the loader, so they must be valid.
- **Benchmark claims backed by artifacts.** A published figure needs a
  committed artifact and the command that produced it (see
  [docs/BENCHMARKS.md](docs/BENCHMARKS.md)).

[AGENTS.md](AGENTS.md) holds the full engineering rules, including the size
limits. A known defect is pinned with `@pytest.mark.xfail(strict=True)` and a
reason, so that fixing it fails the suite until the pin is removed.
[docs/PRD.md](docs/PRD.md) states what
the library must do. A change of behaviour should trace to it.

## Licence

The project is licensed under the [Apache License 2.0](LICENSE). By
contributing, you agree that your contributions are licensed under the same
terms (section 5 of the licence).
