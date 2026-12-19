# Project Health Scorecard

**Evaluated:** December 14, 2026  
**Release baseline:** `v3.15.7`  
**Assessment scope:** released code plus committed, gate-passing work on `main`  
**Overall health:** **7.8/10 — B**

This is the current operational scorecard. The June 2026 reviews remain useful
as historical baselines, but their security, matching, UI, and graph-feature
findings no longer describe the current system.

The December 14 re-evaluation, at 3.15.7, holds every dimension and the total
at **7.8** (7.841). Eleven releases landed, 3.12.3 to 3.15.7. Most of what they
ship is new capability, which this scorecard does not grade: `arango-er demo`,
standard-format field profiling, and cross-collection matching with several
matches per record.

Gains:
- Every one of the eleven releases was tagged after CI passed on its commit.
- New gates: `scripts/check_dist_contents.py` refuses a wheel or sdist without
  the Workbench frontend; the README quick start runs as an integration test;
  `tests/test_demo_integration.py` drives the Workbench routes over real
  pipeline output.
- `arangoimport` no longer receives the database password on its command line,
  and `arango-er-mcp --demo` no longer replaces an `er_demo` database on
  `localhost:8529`.
- The 2025 presentation demo, which used the pre-3.0 API, is gone, and
  advisory flake8 findings fell from 3,913 to 3,747.

Against:
- No wheel or sdist through 3.15.1 contained the Workbench frontend, so
  `arango-er ui` installed from PyPI served a 404. Every gate passed throughout.
- Running the new demo found four Workbench pages that read fields nothing
  writes, a review queue that showed no verdicts, and a threshold optimizer
  that trained on the model's own verdicts and saved nothing.
- Cross-collection matching skipped source records after its first batch, and
  `arangoimport` loaded into whatever server the environment named rather than
  the caller's database.
- Use and review found all of these, not a gate. Under this scorecard's method,
  defects in code already graded, now fixed with regressions, hold a score.

A December 3 pass, after a contributor's dead-code and filter-builder cleanup
(PR #8) was reviewed and merged, raises maintainability from 6.5 to 6.7. The PR
removed about 570 lines of dead and duplicated code, moved the last two
hand-written filter builders onto the shared one, and cut flake8 findings from
4,049 to 3,913. Its four filter fixes hold correctness: a contributor's audit
found them, not a gate. The total stays at 7.8 (7.841).

The December 2 re-evaluation, at 3.12.2, holds every dimension and the total at
**7.8**. Four releases landed: 3.11.0, 3.12.0, 3.12.1 and 3.12.2. Most of what they
ship is new capability, which this scorecard does not grade:
- resolving one scope of a shared collection;
- several blocking strategies in one run;
- per-relation graph evidence;
- exact, match-only and cosine fields.

The graded facts cut both ways.

Gains:
- Risk 9 is closed by a gate for its whole class: a config key nothing reads
  now raises a warning naming the closest real key.
- Three shipped defects were fixed with tests against a real database:
  - Workbench verdicts never took effect on edges the pipeline wrote, because
    the pipeline named their endpoints `vertices/<key>` (3.11.0, with a repair
    script);
  - `CrossCollectionMatchingService` failed with ERR 1552 on every call;
  - graph-context fetch failures were swallowed, so pairs were scored without
    their graph evidence.
- Each release was tagged only after CI passed on its commit, and checked by a
  clean install from PyPI.

Against:
- A review for a consumer's issue found those defects, not a gate.
- `er_config.py` grew to 1,869 lines. Later the same day it was split to 1,228,
  with no change in behaviour.
- 3.12.0 shipped knowing that every config the field profiler generates would
  trigger its own new warning. 3.12.1 fixed it the same day.

The December 1 re-evaluation holds every dimension, and the total at **7.8**.
Its evidence is release 3.10.2, and it cuts both ways for release discipline. A
licence audit, not a gate, found two defects that had shipped in every release
the earlier evaluations graded. This Apache-2.0 package declared two GPL
packages as required dependencies: `fuzzywuzzy`, imported nowhere, and
`python-Levenshtein`, used for one call. And `entity_resolution.__version__` and
`arango-er --version` had reported 3.8.0 since 3.8.0, because the version gate
read one copy of the version while the runtime read another. Both are fixed,
each with a gate that was watched failing under mutation. 3.10.2 was tagged only
after CI passed on its commit, and a clean install from PyPI was checked. The
3.10.1 lapse did not repeat. Under this scorecard's method, defects in code
already graded, now fixed with regressions, hold a score rather than move it.

A second December 1 pass, after ac0bf21 and 1c32d91 on `main` (not yet
released), also holds every score. It closed the project's last two open drift
alerts. A hashless `load_latest()` no longer returns another configuration's
model. And the product can now measure what share of its errors a review band
holds, and derive a band from labelled errors, instead of only a benchmark
script doing so. Building that surfaced one more shipped defect: every human
verdict recorded through the Workbench overwrote its pair's score with 0.0, and
the threshold optimizer trained on those zeros. All three are fixed, each with
a test confirmed to fail without the fix. They are defects in code already
graded, so they hold scores. The new band functions add no new measurement:
they have not yet been run on a benchmark, and the default band they flag
still ships.

The November 19 re-evaluation holds the score at **7.8**, with one dimension up
and one down. Matching evidence rose: the LLM-judge table, the one published
table that was not artifact-backed, was re-measured with every per-pair verdict
committed and reproduced the September figures to within 0.005 accuracy, and it
is now test-checked. Documentation and release discipline fell. The README's
Python quick start raised `KeyError` and its Performance table quoted a
1M-records figure nobody had measured, both in the README the previous
evaluation called gated against the code; `docs/BENCHMARKS.md` gave two
different timings for its own largest run; and `v3.10.1` was tagged on a commit
whose CI had been red for three pushes. The publish workflow's own test step
stopped that release, so nothing broken reached PyPI, but the risk this
scorecard named in September (red CI nobody reads) recurred. Correctness holds:
five shipped defects were fixed with regressions, including an `AsyncERPipeline`
that could not complete a run and a cost budget that could never trip for a
model litellm cannot price, and again a review found them rather than a gate.

The September 29 re-evaluation moved the score **up** 0.1, and most of that
movement is repair rather than new capability. A whole-repo quality review found,
and this cycle fixed with mutation-checked regressions, a set of defects the
previous scorecard had rated without knowing about. Two were exploitable: an
arbitrary file write through the export route, and reviewer attribution that any
token holder could spoof. The Workbench's pipeline-run route failed on its first
call in every database, and the pipeline dropped the documented `llm:` config
block. The Python CI workflow had run none of its gates since August 7. The
current code is materially sounder than the September 22 code. The fact that the
earlier grades did not know what they were grading is recorded under
documentation discipline, which holds rather than rises.

The September 22 re-evaluation moved the score **down** 0.1, and that was the
scorecard working as intended. A published benchmark table was found to have five
of nine rows wrong, including the headline, and the README carried a quality claim
that measurement contradicts. Both were corrected properly — the withdrawn figures
are named in the documents — but the lapse is a documentation-discipline fact and
is scored as one. Correctness improved in the same period: two real defects were
found by measurement and fixed with mutation-tested regressions.

## Scoring method

Scores use a 0–10 scale: 9–10 leading, 8–8.9 strong, 7–7.9 healthy with
material gaps, 5–6.9 usable but constrained, and below 5 high risk. The overall
score is weighted by impact on correctness, trust, and production use.

| Dimension | Weight | Score | Current evidence |
|---|---:|---:|---|
| Architecture and core design | 12% | **9.0** | Config-driven pipeline, pluggable blocking and clustering, shared services behind CLI/MCP/UI, native ArangoDB graph/vector paths |
| Correctness and reliability | 12% | **8.8** | Binding human verdicts, null-safe scoring, configuration-hashed model loading, strict known-defect and conformance gates, degenerate-fit detection on both EM paths. This cycle fixed ten shipped defects, each with a mutation-checked regression. Among them: missing email/phone scored as disagreement; `compute` and `compute_detailed` diverged; EM accepted non-indicator input; hybrid blocking used near-exact PHRASE retrieval; the cascade treated suppressed edges as links; pipeline statistics reported 0 clustered entities; seeded FS training was not reproducible. Held, not raised: the review found them rather than a gate, and the same class remains (config silently ignores unknown keys; `load_latest` was hashless until ac0bf21). Held again on November 19: five more shipped defects fixed with regressions (`AsyncERPipeline` could not complete a run; golden-record writers used different keys; BM25 silently turned a second `blocking.fields` entry into an exact-match filter; profiler-emitted algorithms did not take effect; `LLMMatchVerifier` recorded $0 for models litellm cannot price, so `max_cost_usd` never tripped, now priced from the provider's charge and failing closed, verified live). `fallback_provider` now warns that nothing acts on it. Held on December 1: a hashless `load_latest()` loaded whichever configuration's model was newest, and every Workbench verdict overwrote its pair's score with 0.0; both fixed with tests confirmed to fail without the fix (ac0bf21, 1c32d91). Held on December 2: three more shipped defects were fixed with real-database tests confirmed to fail without the fix: Workbench verdicts did not bind on pipeline-written edges, cross-collection matching raised ERR 1552 on every call, and graph-context fetch errors were swallowed. Silent config defaults, the class cited above, now raise a warning naming the closest real key (a0c923a). Not raised: a review for a consumer's issue found the defects, not a gate. The OAEI Anatomy measurement found two more in the new graph relations. `graph_context` entered the Fellegi-Sunter vector beside the relation scores it is computed from, double-counting them. And `features: []` could not switch off the union features. Both were fixed with tests that fail without the fix. Held on December 14: cross-collection matching skipped source records after its first batch, duplicated edges on a re-run, searched no text on its BM25 path, and ended a run on a failed batch with only a log line (3.14.0); `arangoimport` loaded into the environment's server instead of the caller's database (3.15.5); the CLI took about 18 seconds to report an unreachable server (3.15.3). All fixed with tests that fail without the fix. Not raised: use and review found them, not a gate |
| Tests and mechanical verification | 12% | **8.8** | `make verify`: 2,151 passed, 8 skipped, 79.26% coverage against a 72% floor. New gates this cycle: README config, CLI, tool, backend and strategy tables checked against the objects that define them; published benchmark tables checked against committed artifacts; the secret scanner tested; strict fakes that enforce ArangoDB's naming rule. Up 0.1 because CI now actually runs these gates: it had failed at collection on every run from August 7 until 0b5212a. Held below 9 because the integration tests that prove recall and AQL semantics are not in CI, and nothing watched CI's own health for seven weeks. Held on November 19: the cost-accounting tests now run the real `litellm` pricing path instead of mocking the module, and the LLM and README Performance tables joined the conformance gate; against that, four tests passed locally and failed in CI for three pushes because they depended on the installed pytest and litellm versions, and nothing surfaced the red branch until a release failed. Held on December 1: three gates added, each watched failing under mutation. No GPL or AGPL licence may appear in anything a user installs, followed transitively; every third-party import under `src/` must be declared; and the version the package and CLI report must match the declared one. Not raised: they close holes a review found, and integration tests are still not in CI. Held on December 2: about 80 new integration tests prove scoped clustering under every backend, multi-strategy blocking, graph relations and stored-value comparison on a real ArangoDB; each guard was mutated and watched failing. The fake database now rejects undeclared bind parameters, as ArangoDB does. The new integration tests still run only locally. Held on December 14: `scripts/check_dist_contents.py` and `tests/test_packaging_ships_workbench.py` now refuse a release without the Workbench frontend, the README quick start runs as an integration test, and `tests/test_demo_integration.py` exercises the Workbench routes over real pipeline output. Not raised: the missing frontend passed every gate for every release through 3.15.1, and integration tests are still not in CI |
| Security and privacy | 12% | **7.4** | Optional API/WebSocket auth and rate limiting, AQL hardening, SPA containment. Fixed this cycle: arbitrary file write and temp-file read through the export routes; reviewer attribution spoofable by header; reviewer tokens unable to authenticate; the API key unscrubbed in provider error text; scanner blind spots over shipped directories; an sdist that shipped untracked worktree files. LLM masking is now configurable from the pipeline. Secure deployment still depends on configuration; the export fix shipped in 3.9.0. Held on December 14: `arangoimport` takes the password from its environment, not its command line, where any local user could read it with `ps` (3.15.6); `arango-er-mcp --demo` starts its own container on 127.0.0.1 with a random password instead of replacing an `er_demo` database on `localhost:8529`, which it had published on every interface with a fixed password; `SECURITY.md` names a private reporting route. Not raised: secure deployment still depends on configuration |
| Matching quality and evaluation | 12% | **8.6** | Two public benchmark families covering both task shapes, B-cubed metrics, multi-level Fellegi–Sunter learned end to end, an explicit reference population for `u`, a measurable rule for choosing a scorer, and an oracle-bounded measurement of the LLM tier. Up 0.1 on September 29: the FEBRL and review-band tables became committed artifacts that reproduce to every digit and are test-checked against the docs. **Up 0.1 again (8.5 → 8.6) on November 19:** the LLM-judge table, the remaining exception, is now backed by all 200 per-pair verdicts per model, reproduced the September figures to within 0.005, and is test-checked; the reconstructed measurement script's abstention bug was found and fixed with tests. Two Leipzig FS tables still predate seeding. Held on December 1: the band measurement moved from a benchmark script into the library (`learning.review_band`, identical output on 30 random datasets), with band derivation from labelled errors; no derived band has been benchmarked yet. Held on December 2: OAEI Anatomy, a third public benchmark family, measures the new per-relation graph evidence and publishes a negative result (+0.006 F1 under Fellegi-Sunter, lower F1 as a weighted field) from an artifact that reproduces exactly and is test-checked. It adds evidence but no gain to credit |
| Steward Workbench and API UX | 10% | **7.3** | Binding edits, audit, threshold tuning, profiling, survivorship overrides, auth UX, and dark mode. Two advertised features never worked and now do: pipeline runs (the reserved `_er_pipeline_runs` name failed ERR 1208 in every database, taking run history and WebSocket progress with it) and export download. Up only 0.1, because MagicMock-based route tests passed throughout, and frontend and enterprise workflow coverage remain thin. Held on November 19: steward golden-record overrides, claimed implemented and tested, failed to survive a rebuild through the Workbench until ac6bbd8 unified the golden-record key. Held on December 2: a "no match" verdict on a pair the pipeline created suppressed a second edge and left the pipeline's own, so the pair stayed merged. Fixed in 3.11.0 with a repair script for existing data. Held on December 14: no PyPI wheel or sdist through 3.15.1 contained the frontend, so an installed `arango-er ui` served a 404. Running the new demo found four pages reading fields nothing writes, a review queue that showed no verdicts, Optimize Thresholds tuning the band to the model's own verdicts and saving nothing, and a Threshold Tuner apply that answered 404 for every real config. All fixed in 3.15.0–3.15.2, and `tests/test_demo_integration.py` drives real routes over real pipeline output. Not raised: it runs only locally |
| Maintainability and debt | 10% | **6.7** | Good layering and deprecation discipline, offset by legacy exports, unwired strategies, 3,747 advisory flake8 findings (3,913 on December 3, 4,056 on August 6), and no clean mypy baseline. Held on November 19: `AsyncERPipeline` now wraps the sync pipeline instead of duplicating it, retiring one legacy path. Held on December 1: dependency declarations are now complete and test-enforced (six undeclared imports declared, two unused required dependencies dropped), and the version has one source instead of two; flake8 and mypy are unchanged. Held on December 2: one factory now builds blocking strategies for the pipeline and the orchestrator (the orchestrator could build two of five), one query serves every clustering backend's edge read, and the deprecated `_wp13` modules are gone. Against that, `er_config.py` grew from 1,554 to 1,869 lines, over the 1,500-line limit. The same day it was split to 1,228 lines: the clustering, embedding and LLM/active-learning sections moved to their own modules, still importable from `er_config`. Every example and README config serialises and validates identically before and after. `cli.py` was split the same day, from 1,636 lines to 803, by moving its runtime commands to `cli_runtime.py`; `--help` for every command is identical before and after. No source module is over the limit now. **Up 0.2 (6.5 → 6.7) on December 3.** A contributor's audit (PR #8) removed about 570 lines of dead and duplicated code: ten orphaned Foxx methods, unused constants and seven unused helpers, a copied soundex, and a copied US state map. It moved the last two hand-written filter builders (hybrid blocking, cross-collection matching) onto the shared one. flake8 findings fell from 4,049 to 3,913. With both oversized modules split, the debt this dimension was held on is measurably smaller. Held below 7: no clean mypy baseline, and duplicates the audit named remain (numeric coercion helpers, four `_normalize_weights` copies: `hybrid_blocking.py`, `mcp/tools/advisor.py`, `batch_similarity_service.py`, `cross_collection_matching_service.py`; the audit counted three). Held on December 14: the 2025 presentation demo is removed (it used the pre-3.0 API, and its setup script did not compile), connection handling for `arangoimport` has one source, and flake8 findings fell to 3,747. Not raised: still no mypy baseline, and the duplicates remain |
| Documentation and release discipline | 8% | **7.8** | Gains: the README is now gated against the code, and its main config example, which silently resolved the wrong collection, is fixed. Twenty broken links fixed; fabricated demo figures (99.5% precision, 250K records/s, a 50M-record deployment) replaced with measured ones; Foxx-era docs archived; nine PRD patches proposed. Held, not raised, because of lapses in the same period: CI red for seven weeks while docs said it ran the gates, the published 3.8.0 `[mcp]` extra broken by an unbounded dependency, and the September 22 scorecard grading code with live defects it had not looked for. **Down 0.2 (8.0 → 7.8) on November 19.** Gains: three releases (3.9.0, 3.10.0, 3.10.1) through the version gate, the remaining PRD patch accepted, the LLM table artifact-backed, the README Performance table gated, a diagram label from the retracted BM25 claim removed. Lapses: the gated README still shipped a Python quick start that raised `KeyError` and an unmeasured "1M records / ~3min" row; the README opened with "production-ready ... millions of records"; BENCHMARKS gave both ~17 and ~19 minutes for one run (the artifact says 1,160 s); and `v3.10.1` was tagged on a red commit, so the published package was built from a later commit (819295d, two test files different) than its tag. **Held on December 1.** Lapses found: every release through 3.10.1 declared two GPL dependencies in an Apache-2.0 package, and 3.9.0 through 3.10.1 reported their version as 3.8.0; an audit found both, not a gate. Gains: both fixed with mutation-checked gates, 3.10.2 tagged on a commit CI had passed (59a906d) and verified by a clean install from PyPI, the licensing rule accepted into the PRD (REQ-DEP-LICENSES), and `AGENTS.md`, the contributor guide that existed only in local checkouts, committed. **Held on December 2.** Gains: 3.11.0, 3.12.0, 3.12.1 and 3.12.2 were each tagged after CI passed on the release commit and checked by a clean install from PyPI, and 3.12.2 fixed within hours two defects that a benchmark found in 3.12.0's graph relations; six requirements were accepted into the PRD before the release that implements them; the `_wp13` removal happened when its warnings said it would; and a guide example that raised `TypeError` was corrected. Lapse: 3.12.0 shipped with a recorded, known defect, the profiler warning, and 3.12.1 fixed it the same day. **Held on December 14.** Gains: all eleven releases from 3.12.3 to 3.15.7 were tagged after CI passed on the release commit; `LICENSE` is the canonical Apache text with a `NOTICE` file; `SECURITY.md` and `CONTRIBUTING.md` were added; "production-ready" left the package description; a release now fails without the frontend. Lapses: every release through 3.15.1 shipped without the Workbench frontend; the README called geographic blocking "coordinate distance" (it groups by location keys); and the demo docs promised look-alike clusters to split that the demo never produces. The last two were corrected in e494dc9 and 14dec7e |
| Performance and scalability | 7% | **6.5** | GAE and local backend choices are strong; BM25 candidate generation is now adaptively chunked against a wall-clock budget and verified at 66,879 records against the default client timeout it previously exceeded, with a streaming `iter_candidates()` path; strategies still materialise all pairs client-side before deduplication, and nothing above ~67k is evidenced |
| Operations and deployment | 5% | **5.0** | Health endpoints, migrations, and runtime-provider gates exist, but there is no service image/Kubernetes package or standard Prometheus/OpenTelemetry stack |

**Weighted total:** 7.8/10 (7.841).

## Verification snapshot

- Python correctness gate: **pass** — 2,151 tests passed and 8 skipped;
  critical lint, secret scan, version consistency, wiring conformance, docs and
  published-results conformance, dependency licences and declarations,
  statistical quality floors, and the 72% coverage floor all passed on
  December 14, locally and in CI (Python 3.11–3.13). 3.15.7 was published from
  1cb5691.
- Integration tests: not counted separately for this evaluation. The pre-push
  hook runs them with the unit tests against a temporary ArangoDB, and every
  push on December 13 passed it. The last separate count was 150 passed and 5
  skipped on December 2. They are not run in CI.
- Python coverage: **79.26%**.
- UI unit tests: not re-run locally this cycle; the UI contract and Playwright
  workflows passed in CI on 819295d. Last local count: 7 tests across 3 files.
- UI production build: **pass**. Vite reports a large main bundle
  (~1.02 MB minified / ~292 KB gzip), so code splitting remains worthwhile.
- Playwright smoke tests exist and CI installs Chromium. The local rerun was
  environment-blocked because the Playwright browser binary was not installed,
  not because an application assertion failed.
- Full flake8 remains advisory and currently reports **3,747 findings** (`make
  lint`, line length 120), mostly formatting plus some unused imports. That is
  down 309 from 4,056 on August 6, most of it from removing dead code (PR #8)
  and the 2025 demo. The blocking syntax/undefined-name subset passes.
- Local `make typecheck` is not self-contained because `mypy` is absent from the
  active development environment; CI installs it but treats findings as advisory.

## Material improvement since June 2026

The project moved from a strong core with risky surfaces to a substantially more
complete product:

- Web/MCP exposure is authenticated and rate-limited; AQL interpolation paths,
  SPA file serving, reviewer attribution, and golden-record metadata are
  hardened.
- Human verdicts now affect edges and clusters, with auditability and backend
  conformance checks.
- Fellegi–Sunter now has EM estimation, unbiased `u`, null semantics,
  term-frequency adjustment, calibrated posterior scoring, and config-specific
  model persistence.
- Public benchmark and quality-gate workflows replaced unverified performance
  and accuracy claims.
- The Workbench gained threshold tuning, cluster curation, profiling, golden
  record editing, dark mode, component tests, and Playwright smoke coverage.
- Graph-context scoring, collective resolution, incremental maintenance, and
  graph-embedding blocking now make the ArangoDB integration substantive rather
  than merely a storage choice.

Since the August 6 evaluation:

- Multi-level Fellegi–Sunter is complete end to end — categorical EM, learned
  per-level persistence, production wiring, and published benchmarks — with
  bands inferable per field from the observed score distribution rather than
  hand-placed against labels.
- A second benchmark family (FEBRL deduplication) settled a claim the docs had
  been asserting without evidence: the probabilistic matcher wins decisively on
  structured multi-field records — decisively at the shipped threshold (febrl3
  0.9950 vs 0.547), narrowly at the best swept one — the reverse of its result on
  text. Which matcher applies is now predictable in advance from the spread in
  per-field chance agreement, without labels. The first published version of that
  table was wrong and has been withdrawn; see docs/BENCHMARKS.md.
- Candidate generation is adaptively chunked, closing the P0 scale constraint at
  the 67k scale that previously failed outright.
- Two correctness properties were discovered by measurement and made explicit:
  parameter estimation now names and records the population `u` is measured over
  (taking it from the wrong population cost 0.24 F1 at the shipped threshold
  while leaving peak F1 unchanged), and a degenerate fit is flagged rather than
  returned silently.

Since the September 29 evaluation:

- The LLM verification tier is artifact-backed: all 600 per-pair verdicts from
  the November 16 re-run are committed, the measurement excludes abstentions and
  reports McNemar significance, and the cost accounting that recorded $0 for
  unpriced models now uses the provider's reported charge.
- The canonical-hub resolver has a public import path and publishes its request
  checks, oracle keys and reason vocabulary (`check_request`), so consumers stop
  keeping drifting copies.
- `AsyncERPipeline` runs the sync pipeline instead of a broken reimplementation.

Since the November 19 evaluation:

- A default install contains no GPL code. The edit distance comes from
  `rapidfuzz` (MIT), identical on 20,005 test pairs, and a gate keeps GPL and
  AGPL out of the required dependencies and every runtime extra.
- Every third-party import under `src/` is declared, and a gate keeps it so.
- The package and CLI report the version that was released.
- A persisted model is loaded only for the configuration it was trained under.
- The product reports what share of its errors a review band holds and can
  derive a band from labelled errors; a run on the unset default band says so.

Since the December 3 evaluation:

- `arango-er demo` resolves fictional records from three systems and opens the
  Workbench on the result, in a container published only on 127.0.0.1.
- Releases ship the Workbench frontend, and a release without it fails.
- The Workbench review queue shows each pair's verdict and reasoning, and
  Optimize Thresholds chooses the band from human verdicts only and saves it.
- Cross-collection matching visits every source record, keeps one edge per
  pair with its verdict, and can keep several matches per record.
- Field profiling recognises standard identifiers, codes and formats through
  `column-fingerprints`.

## Current risk register

Three risks from the August 6 register are closed. They are listed under
[Closed since August 6](#closed-since-august-6) rather than deleted, so the
register can be read as a history rather than only a snapshot.

1. **Operational packaging — P1 adoption constraint.** Add a supported service
   container, deployment example, structured logs, metrics, and tracing.
2. **Wiring completeness — P1 product constraint.** Geographic, hybrid, and
   graph-traversal strategies are exported and tested but are not selectable
   through `ConfigurableERPipeline.run_blocking()`, which reaches five of them
   (`exact`, `bm25`/`arangosearch`, `vector`, `lsh`, `graph_embedding`). The
   README now labels the other four library-only, and a test holds that table to
   `BlockingConfig.VALID_STRATEGIES`. Since 3.12.0 the five can be combined in
   one run (`blocking.strategies`) and all take `blocking.filters`. Wiring the
   other four into the pipeline is still open.
3. **Maintainability — P1 engineering constraint.** Establish a ratcheted
   full-lint baseline, make local type checking reproducible (`mypy` is still
   absent from the development environment), reduce oversized modules, and
   finish retiring duplicate legacy paths.
4. **Candidate-generation scale beyond 67k — P2 product constraint.** Adaptive
   chunking closed the immediate failure, but every strategy still materialises
   all candidate pairs in client memory before deduplication, and no run above
   66,879 records has been measured. `iter_candidates()` exists for callers that
   want to avoid the materialisation; the batch path does not yet use it.
5. **Governance — P2 enterprise constraint.** Shared-token authentication is
   appropriate for the current embedded scope, but RBAC, tenant isolation,
   immutable audit guarantees, erasure propagation, and default-on LLM masking
   remain v4 work.
6. **Prose is partly gated — P2 trust constraint** *(was P1)*. The README's
   config examples, CLI lines, tool, backend and strategy tables, and its
   benchmark tables are now checked against code and committed artifacts, and so
   are the BENCHMARKS FEBRL, summary and oracle tables, the scorecards'
   internal agreement, and relative links. Since November 19 the LLM-judge
   table and the README Performance table are gated too. The README's Python
   quick start is now gated too: a test runs the real pipeline on the README's
   config against the strict database fake and looks up every key the snippet
   prints (it raised `KeyError` until a7a16b1). Still ungated: prose figures in
   BENCHMARKS outside its tables (it quoted ~17 and ~19 minutes for one run),
   prose outside the README (guides, and demo scripts whose ROI projections are
   illustrative and disagree with each other), and the Leipzig TF and multi-level
   tables, which predate seeded training. Since December 3 two README claims
   were found false by reading the code and running the demo, not by a gate:
   geographic blocking was described as coordinate distance, and the demo was
   said to produce look-alike clusters to split.
7. **Verification-tier defaults — P2 product constraint.** The LLM tier works
   with a competent model, and the provider docs now say that the local model
   does not. The shipped 0.55–0.80 band still holds only 8.5% of errors. Since
   1c32d91 the product can measure a band and derive one from labelled errors
   (REQ-L05, drift alert closed), and a run on the unset default logs that it
   is unmeasured. Still open: the default itself, and a benchmarked derived band.
   `fallback_provider` left the shipped scope; the config still parses it and
   warns that it has no effect. Cost budgets now work for every model: a call
   nobody can price is reported as unknown and stops a `max_cost_usd` run.
8. **CI health is unmonitored — P1 process constraint, recurred.** The Python CI workflow
   failed on every run for seven weeks, and nobody noticed, because a gate that
   is always red is not read. It recurred on November 18-19: four tests passed in
   the development venv (pytest 9.0.3, litellm 1.86.2) and failed in CI (9.2.0,
   1.110.1) for three pushes, and `v3.10.1` was tagged on one of them; only the
   publish workflow's test step stopped the release. Check CI on the release
   commit before tagging; 3.10.2 was (59a906d, green on Python 3.10–3.12 before
   the tag); so were 3.11.0, 3.12.0, 3.12.1 and 3.12.2, and all eleven releases from
   3.12.3 to 3.15.7. Add a check that surfaces a red default branch at
   session start, and run the integration tests in CI against an ArangoDB
   service container. They currently prove recall and AQL semantics locally
   only.
### Closed since December 3

- **The Workbench was missing from every PyPI install.** The publish workflow
  builds the frontend, and `scripts/check_dist_contents.py` refuses a wheel or
  sdist without it (3.15.2).
- **Bulk loads went to the wrong server and exposed the password.**
  `arangoimport` targets the caller's database (3.15.5) and reads the password
  from its environment (3.15.6); both are in the PRD as REQ-BULK-IMPORT.
- **Cross-collection matching skipped records.** Every source record is
  visited once, in `_key` order (3.14.0).

### Closed since December 1

- **Silent config defaults** *(risk 9)*. A config key that nothing reads raises
  a `UserWarning` naming it and the closest real key (a0c923a). The check tracks
  what each section reads, so no list of valid keys can fall out of date. It
  immediately flagged two keys the field profiler emitted and nothing read;
  3.12.1 stopped emitting them.
- **Steward verdicts did not bind on pipeline edges.** Fixed in 3.11.0
  (72a3744), with `scripts/migrations/002_repoint_vertices_edges.py` for data
  written before it.
- **Shared collections could not be resolved one slice at a time.** `scope`
  since 3.12.0 (63b1338). Clustering no longer truncates other slices'
  clusters.

### Closed since November 19

- **GPL code in every install.** `fuzzywuzzy` and `python-Levenshtein` removed in
  438919c; `tests/test_dependency_licenses.py` fails on a GPL or AGPL licence
  anywhere a user installs, and on any undeclared import.
- **Wrong reported version.** `__version__` and `arango-er --version` derive from
  the declared version since 59a906d, and a test asks the running objects.
- **Hashless model loading** *(REQ-MODEL-IDENTITY)*. `load_latest()` defaults to
  the estimator's own configuration since ac0bf21.
- **No product-side band evidence** *(REQ-L05)*. `learning.review_band` since
  1c32d91; the benchmark script uses the same code.
- **Human verdicts stored with score 0.0.** A correction keeps the pair's stored
  score since 1c32d91.

### Closed since September 29

- **LLM-judge table not artifact-backed.** Re-measured on November 16 with every
  per-pair verdict committed, reproduced within 0.005, and test-checked.
- **Cost budgets inert for unpriced models.** Fixed in 780628d with tests on the
  real pricing path, and verified with one live OpenRouter call.
- **`AsyncERPipeline` unusable.** Fixed in a49f42d by wrapping the sync pipeline.

### Closed since September 22

- **Security defects in the Workbench and packaging.** Export path confinement,
  token-bound reviewer identity, API-key scrubbing, scanner recall, and an
  allowlisted sdist, each with tests that fail on the old code.
- **CI not running.** mcp is capped below 2, and the SPA route is excluded from
  the schema. All three workflows are green.
- **Non-reproducible FS benchmarks.** All three sampling sources are seeded,
  and the published tables are artifact-backed and test-checked.

### Closed since August 6

- **Release hygiene** *(was risk 1, immediate)*. The 76 uncommitted paths have
  been split, reviewed, and committed. The tree now carries two untracked files,
  both documentation or history, and `make verify` passes from it.
- **Candidate-generation scale** *(was risk 2, P0)*. BM25 now executes in
  adaptive chunks sized against a wall-clock budget, verified at 66,879 records
  against the default 60-second client timeout that previously failed outright.
  Chunked and unchunked runs are asserted to produce identical candidate sets.
  The residual concern is narrower and tracked as risk 4 above.
- **Multi-level probabilistic learning** *(was risk 3, P1)*. Categorical EM,
  learned-level persistence, automatic band configuration, production wiring,
  and benchmark ratchets are all shipped and measured. The accompanying claim
  that "binary FS remains materially worse than weighted similarity" was true
  only of text-heavy data and is now stated conditionally: on structured
  multi-field records the ordering reverses. The winning configuration there is
  FS with comparison levels, not the binary model, which collapses to an unfit
  solution on two of the three FEBRL datasets.

## Release-readiness decision

**3.9.0 was released on 2026-10-20** from a commit green on all three CI
workflows in both repositories. It ships the fixes for the two defects that
made a release necessary: an arbitrary-file-write path through the 3.8.0
Workbench export route, and a 3.8.0 `[mcp]` extra that installed mcp 2.x and broke the MCP
server on import. A fresh install from PyPI was checked: `[mcp]` resolves to
mcp 1.30.0, the MCP server imports, and `entity_resolution.canonical_hub`
imports from the installed package.

**3.10.0 followed on 2026-10-21**, adding the shared canonical-hub checks
(issue #4). The deprecated `_wp13` import paths it was to remove stay until
3.11.0, because a known consumer has not yet migrated.

**3.10.1 followed on 2026-11-19**, a fix release (cost accounting, async
pipeline, README). Its first publish failed at the workflow's test step, because
CI on `main` had been red since a7a16b1 on dependency-version-sensitive tests.
They were fixed in 819295d, CI went green on Python 3.10-3.12, and the package
was published from 819295d by workflow dispatch. The `v3.10.1` tag points at
e306a1e, which differs only in those two test files; it was left in place rather
than moved after publication.

**3.10.2 followed on 2026-12-01**, a licence-hygiene release: no GPL package in
a default install, every import declared, and the reported version corrected.
It was tagged on 59a906d after CI passed there on Python 3.10–3.12, published by
the release workflow, and checked by a clean install from PyPI (26 packages,
none GPL; `--version` reports 3.10.2).

The fourteen PRD patches proposed through 3.9.0 were accepted and applied on
2026-10-20, and the shared-checks patch (REQ-CANONICAL-HUB-CHECKS) on 2026-10-21.
FR-7-TIMING (PRD.md:277, ~17 to ~19 minutes, matching the 1,160 s artifact) was
accepted on 2026-11-19 (b026b43), and REQ-DEP-LICENSES on 2026-12-01 (e81d284).
No PRD patch is pending.

## Evidence

- [Product requirements and shipped/open scope](PRD.md)
- [Public benchmark results and scale limits](BENCHMARKS.md)
- [Python CI gates](../.github/workflows/python-package.yml)
- [UI contract/unit workflow](../.github/workflows/ui-contract.yml)
- [UI Playwright workflow](../.github/workflows/ui-e2e.yml)
- [Security posture](../SECURITY.md)
- [June 2026 technical review](PROJECT_REVIEW_2026-06.md)
