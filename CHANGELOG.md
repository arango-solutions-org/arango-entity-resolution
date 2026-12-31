# Changelog

All notable changes to the arango-entity-resolution library will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

**Before you upgrade:** if a pipeline does not name its edge and cluster collections,
its next run stops and asks you to move the existing results. Run
`arango-er migrate-collections` to see what would move, then add `--apply`
([guide](docs/guides/MIGRATION_GUIDE_V3.md#results-from-316-and-earlier)).

### Changed

- **Each collection's results go to collections of its own by default**:
  `<collection>_similarity_edges` and `<collection>_clusters`, instead of `similarTo`
  and `entity_clusters` for every collection. The Workbench, the MCP tools and
  `arango-er status` already looked there, so they showed nothing after a run that
  used the defaults, the README's first example included. This applies to
  `ERPipelineConfig`, `SimilarityEdgeService`, `WCCClusteringService` and
  `get_pipeline_statistics`. Names you set yourself are used as before.
- A run that would use the new names while the collection's results are still under
  the old ones raises `UnmigratedResultsError` before writing. Carrying on would have
  merged pairs that a reviewer had rejected.
- The unused constants `DEFAULT_EDGE_COLLECTION` and `DEFAULT_CLUSTER_COLLECTION` are
  gone from `utils.constants`.

### Added

- `arango-er migrate-collections` moves results, verdicts included, out of `similarTo`
  and `entity_clusters`. It only reports unless given `--apply`.
- `clean_er_results` and `validate_er_results` accept `source_collection`.

### Fixed

- `arango-er repair-clusters` read edges from `similarTo` by default, but clusters
  from `<collection>_clusters`. Both now come from the collection's own.

## [3.16.0] - 2026-12-30

Fixes security problems in the Workbench and in how connections are made, and writes
edges 2.6 to 2.8 times as fast.

**Before you upgrade:**

- With the `llm` extra installed, importing the package used to load a `.env` file. It
  no longer does: export the variables, or load the file yourself.
- A Workbench without a token that you reach under a name other than `localhost`
  needs that name in `ER_UI_ALLOWED_HOSTS`.
- An `https://` `ARANGO_ENDPOINT` is now contacted over `https`. If the server only
  answers over `http`, change it to `http://`.

**Run resolution again** if you used the `lsh` strategy, or resolved several
collections in one database with the default edge and cluster names.

### Changed

- Edges are written four batches at a time instead of one after another. A million
  edges took 4.0 s instead of 11.2 s on one server, and 5.0 s instead of 13.3 s on a
  sharded cluster ([measurements](docs/BENCHMARKS.md#writing-edges)). The stored edges
  are the same: batches that contain the same pair still run in order. Set
  `max_workers` on `SimilarityEdgeService`, or `edge_write_workers` in the address
  pipeline, to change it; `1` restores the old behaviour. In a transaction, batches
  still run one at a time.
- `AddressERPipeline` accepts `edge_batch_size`, which it used to ignore.
- Address edges inserted through the database connection get a `_key` made from their
  pair, as similarity edges do.
- The documentation no longer says that loading address edges through CSV and
  `arangoimport` is 10-20 times faster. That was an estimate; measured, it takes about
  as long as parallel inserts. The warning that recommended it is gone.

### Fixed

- **Two collections resolved in one database no longer damage each other's
  clusters.** The default edge and cluster collections have the same name for
  every source collection, so resolving `products` after `customers` deleted the
  customers' clusters and could join unrelated products that shared keys with
  matching customers. Clustering, cluster validation and the MCP `get_clusters`
  tool now consider only the collection they were asked about. If you resolved
  several collections with the default names, run each one again.
- `validate_clusters` no longer reports a pair a steward rejected as an error.
- An edge the server refuses is logged and no longer counted as created. Before,
  `create_edges` and address matching counted it and said nothing.
- **LSH blocking returned only some of a bucket's pairs.** While putting one pair
  in order it overwrote the record it was comparing, so the rest of the bucket was
  compared with the wrong one: 50 identical records gave 150 pairs, not 1,225.
  Rerun any resolution that used the `lsh` strategy; expect more candidate pairs.
- When a batch of address edges failed, its edges were sent again with every later
  edge, in a request that grew each time. A failed batch is now logged once.
- **`--host` and explicit host arguments win over `ARANGO_ENDPOINT`.** A command
  given `--host localhost` connected to the environment's server.
- The CLI, the MCP server and `arangoimport` accept the same variables for the
  server and the user. An empty `ARANGO_PORT` means the default port.

### Security

- **An `https://` `ARANGO_ENDPOINT` is no longer contacted over `http`.** The CLI
  and the Python API dropped the scheme and sent the password unencrypted. They
  and `arangoimport` now also honour `ARANGO_TLS`.
- **Importing the package no longer loads a `.env` file.** LiteLLM did that as a
  side effect, which could point a connection at another server. If you relied on
  it for your LLM key, export the key, or load the file yourself.
- **A crafted `Host` header no longer skips the Workbench's token check.** It did
  with Starlette 1.0.0 and earlier; the `ui` extra now needs 1.0.1 or later.
- **A Workbench without a token refuses other websites.** On loopback it answers
  only to `localhost`, `127.0.0.1` and `::1`, and rejects writes sent by a page on
  another site. If you reach it through a proxy under another name, put that name
  in `ER_UI_ALLOWED_HOSTS`.
- **A pipeline run started from the Workbench can no longer choose where records
  and API keys are sent.** Its config could name any environment variable, the
  database password included, and any address. Allow an address or a key variable
  that is not the provider's own with `ER_UI_LLM_BASE_URLS` and
  `ER_UI_LLM_API_KEY_ENVS`. `arango-er run` is unchanged.

## [3.15.12] - 2026-12-28

Works with `column-fingerprints` 0.8.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.9.0`. With 0.8.0
  installed, the field profiler recognises dates without separators: `20201231`,
  `20201231T143000Z`, `20201231 14:30`, and `20201231143000` when the field's name
  suggests a time. They are now `date`, compared exactly. Before, digits alone were
  typed `phone`, and the others `id` or `short_string`.
- CI's integration job runs the vector index tests, and fails if they are skipped.

## [3.15.11] - 2026-12-28

Works with `column-fingerprints` 0.7, and stops merging different streets.
**Address matching gives different results: run address resolution again** (see Fixed).

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.8.0`. With 0.7.0
  installed, the field profiler recognises dates with an English month name:
  `August 14, 2020`, `14-Aug-2020` and `14-Aug-20`, with or without a time, and the
  formats of email headers and Unix. They are now `date`, compared exactly. Those with
  spaces were typed `address` and the rest `short_string`.
- The documentation was checked against the code and corrected. The changes most
  likely to matter to a reader:
  - The pipeline's `embedding:` section starts and health-checks a runtime. It does
    not write embeddings, which the README and guides implied; Platform Setup now
    shows how to generate them.
  - `runtime: onnxruntime` needs `onnx_model_path`. The examples omitted it, and
    used the runtime name `onnx`, which is rejected.
  - The Custom Collections and v3 migration guides are rewritten. They described a
    Foxx service, a `SetupService` and arguments that do not exist.
  - `config/er_config.example.yaml` no longer sets sections nothing reads, or the
    deprecated `arangosearch` strategy.
  - Speed, memory and model-compatibility figures without a recorded measurement
    are gone. CoreML is no longer described as faster than the CPU: it was slower in
    our own development runs.
  - Plans and reports from earlier versions open with a "Historical document" note.
- `tests/test_docs_conformance.py` now checks every current document, not only the
  README: Python examples against the real signatures, `arango-er` commands, YAML
  through the config loader, file paths, and the API reference's command and tool
  tables against the registries.
- CI runs the integration tests, against a database it starts itself. The unit run
  gains 17 tests that were left out because their names contain "benchmark" or
  "performance", among them the check on the README's results table.

### Fixed

- `docs/validation/validate_metrics.py` imported a package that no longer exists, so
  the enrichment results could not be reproduced. It runs again and gives the
  published numbers.
- `arango-er embedding-benchmark` failed on every run, because it passed arguments
  `EmbeddingService` does not take. It works, and its timing leaves out loading the
  model.
- `arango-er address-resolve` failed on every run, and so did address resolution with
  clustering from Python or a pipeline config. Both work, and `AddressERPipeline`
  reports the clusters and pairs it found instead of none.
- Address matching merged different streets in the same city, state and postal code:
  - It deleted lower-case letters, so `100 Main Street` and `100 Maple Square` were
    one street.
  - It deleted spaces, so `1 23RD ST` and `12 3RD ST` were one street. Repeated
    spaces still count as one, but `100 MAINSTREET` no longer matches
    `100 MAIN STREET`.

  **Results change: run address resolution again.** Clusters already stored may
  contain addresses that these two faults merged.
- `EmbeddingService` no longer needs database credentials to compute embeddings. It
  opens the configured database when embeddings are read or stored.
- Two test runs at once no longer share a database container that one of them
  stops when it finishes.
- `scripts/publish.sh` could upload code to PyPI that is in no public repository,
  because it never looked at Git. It now refuses a PyPI upload unless the commit is
  on the default branch of the repository the PyPI page links to, that repository
  can be read without signing in, and nothing is uncommitted. TestPyPI uploads are
  unchanged. The script also works from any directory; before, it built whatever
  project the shell was in.

## [3.15.10] - 2026-12-26

Works with `column-fingerprints` 0.6.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.7.0`. With 0.6.0
  installed, the field profiler recognises more dates and timestamps:
  - Dates with the year first (`2020/12/31`) and dates followed by a time
    (`12/31/2020 14:30`, `31.12.2020 14:30`, `2020/12/31 14:30`) are now `date`,
    compared exactly, instead of `short_string`. With AM or PM
    (`12/31/20 2:30 PM`) they were typed `address`.
  - Dates such as `31.12.99` are now `date` instead of `code`: they were taken for
    version numbers.
  - `12/31/20` and `2020-12-31 14:30` stay `date` and now report a fingerprint.
  - A field where every date fits more than one order keeps its old type.

## [3.15.9] - 2026-12-25

Works with `column-fingerprints` 0.5.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.6.0`. With 0.5.0
  installed, the field profiler recognises six more formats:
  - Dates written `31.12.2020`, `31-12-2020` or `12-31-2020` are now `date`. The
    profiler's own pattern typed them `phone`, which compared their digits with
    phone priors. A field where every date fits both day-first and month-first
    order, and has no dots, keeps its old type.
  - Times of day (`09:41`, `09:41:00`) are now `date`, compared exactly, instead
    of `short_string`.
  - Years, latitudes and longitudes stay `numeric` and now report a fingerprint.

## [3.15.8] - 2026-12-25

Works with `column-fingerprints` 0.4.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.5.0`. No type was
  added or renamed, but with 0.4.0 installed some fields profile differently:
  - Five-digit values with a leading zero, in a field whose name does not say
    ZIP or postal code, are now `numeric` instead of `postal_code`, so a
    generated configuration gives them less weight. Rename the field or set its
    comparator if they are ZIP codes.
  - Four-part version numbers (`1.2.3.4` in `app_version`) are no longer typed
    as IP addresses. Year ranges and part numbers (`2014-2015`, `123-4567`) lose
    their phone fingerprint, but the profiler's own pattern still types them
    `phone`.
  - Null markers such as `N/A` no longer stop a field from being recognised,
    and a code field that holds one value throughout (a `state` that is always
    `CA`) is now a `code`.

## [3.15.7] - 2026-12-13

Works with `column-fingerprints` 0.3.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.4.0`. Version 0.3.0
  rewrites its rules' regexes so they read the same in SHACL, and no longer
  accepts a digit from another script (such as Arabic-Indic) as a digit. No
  type was added or renamed, so field profiling maps every type as before.

## [3.15.6] - 2026-12-13

The `arangoimport` password no longer shows in the process list.

### Security

- `arangoimport_jsonl` and the address pipeline's CSV edge loader no longer
  put the database password on `arangoimport`'s command line, where any user
  on the machine could read it with `ps`. The command line carries
  `--server.password @AER_ARANGOIMPORT_PASSWORD@`, and the password reaches
  `arangoimport` in that variable in its environment, which only its owner
  and root can read.

## [3.15.5] - 2026-12-13

Bulk loads through `arangoimport` go to the server the database object is
connected to.

### Fixed

- `arangoimport_jsonl(..., db=...)` and the address pipeline's CSV edge loader
  now import into the server the database object is connected to. They read
  the host and credentials from attributes python-arango does not have, so
  they used `ARANGO_*` environment variables or, failing those,
  `http://localhost:8529` with an empty password, whatever `db` pointed at.
  The scheme is kept, so an `https://` database is no longer contacted over
  plain HTTP.
- `get_arangoimport_connection_args(db)` takes every value from `db`, and
  environment variables no longer override them. It raises `ValueError` for a
  database it cannot read or one that authenticates with a superuser token,
  instead of guessing. Without `db` it reads the environment and defaults as
  before. The address pipeline falls back to inserting through `db` when the
  connection cannot be read.

## [3.15.4] - 2026-12-12

Works with `column-fingerprints` 0.2.

### Changed

- The `column-fingerprints` requirement is now `>=0.1.0,<0.3.0`. Version 0.2.0
  adds no rule and changes no result; it tells a caller which rules its regex
  and code list fully state. Field profiling types every field as before. The
  old `<0.2.0` cap stopped a project that needs 0.2 from installing this
  library alongside it.

## [3.15.3] - 2026-12-07

`arango-er ui` and the other CLI commands report an unreachable ArangoDB at
once instead of after about 18 seconds of retries.

### Fixed

- `arango-er ui`, and every CLI command that connects, took about 18 seconds
  to report a server that was not there: python-arango retries a failed
  connection three times with 2 and 4 second backoffs, and its host resolver
  repeats that three times. The CLI now makes one quick probe first (no
  retries, a 3 second timeout) and reports an unreachable server at once;
  `arango-er ui` against one now starts in a few seconds. A server that
  answers, even with 401, is connected to as before, with the usual retries.

## [3.15.2] - 2026-12-07

Releases now ship the Workbench's web frontend. No wheel or sdist through
3.15.1 contained it, so `arango-er ui` and `arango-er demo` installed from PyPI
served `{"detail": "Not found"}` instead of a page.

### Fixed

- The publish workflow builds the frontend (`ui/`, `npm run build`) before
  packaging, and both the wheel and the sdist name the gitignored build output
  (`src/entity_resolution/ui/static`) as an artifact; hatch left it out
  before. `scripts/check_dist_contents.py` runs before the upload and refuses
  a wheel or sdist without `index.html` and its JavaScript.
- Where the frontend is missing (a source checkout that has not built it),
  `arango-er ui` and `arango-er demo` say so, with how to fix it, and the
  Workbench's address answers with that explanation instead of a bare 404.

## [3.15.1] - 2026-12-07

The Workbench's review queue shows who decided each pair and why, and opens
on what needs a person. Optimize Thresholds learns from reviewers' verdicts
only and sets the band for the next run. The demo opens on its data.

### Added

- `arango-er ui --collection NAME` opens the Workbench on that collection
  when the browser has none selected, and `arango-er demo` opens on its
  `companies` data. A first visit used to start with no collection and every
  page empty, which read as "not connected". `/api/health` reports it as
  `default_collection`.

### Fixed

- The review queue showed no verdict on any pair. The card read the model's
  decision from `llm_verdict`, which nothing writes (the store records
  `decision` and `source`), so a pair the model had rejected looked like a
  proposed match. The card now shows the model's or the reviewer's verdict,
  and the model's reasoning, which `FeedbackStore` now stores (it was
  discarded). Its score is the one the pair was judged at; it showed a
  re-score with default weights, so a pair sent to the model from inside the
  band could read 0.88.
- The review queue opened on every verdict, lowest score first, so the first
  pairs were the model's clearest rejections. It now opens on model verdicts
  no person has reviewed, highest score first.
- "Pending" counts model verdicts no person has confirmed or corrected, and
  "resolved" counts human verdicts, on the dashboard, the sidebar badge and
  the review page (`FeedbackStore.review_counts`). In 3.15.0 pending meant
  "decided neither match nor no_match"; only decisive verdicts are stored, so
  it was always 0.
- Optimize Thresholds fitted the review band to every stored verdict, the
  model's own included, so it tuned the band to agree with the model it
  routes pairs to; and it saved nothing. It now chooses the band with
  `select_review_band` from human verdicts only, declines with the reason
  when fewer than 20 of them are matcher errors, and otherwise writes the
  band into the latest pipeline run's config, audited. The banner shows the
  band the next run will use and whether it is the unmeasured default.
- The Threshold Tuner's apply answered 404 for every run made from a real
  config: it looked for the collection under `collection`, and the config
  loader reads `collection_name`. The pipeline page's config summary read the
  same wrong key, and its paste box suggested it.
- The pre-push hook's full test run (`scripts/run_tests_with_temp_arango.sh`)
  ran whichever `pytest` came first on PATH, which can lack the project's
  dependencies; it now uses the repository's `.venv` (or `PYTHON_BIN`) and
  stops with an install hint when that has no pytest. Its temporary ArangoDB
  is published on 127.0.0.1 only, and the integration fixture now uses it
  through `ARANGO_TEST_*` instead of starting a second container.

## [3.15.0] - 2026-12-07

`arango-er demo` resolves fictional company records from three systems and
opens the steward Workbench on the result. Running it exposed four Workbench
pages that read fields the pipeline never writes; they are fixed. The 2025
presentation demo is removed.

### Added

- `arango-er demo` (also `arango-er-demo`) resolves fictional company records
  from three systems, a CRM, billing and web sign-ups, and opens the steward
  Workbench on the result. It starts its own ArangoDB in Docker, published
  only on 127.0.0.1 with a random root password, or uses a server given by
  `--host`/`--port`. On a server it uses a database of its own (`aer_demo`)
  and refuses one that holds anything else. With Ollama running, a local
  model checks the uncertain pairs (`--llm none` skips this; a hosted model
  can be named, and then receives the demo's records). The data, loader and
  resolver are in `entity_resolution.demo`.

### Fixed

- The Workbench's cluster page was blank for every cluster the pipeline made.
  Its graph route read each edge's score from `confidence`, but pipeline
  edges store it as `similarity`, so every score came back null and the page
  crashed formatting it. The route now reads `similarity`, falling back to
  `confidence` for edges `CrossCollectionMatchingService` wrote before 3.14.0.
- A pipeline-built golden record's page listed no source records and showed
  a dash in every Source column. The provenance route looked for members in
  `_merged_keys`, which only the Workbench's own merges write, and the page
  read a `provenance` field nothing writes. The route now finds members in
  `memberKeys`/`memberIds` too, and returns the record's values apart from
  its metadata (cluster id, member ids, run id), its `fieldProvenance`, and
  the fields whose members disagreed. The page shows, per field, which record
  the value came from, the rule that chose it, and how far the members agreed.
- The dashboard's "Pending Reviews" always showed 0: it read a `pending` count
  the review stats route did not return. The route now returns `pending`
  (verdicts that decided neither match nor no_match) and `resolved`, and the
  dashboard, the sidebar badge and the review page all use them. The badge
  used to count every verdict.
- The Workbench's run history showed a dash for the cluster count, and the
  results card after a run showed no cluster or candidate counts: both read
  flat keys, but a pipeline run reports each stage under its own key
  (`clustering.clusters_found`, `blocking.candidate_pairs`).

### Removed

- The 2025 presentation demo: the `demo/` folder, `scripts/setup_demo_database.py`,
  `scripts/demo_walkthrough.py`, `scripts/entity_resolution_demo.py`,
  `scripts/focused_er_demo.py`, and `entity_resolution.demo.demo_manager` with
  the package-level `get_demo_manager`, `run_presentation_demo` and
  `run_automated_demo`. They used the pre-3.0 API, and the setup script did not
  compile. `arango-er-demo` now runs the new demo.
- `arango-er-mcp --demo` no longer looks for a server on `localhost:8529` with
  an empty password and replaces an `er_demo` database it finds there. It
  starts its own container, as `arango-er demo` does, published only on
  127.0.0.1 with a random password rather than on every interface with a
  fixed one, and loads the same data.

## [3.14.0] - 2026-12-05

Cross-collection matching compares every source record, keeps one edge per
pair with any verdict on it, and can keep several matches per record and
score them with `WeightedFieldSimilarity`. It also works around an ArangoDB
3.12.12 bug that left all but the first record of a batch without candidates.

### Fixed

`CrossCollectionMatchingService.match_entities` (and the
`resolve_entity_cross_collection` MCP tool built on it):

- **Some source records were never compared.** Batches were taken with
  `LIMIT offset` over "sources with no edge yet", a set each batch's own
  edges shrank, so every batch after the first skipped records. A batch with
  no match also ended the run. Batches are now taken in `_key` order, each
  starting after the last key of the one before: every source record is
  visited once. `offset` still skips that many records first.
- **Edges another process wrote made sources look matched.** A source was
  skipped when any edge in the edge collection pointed to it. Only edges this
  service wrote (`match_details.method == "cross_collection_matching"`) count
  now, and `skip_matched=False` re-scores every source.
- **A re-run duplicated edges and had nowhere to keep a verdict.** Edges had
  random keys and were inserted again. Each edge is now keyed by its pair, the
  same key `SimilarityEdgeService` and `FeedbackApplicationService` use, and
  written in update mode: a re-run refreshes the score and keeps `confirmed`
  and `suppressed`. A pair marked `suppressed` (a human "not a match") is never
  proposed again. Edges also carry `similarity` (equal to `confidence`).
- **The BM25 path searched no text.** It matched only the blocking fields
  exactly, and with no blocking field it built a bare `SEARCH`, which is
  invalid AQL. `search_fields` now name the fields searched as text (tokens
  shared through `search_analyzer`, default `text_en`); with neither search
  nor blocking fields the search view is not used.
- **A failed batch ended the run with only a log line**, and a failed edge
  write returned 0 silently. Each failed batch is now reported in the result
  (`failed_batches`, `errors`) and the run goes on.
- **On ArangoDB 3.12.12 only the first source record of a batch got
  candidates** when matching without blocking or search fields, if the
  target collection has an `mdi-prefixed` index. The server returns rows from
  a correlated subquery that reads through such an index only on its first
  iteration, and the targets were read inside the per-source subquery. With
  no blocking or search field the targets are now read once, before the
  source loop, which also saves a scan per source.

### Added

- `match_entities(top_k=...)`: keep the best `top_k` targets per source
  record (default 1, as before).
- `configure_matching(field_algorithms=..., field_policies=...,
  handle_nulls=...)`: score candidates with `WeightedFieldSimilarity` (any of
  its algorithms per field, such as Jaro-Winkler) instead of the AQL
  Levenshtein score. `candidate_limit` caps the candidates scored per source.
- One collection can be matched across two slices of itself (two
  ontologies, two tenants): a record is never matched to itself, and the
  source-and-target warning is given only when the source and target filters
  do not set one field `equals` to different values.
- MCP `resolve_entity_cross_collection` options:
  `retrieval.source_filter` (any filter operator, including `equals`),
  `retrieval.top_k`, `blocking.search_fields` and
  `similarity.field_algorithms`.
- Result fields: `scoring`, `search`, `failed_batches`, `errors`.

## [3.13.0] - 2026-12-04

Field profiling recognises standard identifiers, codes and formats, and
filters now behave the same in every blocking and matching path. Python 3.11
or later is required.

### Changed

- **Python 3.11 or later is required.** Python 3.10 reached end of life in
  October 2026, and the new `column-fingerprints` dependency needs 3.11. On
  3.10, pip keeps installing 3.12.x.
- Field profiling (`arango-er profile`, `FieldProfiler`, the `profile_fields`
  MCP tool and the Workbench profile page) now recognises standard formats
  with the [`column-fingerprints`](https://pypi.org/project/column-fingerprints/)
  library before its own patterns: 46 identifiers, codes and formats, with
  check digits where the standard has them, and the field's name as evidence
  for codes that are only digits (a nine-digit `duns` field is a DUNS number,
  a nine-digit `qty` is not). Recognised fields get one of three new types:
  - `standard_id` (IBAN, payment card, LEI, ISIN, NPI, VIN, UUID, IP
    address...): compared exactly on letters and digits, so
    `GB82 WEST 1234 5698 7654 32` and `GB82WEST12345698765432` agree;
  - `code` (ISO country, currency and language codes, US states, time zones,
    ICD-10-CM): exact, at a low seed weight, since many unrelated records
    share a country;
  - `postal_code` (US ZIP, Canadian and UK postal codes): exact after
    dropping the space or hyphen.

  Emails, phone numbers and dates keep their types. Each profiled field
  reports what was recognised in `fingerprint` (id, label, standard, match
  rate, whether the name agreed, personal-data level), and the Workbench
  shows the label beside the type. Fields typed differently than before:
  card numbers written with spaces were `phone`; IBANs were `address` or
  `short_string`; country codes were `short_string`, compared case-sensitively
  (`US` and `us` scored 0) at a seed weight of 0.5, as strong as a name. A
  config generated before this release is unaffected until it is regenerated.

### Fixed

- `HybridBlockingStrategy` had its own filter builder that honoured only
  `not_null` and `min_length`, only on fields in `search_fields`, and only on
  the source record of each pair. It ignored `equals`, `in` and `not_equal`
  on every field, `max_length`, `contains` and `regex` on every field, and
  any operator other than `not_null` on a field outside `search_fields`; it
  also read `min_length: N` as "longer than N". An `equals` filter such as
  `{"account_id": {"equals": ...}}` was ignored, so pairs it should have
  excluded were generated. It now uses the shared filter builder, like BM25 blocking:
  every operator applies to both records of a pair, and `min_length` means
  "at least" (`min_length: 0` now keeps empty and null values). Callers that pass such
  filters will get fewer candidate pairs.
- `CrossCollectionMatchingService` silently ignored the `in`, `max_length`,
  `contains` and `regex` custom filters, and any unknown operator. It now
  uses the shared filter builder. `configure_matching` now raises
  `ValueError` for:
  - an unknown operator;
  - a filter that is not a mapping;
  - a `min_length` or `max_length` that is not a non-negative integer
    (`"3"`, `3.0` and `True` were coerced before);
  - an `in` value that is not a list;
  - an invalid field name (previously an error only at match time).

  This also applies to the MCP `retrieval.target_filter` option. Filter
  bind-variable names change from `_filter_s_0_eq` style to
  `_filter_s_<field>_equals` style.
- `CrossCollectionMatchingService` ignored target filters on the BM25 path
  (the default when a search view is set): the bind variables were built but
  the conditions were never added. They now apply after the `SEARCH` clause,
  as on the Levenshtein path, so the best match that passes the filter is
  chosen. Callers with target filters will get different or fewer matches.
- The shared filter builder gave two fields whose names normalise alike
  (`addr.state` and `addr_state`) the same bind-variable name, so the later
  value overwrote the earlier one. A colliding name now gets a numeric
  suffix; the first field with a given name keeps it.

### Removed

- Unused helpers in `entity_resolution.utils.algorithms`: `validate_email`,
  `validate_phone`, `validate_zip_code`, `validate_state`,
  `get_default_validation_rules`, `normalize_field_value` and
  `extract_field_features`. Nothing in the library called them and they were
  not exported; `soundex` stays.
- The Foxx code paths left in the deprecated `BlockingService`,
  `SimilarityService` and `ClusteringService`: private methods that nothing
  called, three of which called a helper removed in 2.0. Public methods are
  unchanged.
- `PERFORMANCE_LIMITS`, `FOXX_CONFIG` and the module-level
  `get_foxx_service_url` in `entity_resolution.utils.constants` (also
  reachable as `entity_resolution.utils.*`). Nothing used them.
  `Config.get_foxx_service_url` is unchanged.

## [3.12.3] - 2026-12-02

A packaging and documentation release. It changes no code.

### Changed

- `LICENSE` is now the canonical Apache License 2.0 text. The file shipped
  until now reworded three clauses and replaced the standard appendix, so
  GitHub could not identify the licence and showed none. The copyright
  notice moves to a new `NOTICE` file, which the sdist and wheel include.
- The PyPI summary describes the project as an open-source accelerator for
  entity resolution on ArangoDB. It said "production-ready entity resolution
  system", a claim the README had already dropped as unmeasured.
- The README opens with the problem the library solves and adds a "Try it in
  five minutes" section: start ArangoDB with Docker, `pip install`, and
  resolve six sample records into two entities. It needs nothing from the
  repository, and an integration test runs it as printed.
- `SECURITY.md` asked for vulnerabilities to be reported in a public issue,
  or to a placeholder address. Report them privately to ArangoDB's Chief
  Security Officer instead; the address is in the file.
- New `CONTRIBUTING.md`: setup, the checks a pull request must pass,
  integration tests against a disposable ArangoDB, and the testing rules.

## [3.12.2] - 2026-12-02

A patch release for 3.12.0's graph relations, from the first measurement of
them. Under Fellegi-Sunter the combined `graph_context` score was counted
beside the relation scores it is built from, and `features: []` could not
switch off the union features.

**Upgrading:** if you trained a Fellegi-Sunter model with
`similarity.graph_context.relations` on 3.12.0 or 3.12.1, re-run
`arango-er estimate`. The model's field set, and so its configuration hash,
changes. The old model is not loaded, and the run says so.

### Added

- `docs/BENCHMARKS.md` § Graph evidence on ontology matching: OAEI Anatomy
  (2,744 mouse classes against 3,304 NCI classes, 1,516 reference pairs)
  measures 3.12.0's per-relation graph evidence. It is real but nearly useless
  here. As a weighted field it lowers the best F1 at every weight tried; under
  Fellegi-Sunter with comparison levels it adds 0.006 (0.7615 to 0.7674); and
  comparing neighbours by their known identity changes neither result.
  Reproduce with `scripts/benchmark_oaei_anatomy.py`; the committed artifact is
  test-checked against the section.

### Fixed

- Under Fellegi-Sunter, `graph_context` (the weighted combination of the
  relation scores) entered the comparison vector beside the relation scores it
  is computed from. That counted the same evidence twice and overstated it. It
  now enters only when weighted in `field_weights`. This changes the
  configuration hash of Fellegi-Sunter models trained with `relations` in
  3.12.x, so re-run `arango-er estimate` for them.
- `similarity.graph_context.features: []` fell back to the three default union
  features, so a relations-only context could not be configured. An empty list
  now means none; omitting the key still means the defaults.

## [3.12.1] - 2026-12-02

A patch release: configs the field profiler generates no longer raise the
unknown-key warning 3.12.0 introduced, and a guide example that raised
`TypeError` is corrected.

### Fixed

- The similarity section the field profiler emits (`arango-er profile
  --emit-config`, the MCP `profile_fields` tool, and the Workbench profile
  route) carried `m_priors` and `u_priors`, which nothing reads, so every
  generated config raised 3.12.0's unknown-key warning. They are no longer
  emitted; every remaining key is one the pipeline reads. The per-type seed
  priors stay in the profile itself (`fields.<name>.config.m_prior`/`u_prior`).
  EM estimates m/u from data and takes one starting value for all fields.
- `docs/guides/ADVANCED_MODULES_GUIDE.md` called `BM25BlockingStrategy` with
  `view_name`, a parameter it does not take; it is `search_view`.

## [3.12.0] - 2026-12-02

A minor release for consumers that keep many independent slices in one
collection, as arango-ontoextract keeps every ontology in one (issue #7).
Blocking filters, a run `scope`, several blocking strategies in one run,
edge metadata, per-relation graph evidence compared by attribute and
weighted like any field, and exact, match-only and cosine fields all come
from pipeline config. The `services.*_wp13` import paths announced for
removal are removed.

Where issue #7 left a design choice open, these defaults are taken, and
each is stated where it applies below: a scope is a mapping of record
fields to values; an edge is in scope when both of its records are; a
relation neither record has a neighbour over is unknown, not 0; neighbour
identity is one attribute that each relation can override; and scoped
cluster keys are the scope's values plus a hash of the members.

**Upgrading:**
- Import the canonical-hub resolver from `entity_resolution.canonical_hub`;
  the `services.fabric_*_wp13` paths are gone.
- A pipeline re-run now refreshes the score and metadata of an edge it
  finds again; verdict flags are kept (see Changed).
- Scores change for text with Unicode compatibility forms (NFKC is now
  applied), and for fields whose stored value is `0` or `false`, which were
  compared as missing. Set `similarity.normalization.unicode: null` to keep
  the old text behaviour.
- `similarity.graph_context.max_hops: 3` is now a validation error; it was
  walked as 2.
- A graph-context edge collection that does not exist, or a failed
  neighbour fetch, now raises instead of silently dropping graph evidence.
- BM25 `min_length` means "at least", and a bad blocking filter fails when
  the strategy is built.

### Removed

- `entity_resolution.services.fabric_canonical_hub_resolver_wp13` and
  `entity_resolution.services.fabric_arango_vector_provider_wp13`, deprecated
  since 3.9.0. Import from `entity_resolution.canonical_hub`.

### Added

- `blocking.filters` in pipeline config: `{field: {operator: value}}` filters
  passed to every strategy the pipeline builds, restricting **both** records of
  every candidate pair. This lets one collection hold several scopes (for
  example, many ontologies) and be resolved one scope at a time.
- A `UserWarning` for config keys that nothing reads, naming the closest key a
  section did read. Every section dropped unknown keys silently, so a misspelt
  key ran its default. It already flags `similarity.m_priors` and `u_priors`,
  which the field profiler emits and nothing consumes.
- `scope: {field: value}` in pipeline config resolves one slice of a shared
  collection, as arango-ontoextract does with one ontology among many
  (issue #7, item 6). Blocking reads only records in the scope, on both sides
  of every pair; every edge the run writes carries the scope; clustering
  follows only edges whose two records are in it, under every backend
  including GAE; and storing replaces only that scope's clusters instead of
  truncating the collection. Scoped clusters have stable keys (the scope's
  values plus a hash of the members, `onto_a_3f9c...`) and carry `scope`.
  Membership is decided by the records, not by the stamp on the edge, so
  Workbench verdict edges and edges written before the scope was set still
  count. `WCCClusteringService(scope=...)` and
  `GoldenRecordPersistenceService(scope=...)` take the same mapping; the
  golden service then builds from and retires only that scope's records.
- `edges.metadata` (a fixed mapping such as `{run_id: r42}`) and
  `edges.include_field_scores` in pipeline config: the pipeline wrote
  `similarity` alone, so per-field scores and caller fields were lost
  (issue #7, item 8). Names a run or verdict owns (`similarity`,
  `suppressed`, `_from`, ...) are rejected.

- `blocking.strategies` runs several blocking strategies in one pipeline run
  and combines their pairs by `blocking.merge_mode` (`union`, the default, or
  `intersection`), as arango-ontoextract needs for token plus vector blocking
  (issue #7, item 7). Each entry names its `strategy` and overrides the
  section's settings, so shared ones such as `fields` are written once; its
  `filters` add to the section's, and the scope applies to every entry. A
  misspelt key inside an entry is reported like any other. The run report
  gives each strategy's pair count under `blocking.strategies`.
- `MultiStrategyOrchestrator.from_config()` builds `vector`, `lsh` and
  `graph_embedding` entries too; it built `collect` and `bm25` only. The
  pipeline and the orchestrator now construct strategies through one builder,
  `entity_resolution.strategies.factory.build_blocking_strategy`.

- Graph relations in `similarity.graph_context.relations` (issue #7,
  items 2-4): each names one edge collection with a `direction` (`outbound`,
  `inbound`, `any`), a `weight`, and optional `edge_filters` and
  `vertex_filters` (the `blocking.filters` operators), and is scored on its
  own as `graph_<name>`, the Jaccard of the two records' neighbours over it;
  `graph_context` combines the relations by weight. `neighbor_identity`
  (globally, or per relation) compares neighbours by an attribute such as
  `uri` instead of `_id`, so two imports of an ontology, whose parents are
  different documents with the same `uri`, share those parents. Neighbours
  are read through the edge index and `DOCUMENT`, so no traversal `WITH`
  clause is needed on a cluster. `edge_collections` remains as the undirected
  shorthand and its features are unchanged.
- Graph features can be weighted in `similarity.field_weights` like any
  attribute (issue #7, item 1); they reached the score only under
  Fellegi-Sunter. A relation neither record has a neighbour over is unknown
  (`None`): it leaves the weighting, and takes the null level under
  Fellegi-Sunter, rather than scoring 0. Naming a graph feature the context
  does not produce is a validation error.

- Field algorithms `exact` (equal after normalisation) and `cosine` (the
  cosine of two stored vectors, clamped to [0, 1]), and
  `similarity.field_policies` with `match_only`: an exact agreement counts,
  and anything less is unobserved rather than a 0 with full weight, under
  both weighted and Fellegi-Sunter scoring (issue #7, the smaller asks).
  `cosine` is per-field only; a value that is not a vector of the other's
  length is skipped as missing.
- `similarity.normalization` sets the text normalisation applied before
  comparison: `unicode` (default `NFKC`), `fold_accents` (default off),
  `case` (`upper`, `lower` or `casefold`), `strip`,
  `remove_extra_whitespace` and `remove_punctuation`; the pipeline never
  passed one. Per-field transformers `nfkc` and `fold_accents` exist too.
  Exact blocking still compares stored values: block on a computed field to
  normalise there.

### Fixed

- Vector and BM25 blocking applied filters to the source record only, so a
  candidate outside the filter could pair with one inside it. Both now filter
  both sides. Vector honoured only `equals` and `in`, and BM25 only `not_null`
  and `min_length` on two fields; both silently skipped every other operator.
- No Unicode normalisation ran before field comparison, so a fullwidth
  "Ｐｅｒｓｏｎ" scored 0.0 against "Person" with Jaro-Winkler. Values are now
  NFKC-normalised by default, which changes scores only for text with
  compatibility forms (fullwidth, halfwidth, circled, Roman numerals...).
- The record fetch for scoring returned `doc.field || ""`, which turned a
  stored `0` or `false` into an empty string that was then skipped as
  missing. Stored values are now compared as they are.
- A graph-context edge collection that does not exist raised nothing: it was
  skipped with a debug message, and any failure while fetching neighbours
  was swallowed, so every pair was scored without its graph evidence and the
  run reported success. Both now raise.
- `similarity.graph_context.max_hops` accepted 3 but walked at most two hops.
  It is now 1 or 2, and 3 is a validation error.
- `BatchSimilarityService.compute_similarities_detailed()` scored every pair
  with the weighted average even when `scoring_method` was `fellegi_sunter`,
  so the detailed path and the plain path disagreed about the same pair. Both
  now score through one function; results also report `scoring_method`.

### Changed

- `CrossCollectionMatchingService` warns when one collection is both source
  and target: it then matches records against themselves and writes each
  pair twice. Deduplicating one collection is the pipeline's job, with
  `scope` for one slice of it (issue #7 asked whether it works).
- One filter builder (`utils.aql_builders.build_aql_filter_conditions`) serves
  every strategy and the ANN adapter. Every value is now a bind parameter,
  lengths included. An unknown operator, a non-mapping spec or a non-integer
  length raises `ValueError` when the strategy is built; these used to be
  skipped or fail later. Filters gain an `in` operator.
- BM25's `min_length` now means "at least", as in every other strategy. It
  meant "longer than".
- A pipeline re-run now refreshes the score and metadata of an edge it finds
  again; the first write used to win, so an edge kept its first run's score
  forever. A steward's `suppressed`/`confirmed` verdict is kept, since a run
  never writes those attributes. `SimilarityEdgeService.create_edges()` and
  `create_edges_detailed()` take `update_existing=` (default `False`).
- `FeedbackApplicationService` keys clusters with the same function as a scoped
  pipeline run (`utils.scope.cluster_key_for`); unscoped keys are unchanged. A
  re-cluster inside one scope keeps the scope, so the next scoped run replaces
  its documents instead of leaving them beside its own.

## [3.11.0] - 2026-12-01

A minor release: two shipped defects fixed (one with a data repair), the
review band made measurable, persisted models scoped to their configuration,
and Python 3.13 support. The deprecated `services.*_wp13` import paths are
**not** removed in this release, as 3.10.x announced: a known consumer has not
migrated, so their removal moves to 3.12.0 and the warnings say so.

**Upgrading:** if you ran `ConfigurableERPipeline` or `AddressERService` before
3.11.0, run `scripts/migrations/002_repoint_vertices_edges.py` once, then
re-run clustering. Until then, steward "no_match" verdicts on pipeline-created
pairs do not take effect (see Fixed).

### Added

- `entity_resolution.learning.review_band` (PRD REQ-L05): the product can now
  report what share of its errors fall inside an LLM/human review band.
  `measure_review_bands(scores, labels, threshold)` gives each candidate band's
  pair count, error share and the F1 a perfect adjudicator would reach;
  `select_review_band(...)` derives the narrowest band holding a target share
  of the labelled errors, and declines with a warning when fewer than 20 have a
  score; `labelled_scores_from_feedback(store)` builds the input from human
  verdicts. `scripts/measure_review_band.py` now produces the published band
  table through the same code (identical output on 30 synthetic datasets).
- `LLMMatchVerifier.review_band()` reports the band in use and whether it is
  the unmeasured default, configured, or derived from feedback. A pipeline run
  that uses the default logs a warning and records it under
  `active_learning.review_band`.

### Fixed

- **Steward verdicts did not bind on edges the pipeline created.**
  `ConfigurableERPipeline` wrote similarity edges and cluster members as
  `vertices/<key>` because it never passed `vertex_collection`; the Workbench
  addresses the same pair as `<collection>/<key>`, which hashes to a different
  edge key. A "no_match" verdict therefore suppressed a second edge while the
  pipeline's edge stayed active, and re-clustering merged the pair again. Golden
  records inherited the wrong ids, so their keys differed from the Workbench's.
  The pipeline and `AddressERService` now pass the collection, and a run warns
  while legacy edges remain. Repair existing data with
  `scripts/migrations/002_repoint_vertices_edges.py` (idempotent, `--dry-run`),
  which keeps verdict flags and steward `fieldOverrides`, then re-run
  clustering. Reproduced and verified against ArangoDB 3.12.
- `CrossCollectionMatchingService.match_entities()` failed on every call against
  a real database (`ERR 1552: bind parameter '@target_collection' was not
  declared`): each query now receives only the parameters it declares
  (`utils.aql_builders.declared_bind_vars`). The test fakes now reject
  undeclared parameters as ArangoDB does.
- `FeedbackStore.record_human_correction()` stored `score: 0.0` unless the
  caller passed a score, and neither Workbench verdict route did, so every human
  verdict erased the score its pair was judged at. `ThresholdOptimizer` trained
  on those zeros. A correction now keeps the stored score; a pair with no
  earlier verdict is stored with `score: None`, which the optimizer skips.

### Changed

- Python 3.13 is supported and tested in CI (the full unit suite passes on
  3.13 with numpy 2.5 and pandas 3.1).
- `active_learning.low_threshold`/`high_threshold` (and the MCP
  `active_learning_*_threshold` arguments) are unset by default instead of
  0.55/0.80. The band applied is the same, but it is now reported as the
  default rather than as a choice, and `to_dict()` no longer writes it back.

- `ModelParameterEstimator.load_latest()` without a hash now loads only a model
  trained under the estimator's own configuration (`configuration_hash()`).
  Before, it returned the newest model under *any* configuration, so after a
  config change it silently handed back m/u learned for a different field set
  or different agreement thresholds. When the configuration has no model it
  returns `None` and logs which configurations do. To load another
  configuration's model, pass its hash (see `list_model_configurations()`).
  The pipeline always passed the hash and is unaffected. Closes drift alert
  REQ-MODEL-IDENTITY.

## [3.10.2] - 2026-12-01

### Changed

- **No GPL code in a default install.** This package is Apache-2.0, but two of
  its required dependencies were GPL: `fuzzywuzzy` (GPLv2), which nothing
  imported, and `python-Levenshtein` (GPL-2.0-or-later), which supplied the one
  `distance` call behind `WeightedFieldSimilarity(algorithm="levenshtein")`.
  Both are removed. The edit distance now comes from `rapidfuzz` (MIT), which
  gives identical results (checked on 20,005 string pairs, including accented
  and CJK text), so no score changes. If you imported `Levenshtein` or
  `fuzzywuzzy` yourself through this package, add them to your own requirements.
- Dependencies that were imported but never declared are now declared:
  `requests` and `urllib3` (required); `pydantic` in `[ui]`; `transformers` in
  `[onnx]`. A new `[onnx-export]` extra installs `optimum[onnxruntime]` and
  `onnx`, which `onnx_model_exporter` needs and no extra provided.
- `python-dotenv` and `rich` are no longer required: nothing imports them.

### Fixed

- `entity_resolution.__version__` and `arango-er --version` reported `3.8.0`
  in every release since 3.8.0: they read `VERSION_INFO`, a second copy of the
  version that the release checklist never moved. It is now derived from
  `__version__`, and a test checks the version the package and CLI report.

### Added

- `tests/test_dependency_licenses.py` fails if anything a user installs (the
  required dependencies, or a runtime extra, followed transitively) carries a
  GPL or AGPL licence, or if `src/` imports a third-party package that no
  dependency list declares.

## [3.10.1] - 2026-11-19

### Fixed

- `AsyncERPipeline` could not complete a run: every stage passed arguments its
  strategy or service does not accept, called a method that does not exist, or
  read a config attribute that does not exist. It now runs
  `ConfigurableERPipeline` in the executor and streams its stage events, so an
  async run returns exactly what a sync run returns. `run_blocking_concurrent()`
  runs each strategy through `ConfigurableERPipeline.run_blocking()`. Its
  results now use the sync pipeline's keys (`blocking.candidate_pairs`,
  `similarity.matches_found`, ...); the old ones were never returned by a run
  that completed.
- The README quick start read `results['blocking']['candidates_found']`, which
  `run()` never returns, so it raised `KeyError`; it now reads `candidate_pairs`.
  The README's Performance table claimed 1M records in ~3 minutes, which was never
  measured; it now quotes the four measured benchmark rows. Two architecture
  diagrams dropped a "400x faster than Levenshtein" label from the phrase-match
  defect. The PyPI project URLs now point at arango-solutions-org.
- `scripts/measure_llm_band.py` counted an LLM reply it could not parse as a
  "no_match" verdict, crediting the model with every non-matching pair it failed
  to answer. It now counts it as an abstention and reports McNemar significance.
- The LLM-judge table in `docs/BENCHMARKS.md` is re-measured with every per-pair
  verdict committed (`docs/benchmark_results_llm_band_*.json`) and is now checked
  against those files, as is the README Performance table.
- `LLMMatchVerifier` recorded $0 for a model litellm cannot price (including
  gemini-3.8-flash and claude-opus-5 through OpenRouter), so `stats()` reported
  paid calls as free and `max_cost_usd` never tripped. It now uses the charge the
  provider reports, then litellm's price map. A call neither can price is
  counted in the new `unpriced_calls` stat, and `cost_usd` becomes `None`
  (`cost_usd_known` holds what was priced).

### Changed

- A `max_cost_usd` budget now fails closed: once a call cannot be priced, the
  run's spend is unknown, so the verifier stops calling the LLM and routes the
  remaining uncertain pairs to review. Models litellm prices at $0 (local
  Ollama models) are unaffected. Without a cost budget nothing changes except
  the reported stats.
- Setting `LLMProviderConfig.fallback_provider` now raises a `UserWarning`. The
  field was always parsed and validated, but nothing reads it: a failed LLM call
  is not retried against another provider. Configs that set it still load.

## [3.10.0] - 2026-10-21

### Added

- Shared checks on `entity_resolution.canonical_hub`, for a consumer that
  guards the resolver independently instead of copying its rules:
  `check_request()`, the request-side checks as a pure function returning a
  `RequestCheck` (status, reason, stripped scope, normalised attributes);
  `ORACLE_KEYS`; and `RESOLVE_REASONS`, every reason the package emits, grouped
  by status. `resolve()` now calls `check_request()`, so there is one
  implementation. ([#4](https://github.com/arango-solutions-org/arango-entity-resolution/issues/4))
- `ResolveProfile.on_unusable_value`: `"ignore"` (the default and the
  existing behaviour) leaves out an observable field that is present but
  unusable (null, blank, non-finite, a container); `"refuse"` refuses the
  request with `non_scalar_observable_value`.

### Deprecated

- The removal of `entity_resolution.services.fabric_canonical_hub_resolver_wp13`
  and `entity_resolution.services.fabric_arango_vector_provider_wp13`, announced
  for 3.10.0, moves to **3.11.0** because a known consumer still imports them.
  They keep working in 3.10.x, and keep raising a `DeprecationWarning`. Import from
  `entity_resolution.canonical_hub`.

## [3.9.0] - 2026-10-20

### Upgrade notes

Read these before upgrading from 3.8.0. Each is a behaviour change.

- **BM25 blocking reads `blocking.fields` differently.** The second entry is no
  longer an implicit exact-equality filter. Set `blocking.blocking_field` to keep
  a filter. A computed field as the BM25 search or filter field is now an error.
  ([#3](https://github.com/arango-solutions-org/arango-entity-resolution/issues/3))
- **The `[mcp]` extra requires `mcp<2`.** mcp 2.x removed the API the MCP server
  imports, so a fresh 3.8.0 install with `[mcp]` failed on import.
- **Workbench export API.** `output_dir` is rejected (422), `filename_prefix`
  must match `^[A-Za-z0-9_-]{1,64}$`, the response returns file names rather
  than server paths, and download serves only files this app exported.
- **Workbench reviewer identity.** With `ER_UI_REVIEWERS` set, identity comes
  from the token alone and `X-Reviewer` is ignored; reviewer tokens now
  authenticate.
- **Workbench pipeline runs** are stored in `er_pipeline_runs`. The old name,
  `_er_pipeline_runs`, could never be created, so there is nothing to migrate.
- **`estimate_mu` rejects input outside its domain.** Similarity scores in place
  of 0/1/NaN indicators, or `inf`, raise `ValueError` instead of fitting a
  meaningless model.
- **Seeded Fellegi-Sunter training draws a different sample.** With
  `random_pair_seed` set, every sample is seeded, so a model differs slightly
  from one trained unseeded under 3.8.0.
- **`arango-er profile --emit-config` output changed.** It adds
  `similarity.field_algorithms` and `excluded_fields`, and phone, date, numeric
  and ID fields now get the Levenshtein comparator the profile always chose.
  ([#2](https://github.com/arango-solutions-org/arango-entity-resolution/issues/2))

### Added

- **Graph-aware resolution:** graph-context relationship features in scoring and
  `explain_match`; collective, iterative resolution; incremental cluster
  maintenance (`resolve_and_commit`), which honours human verdicts; and
  graph-embedding blocking (`blocking.strategy: graph_embedding`).
- **Multi-level Fellegi-Sunter:** categorical EM over comparison levels,
  configured, persisted and loaded end to end, with bands inferred per field
  from the score distribution, and an explicit population for `u`
  (`categorical_u_source`).
- **Fellegi-Sunter corrections:** a null comparison level (an absent field is not
  a disagreement), `u` measured on random pairs, term-frequency adjustment, and
  supervised and unsupervised threshold selection.
- **`entity_resolution.canonical_hub`:** the public, stable import path for the
  precision-first canonical-hub resolver, its contract types, its extension
  points and its ArangoDB vector provider. The package docstring and `__all__`
  define the public API. ([#1](https://github.com/arango-solutions-org/arango-entity-resolution/issues/1))
- **`similarity.field_algorithms`:** a per-field override of
  `similarity.algorithm`, e.g. `{"title": "jaccard"}`. Without the key,
  scoring is unchanged. ([#2](https://github.com/arango-solutions-org/arango-entity-resolution/issues/2))
- **LLM verification:** `active_learning.mask_fields` hashes identifier values
  before they leave the network; the structured `llm:` block (provider,
  base_url, timeout, api_key_env) and `healthcheck_on_start` now reach the
  pipeline's verifier; `max_response_tokens` (default 1024).
- **Scale:** BM25 candidate generation runs in adaptive, time-budgeted chunks,
  verified at 66,879 records, with a streaming `iter_candidates()`.
- **Evidence:** FEBRL deduplication benchmarks; published tables backed by
  committed result files and checked by tests; a free review-band oracle
  (`scripts/measure_review_band.py`) and an LLM band harness
  (`scripts/measure_llm_band.py`).
- **Workbench:** dark mode, and a Playwright smoke suite in CI.
- **CI:** a Windows CPU lane with calibrated baselines; a calibration helper for
  the runtime quality policy.

### Deprecated

- `entity_resolution.services.fabric_canonical_hub_resolver_wp13` and
  `entity_resolution.services.fabric_arango_vector_provider_wp13` are aliases of
  `entity_resolution.canonical_hub` that raise a `DeprecationWarning`. They will
  be removed in 3.10.0. ([#1](https://github.com/arango-solutions-org/arango-entity-resolution/issues/1))

### Fixed

- **Workbench:** pipeline runs failed on the first call in every database
  (reserved collection name); export download never found the exported files; a
  steward's golden-record edit landed in a second, unlinked record; a rerun now
  cleans up `resolvedTo` edges and flags superseded golden records stale; the UI
  can authenticate (it sent no token, so enabling auth made it unusable);
  unknown `/api/` paths return a JSON 404 instead of the SPA page.
- **Matching:** a missing email or phone scored as a disagreement;
  `compute_detailed` disagreed with `compute` on a failed comparison; random-pair
  `u` reached 1.0 on a near-constant field; a degenerate binary EM fit is now
  flagged, as the categorical one was; seeded training is reproducible to the
  digit; the field profiler typed embeddings as addresses and phrases as short
  strings. ([#2](https://github.com/arango-solutions-org/arango-entity-resolution/issues/2))
- **Blocking:** BM25 used near-exact phrase matching and a recall-losing key
  filter, and hybrid blocking still did both; BM25 turned `fields[1]` into a
  hidden filter. ([#3](https://github.com/arango-solutions-org/arango-entity-resolution/issues/3))
- **Clustering:** GAE clustering re-merged clusters an analyst had split;
  runaway transitive closure is flagged in validation.
- **MCP:** the cascade treated a steward-suppressed edge as a link, so the
  record was never revisited.
- **Statistics:** pipeline statistics reported 0 clustered entities.
- **Curation:** the audit log is indexed, and an audit write that fails is logged
  instead of silently swallowed.
- **CI:** the Python workflow had failed at test collection since 2026-08-07, and
  the UI contract check could not pass; both are green.

### Security

- Workbench exports could be written anywhere the server could write
  (`output_dir`, and `../` in the prefix), and download served any file in the
  system temp directory. Both are confined to a server-owned directory.
- With a reviewer map configured, any shared-token holder could record actions
  as another reviewer.
- Provider error text is scrubbed of the API key before it is logged or returned.
- The secret scanner skipped `docs/`, `tests/` and `examples/`, all of which ship,
  and a trailing comment could hide a key; the sdist shipped every untracked file
  in the build tree. The sdist is now an explicit allowlist, and the publish
  workflow scans before it builds.

## [3.8.0] - 2026-07-04

The **Steward Workbench** release: a human-in-the-loop curation UI on top of the
resolution engine, native ArangoDB 3.12+ vector search, and API hardening.

### Added
- **Web UI** (`[ui]` optional extra) — browser-based interface launched with
  `arango-er ui` (FastAPI wrapping existing services; no new resolution logic).
  Install with `pip install "arango-entity-resolution[ui]"`.
- **Threshold Tuner** (2.1) — `GET /api/metrics/{c}/score-distribution`,
  `/boundary-pairs`, and `POST /apply-threshold`; a live histogram with dual
  low/high bands, client-side delta counts, boundary-pair inspection, and
  audited apply.
- **Cluster editing with audit trail** (2.2) — `POST /api/curation/{c}/cluster/{key}/remove-member`,
  `/merge`, `/cluster/{key}/split`, and `GET /suspect-clusters`. All route
  through `FeedbackApplicationService` (suppress/confirm edges + scoped
  re-cluster under a lock) and write to `er_audit_log`.
- **Review workflow depth** (2.3) — `POST /api/review/{c}/batch-verdict`
  (bulk verdicts) and `GET /export.csv`; confidence capture, bulk selection,
  keyboard-shortcuts modal, reviewer/timestamp attribution.
- **Editable golden records** (2.3) — `POST /api/golden/{c}/survivorship-preview`
  and `/apply` using the `GoldenRecordPersistenceService` survivorship engine
  (`field_voting`/`most_complete`/`most_recent`/`source_priority`) with
  field-level provenance, conflict overrides, and audited persistence.
- **Data profiling screen** (2.4) — `GET /api/profile/{c}?emit_config=` over
  `FieldProfiler` (semantic types, completeness, cardinality, sample values);
  "Generate config" pre-fills the Config Builder. New MCP tool `profile_fields`.
- **Curation audit + reviewer attribution** (2.0) — `er_audit_log`,
  `CurationService`, and `X-Reviewer` attribution across verdicts and edits.
- **Native vector search** — `APPROX_NEAR_COSINE` over ArangoDB 3.12+ native
  vector indexes (hard-gated; no brute-force fallback in the public API).
- **UI/MCP token authentication** — optional `ER_UI_AUTH_TOKEN` / MCP SSE bearer
  auth, plus API rate limiting (`create_app(rate_limit=N)` / `arango-er ui --rate-limit`).
- **`FeedbackStore.query_verdicts()` / `count_by_status()` / `pending_review_count()`**.
- **`ConfigurableERPipeline.run(on_progress=...)`** — stage-by-stage progress callback.

### Changed
- OpenAPI-generated TypeScript client with a CI contract-drift gate; Vitest +
  Testing Library frontend test stack.
- De-duplicated blocking-strategy filter builders; removed dead
  `WCCClusteringService` AQL paths.

### Security
- Additional AQL bind-variable hardening (computed fields, edge-clear paths,
  data sampling) and credential-hygiene fixes (no default passwords in
  `docker-compose.yml` / `env.example`).

## [3.5.1] - 2026-03-30

### Security
- **AQL injection hardening** — converted ~30 f-string collection name interpolations
  across 13 service files to `@@collection` AQL bind variables. Collection names are now
  never placed directly into query strings.
- **MCP SSE default bind** changed from `0.0.0.0` to `127.0.0.1` — prevents unintentional
  network exposure when running the MCP server without explicit `--host`.
- **Silent exception logging** — 12 `except Exception: pass` blocks across services, MCP,
  ETL, and utils now log with `logger.debug` (or `logger.warning` for data-loss-risk paths
  like `batch_similarity_service` document fetches).

### Added
- **`MultiStrategyOrchestrator`** — run multiple blocking strategies with union/intersection
  modes and configurable field weights.
- **`AddressERPipeline`** — first-class pipeline for address entity resolution with
  built-in normalization and geocoding support.
- **`GraphRAGLinker` / `DocumentEntityExtractor`** — LLM-powered document entity extraction
  and graph-based record linking via litellm.
- **`GeospatialValidator` / `TemporalValidator`** — coordinate distance and date-range
  validation for candidate pairs.
- **`ShardParallelBlockingStrategy`** — blocking strategy optimised for sharded ArangoDB
  clusters with parallel shard queries.
- **`OnnxModelExporter`** — export sentence-transformers models to ONNX format with
  validation and metadata.
- **ONNX Runtime embedding backend** — `OnnxRuntimeEmbeddingBackend` for faster CPU
  inference via onnxruntime; includes encode, normalize, and batch support.
- **New CLI commands** — additional pipeline and export commands in `arango-er`.
- **`Makefile`** with 14 standard development targets (install, test, lint, format,
  typecheck, build, clean, docker-up/down/test).
- **`docs/guides/ADVANCED_MODULES_GUIDE.md`** — comprehensive documentation for 12
  previously undocumented modules (orchestrator, address pipeline, GraphRAG, geospatial,
  shard-parallel, incremental resolver, feedback, ETL normalizers).
- 3 new guides: `PERFORMANCE_GUIDE.md`, `PLATFORM_SETUP.md`, `PROVIDER_MATRIX.md`.
- **`PROVIDER_COMPATIBILITY_MATRIX.md`** — detailed ONNX Runtime provider compatibility
  matrix covering CPU, CoreML, CUDA, and TensorRT with fallback chains, model compatibility,
  and quick-reference tables.
- **`PROVIDER_ROLLOUT_RUNBOOK.md`** — operational runbook for rolling out, monitoring,
  and rolling back ONNX Runtime provider changes with pre-rollout checklists, CI gate
  commands, alert conditions, and incident response procedures.
- **Address pipeline shard-parallel blocking** — `blocking_mode='shard_parallel'` enumerates
  distinct shard-key prefix values and runs one blocking query per prefix for single-shard
  query routing on sharded ArangoDB clusters.
- **Address pipeline `edge_loading_method='auto'`** — automatically selects CSV/arangoimport
  for large edge sets (>100K) when `arangoimport` is on PATH, with fallback to API batching.
  Warns when explicit `api` mode is used with large datasets.
- **Block skip tracking** — `blocks_skipped_max_size`, `largest_skipped_block_size`, and
  `skipped_block_samples` now appear in address pipeline results for registered-agent auditing.
- **`arangoimport` availability check** at `AddressERService` init via `shutil.which`.
- 3 new examples: `onnx_runtime_embedding.py`, `yaml_config_pipeline.py`,
  `incremental_resolution.py`.

### Changed
- **`__init__.py` lazy loading** refactored from a 150-line `if/elif` `__getattr__` chain
  to a compact `_LAZY_IMPORTS` registry dict with `importlib`-based resolution and
  `globals()` caching.
- **Pipeline methods promoted to public API** — `run_blocking()`, `run_similarity()`,
  `run_clustering()`, `run_edge_creation()`, `batch_fetch_documents()`,
  `check_embeddings_exist()` are now public on their respective classes. All `# noqa: SLF001`
  suppressions eliminated.
- **`AdaptiveLLMVerifier.verifier`** attribute is now public (was `_verifier`).
- **`DatabaseManager`** singleton is now thread-safe via `threading.Lock` with
  double-checked locking on instance creation, client init, database cache, and cleanup.
- **Hardcoded defaults consolidated** — `localhost`, `8529`, `root`, `_system` are now
  defined once in `utils/constants.py` (`DEFAULT_HOST`, `DEFAULT_PORT`, `DEFAULT_USERNAME`,
  `DEFAULT_DATABASE`) and imported everywhere.

### Removed
- **`utils/archive_unused/`** directory deleted (322 lines) — contained `enhanced_config.py`
  (which wrote plaintext passwords to disk) and `enhanced_logging.py`.
- **Deprecated `ArangoBaseConnection`** class and **`get_default_connection_args()`** function
  removed from `utils/database.py`.
- Commented-out `_default_logger` singleton code removed from `utils/logging.py`.
- Dead `if name == '_system': pass` branch removed from `utils/validation.py`.

### Fixed
- **Always-passing test assertion** in `test_onnx_encode_and_export.py` — removed `or True`
  that made the norm check meaningless; tightened empty-array assertion.
- **6 broken links** in `README.md` corrected to actual file paths; empty stub section removed.
- Misplaced test files moved from `examples/` to `tests/` (4 files).
- `enhanced_er_examples.py` updated from stale "v2.0" branding; `main()` now runs at least
  one example.
- `complete_entity_resolution_demo.py` given deprecation header for its pre-v3.0 API usage;
  `sys.path.insert` hack removed.

### Testing
- **117 new unit tests** across 4 new test files:
  - `test_validation.py` (52 tests) — all public validation functions
  - `test_feedback.py` (17 tests) — FeedbackStore and ThresholdOptimizer
  - `test_geographic_blocking.py` (20 tests) — GeographicBlockingStrategy
  - `test_hybrid_blocking.py` (28 tests) — HybridBlockingStrategy
- 6 new test files for new modules: `test_address_pipeline.py`, `test_graph_rag.py`,
  `test_geospatial_validator.py`, `test_orchestrator.py`, `test_shard_parallel_blocking.py`,
  `test_onnx_encode_and_export.py`.
- All existing tests updated for method renames and AQL bind variable changes.
- **1,184 tests passing**, 7 skipped (3 GAE enterprise, 4 legacy scripts).

## [3.5.0] - 2026-03-16

### Added — GAE Clustering Backend
- **`GAEWCCBackend`** — WCC clustering via ArangoDB Graph Analytics Engine (enterprise).
  Manages the full engine lifecycle: deployment, graph loading, WCC execution,
  result storage to vertex documents, and optional cleanup.
- **`gae_connection.py`** — Dual-mode connection layer supporting both self-managed
  (JWT auth via `/_open/auth`) and ArangoGraph Managed Platform (oasisctl bearer token)
  deployments. Factory function `get_gae_connection()` routes by `TEST_DEPLOYMENT_MODE`.
- **`GAEClusteringConfig`** — Configuration class for GAE-specific settings:
  `enabled`, `deployment_mode`, `graph_name`, `engine_size`, `auto_cleanup`, `timeout_seconds`.
- Engine readiness polling with consecutive-OK probes for Kubernetes pod spin-up.
- GAE job polling (`loaddata`, `wcc`, `storeresults`) with configurable timeouts.
- Result reading from vertex document attributes with key mapping via AQL.

### Changed
- `ClusteringConfig.backend` default changed from `'python_union_find'` to `'auto'`.
- `ClusteringConfig.VALID_BACKENDS` now includes `'gae_wcc'`.
- `WCCClusteringService._auto_select_backend()` prioritizes GAE when `gae_config.enabled=True`,
  GAE is available, and edge count exceeds threshold.
- `WCCClusteringService.get_statistics()` includes `gae_job_id` and `gae_runtime_seconds`
  when GAE backend is used.
- `configurable_pipeline.py` and `async_pipeline.py` now pass GAE configuration to
  `WCCClusteringService`.
- Deprecation warning for `wcc_algorithm` updated to "future release" timeline.

### Testing
- New unit tests (`test_gae_clustering.py`): 29 tests covering GAE config, backend,
  and auto-selection with GAE priority.
- New integration test skeleton (`test_gae_integration.py`) with `@requires_gae` skip
  marker for environments with GAE access.
- Live integration validated against a self-managed GAE deployment.

## [3.4.0] - 2026-03-15

### Changed — Promoted Defaults
- `EmbeddingConfig.device` default changed from `'cpu'` to `'auto'` — automatically
  selects CUDA, MPS (Apple Silicon), or CPU at runtime. MPS/CUDA parity confirmed in 3.3.0.
- `ClusteringConfig.backend` default changed from `'python_dfs'` to `'python_union_find'`.
  Parity with `python_dfs` output confirmed in 3.3.0.

### Added
- **`PythonSparseBackend`** — WCC via `scipy.sparse.csgraph.connected_components()`.
  Faster than Union-Find for very dense large graphs. Optional dependency (scipy).
- **`backend='auto'`** selection logic in `WCCClusteringService` — selects `python_sparse`
  above `auto_select_threshold_edges` (default 2M) when scipy is available, otherwise
  `python_union_find`.
- `ClusteringConfig` gains `auto_select_threshold_edges` and `sparse_backend_enabled` fields.
- `EmbeddingConfig.max_batch_size` cap for OOM safety on GPU workloads.
- `LLMMatchVerifier.healthcheck()` — validates provider reachability before pipeline runs.
- `LLMProviderConfig` gains `healthcheck_on_start` and `fallback_provider` fields.

### Testing
- New `test_auto_backend_selection.py` covering auto selection, sparse parity, and
  scipy-unavailable fallback.
- Updated existing tests for new `'auto'` device and `'python_union_find'` backend defaults.

## [3.3.0] - 2026-03-14

### Added — Clustering Backend Abstraction
- **`clustering_backends/`** package with pluggable WCC backend architecture:
  - `ClusteringBackend` protocol (`base.py`)
  - `PythonDFSBackend` — extracted from existing bulk-fetch DFS logic
  - `PythonUnionFindBackend` — near-linear Union-Find with path compression and union by rank
  - `AQLGraphBackend` — extracted from existing AQL traversal logic
- `WCCClusteringService` refactored to dispatch to named backends via `backend=` parameter.
- `get_statistics()` now includes `backend_used` key.

### Added — Embedding Runtime Expansion
- `EmbeddingConfig` gains `runtime` field (`'pytorch'` in 3.3.0) and accepts
  `'mps'` and `'auto'` as valid `device` values.
- `EmbeddingService.resolve_device()` detects CUDA or MPS availability at runtime.
- `requested_device` and `resolved_device` added to embedding metadata.
- `batch_size` now explicitly configurable on `EmbeddingService`.

### Added — LLM Provider Configuration
- **`LLMProviderConfig`** — structured provider settings for Ollama, OpenRouter, OpenAI,
  and Anthropic. Translates to litellm model strings automatically.
- `ActiveLearningConfig` gains `llm: LLMProviderConfig` field;
  `effective_model_string()` prefers `llm` over bare `model` string.
- `LLMMatchVerifier` gains `base_url` and `timeout_seconds` for Ollama support.
- `LLMMatchVerifier.from_provider_config()` class method for structured construction.

### Added — Runtime Health Infrastructure
- ONNX Runtime backend scaffold with provider resolution and CPU fallback.
- Runtime telemetry, baseline registry, compare workflows, and CI gate commands:
  `arango-er runtime-health`, `runtime-health-export`, `runtime-health-baseline`,
  `runtime-health-compare`, `runtime-health-gate`.
- Startup policy controls (`permissive` / `strict`).

### Changed
- `ClusteringConfig` gains `backend` field; `wcc_algorithm` deprecated with warning.
- `WCCClusteringService(use_bulk_fetch=...)` deprecated with warning; maps to `backend=`.

### Testing
- New `test_clustering_backends.py` covering Union-Find, DFS parity, backend dispatch,
  deprecation warnings, and statistics.
- New `test_llm_provider_config.py` and embedding device resolution tests.

## [3.2.3] - 2026-03-08

### Fixed
- `SimilarityEdgeService` now supports SmartGraph-compliant deterministic edge keys via
  `deterministic_key_mode="smartgraph"` or `deterministic_key_mode="auto"` when the edge
  collection can be identified from graph metadata. Standard collections keep the legacy
  MD5-based deterministic key format.
- Added coverage for real SmartGraph metadata shapes returned by `python-arango` and
  validated the fix against a local Docker-based Enterprise ArangoDB SmartGraph,
  reproducing and then clearing `ERR 1466`.

## [3.2.2] - 2026-03-08

### Fixed
- `merge_entities` now produces a deterministic golden-record preview directly from the MCP path
  instead of calling an incompatible service constructor.
- Demo SSE startup now uses the supported FastMCP SSE transport path instead of constructing a
  separate `sse_app()` server manually.

### Documentation
- Added a release checklist for `3.2.2` that explicitly documents GitHub Release -> PyPI publish.
- Clarified SSE usage guidance: prefer `stdio` for Claude Desktop/local IDE integrations and use SSE
  for remote HTTP MCP-capable clients.

### Added
- Opt-in active learning configuration for `ERPipelineConfig`, including feedback storage,
  adaptive threshold refresh, and MCP `find_duplicates` parameters for uncertain-pair review.
- Cluster quality metadata for stored WCC clusters and MCP `get_clusters`, including edge count,
  similarity summaries, density, and a composite `quality_score`.
- Config-driven similarity field transformers for normalization-heavy fields such as phones,
  state names, street suffixes, and company suffixes in the configurable pipeline.
- New `arango-er` commands for `status`, `clusters`, `export`, and `benchmark`.
- JSON/CSV cluster export artifacts built from stored cluster docs and pipeline statistics.
- A supported exact-vs-BM25 blocking benchmark workflow built on `ABEvaluationHarness`.

## [3.2.0] - 2026-03-05

### Security
- **AQL injection prevention** across all blocking strategy filter conditions (`base_strategy.py`,
  `collect_blocking.py`, `graph_traversal_blocking.py`, `geographic_blocking.py`,
  `pipeline_utils.py`). Dynamic string values are now placed in AQL bind variables,
  never interpolated inline (C1 \u2014 pipeline_utils, C2 \u2014 strategies).

### Added \u2014 MCP Server
- New `entity_resolution.mcp` package exposing entity resolution as MCP tools and resources.
- **Entry point**: `arango-er-mcp` (stdio for Claude Desktop / Cursor; `--transport sse` for HTTP).
- **7 tools**: `list_collections`, `find_duplicates`, `pipeline_status`, `resolve_entity`,
  `explain_match`, `get_clusters`, `merge_entities`.
- **2 resources**: `arango://collections/{name}/summary`, `arango://clusters/{collection}/{key}`.
- New optional dependency group: `mcp = ["mcp>=1.0.0"]`.

### Added \u2014 Incremental Resolver
- `IncrementalResolver` (`src/entity_resolution/core/incremental_resolver.py`):
  find matches for a single new record without re-running the full batch pipeline.
  Uses prefix-based blocking to avoid full collection scans.

### Added \u2014 LLM Match Verification
- `LLMMatchVerifier` (`src/entity_resolution/reasoning/llm_verifier.py`):
  calls an LLM only for pairs in the uncertain score range (default 0.55\u20130.80).
  High/low-confidence pairs are fast-path (no LLM call).
  Supports OpenRouter, OpenAI, Anthropic, and local Ollama via `litellm`.
- New optional dependency group: `llm = ["litellm>=1.0.0"]`.

### Changed
- `BlockingConfig.parse_fields()` \u2014 single canonical field-parsing method replaces duplicated
  logic in `ERPipelineConfig` and `ConfigurableERPipeline` (H3).
- `arangosearch` blocking strategy now aliases `bm25` instead of silently returning empty
  results (H1).
- Configurable `DEFAULT_BLOCKING_RECORD_LIMIT` replaces hardcoded `limit=10000`; a
  `UserWarning` is now emitted when the limit is reached (H2).
- `count_inferred_edges` reduced from 3 to 2 AQL round-trips by combining count + average
  into a single `COLLECT AGGREGATE` query (M6).
- Python version requirement bumped from 3.8+ to 3.10+ (to match actual code usage).
- `__version__` restored to a static string in `constants.py` so hatchling's regex-based
  version scraping continues to work during builds.

### Fixed
- `validate_edge_quality` now counts distinct defective edges via a single OR-condition AQL
  query instead of double-counting (L1).
- Dead private methods `_simple_blocking_check` and `_simple_ngram_similarity` removed from
  `EntityResolutionPipeline` (H4).
- Unused `import requests` removed from `base_service.py` (M2).
- Duplicate flat DB connection constants removed from `constants.py` (M4).
- `self.logger` removed from `ERPipelineConfig` \u2014 config objects are plain data containers (M5).

### Testing
- `db_connection` fixture in `conftest.py` rewritten with 3-tier resolution:
  env vars \u2192 labelled container \u2192 auto-spin `arangodb:3.12`. Previously 17 integration
  tests were always skipped due to hardcoded credentials.
- **567 tests pass, 0 skipped** (was 549 passing, 17 skipped in 3.1.x).
- New test files: `test_mcp_tools.py` (8 tests), `test_llm_verifier.py` (10 tests).


### Security

- Harden AQL identifier validation across services/strategies to reduce injection risk.
- Redact `arangoimport` failure logging to avoid credential leakage.

### Testing

- Add Docker-backed integration tests for Node2Vec and expand unit test coverage across core modules.

## [3.1.1] - 2026-02-01

### Added - GoldenRecord persistence + resolvedTo edges

**Feature**: Persist golden records and source-to-golden relationships from clustering output.

**Component**: `GoldenRecordPersistenceService`

- Creates/updates GoldenRecord documents from cluster memberships
- Creates resolvedTo edges from source entities to GoldenRecord
- Deterministic/idempotent reruns via deterministic keys + overwrite modes

### Added - Deterministic Edge Keys

**Feature**: Idempotent edge creation across all deployment types

**Component**: `SimilarityEdgeService`

- Added `use_deterministic_keys` parameter (default: `True`)
- Generates MD5 hash of `_from + _to` as edge `_key`
- Order-independent: `(A, B)` and `(B, A)` generate same key
- Uses `overwriteMode='ignore'` to prevent duplicates
- Initial release note incorrectly claimed the same MD5-only key format worked for SmartGraph
  edge collections. That claim was corrected in a later release with SmartGraph-aware keys.

**Benefits**:
- Idempotent pipelines - safe to run multiple times
- No duplicate edges
- Backward compatible - can disable with `use_deterministic_keys=False`
- Verified against production code (customer_er project pattern)

**Usage**:
```python
service = SimilarityEdgeService(
db=db,
edge_collection='similarTo',
use_deterministic_keys=True # Default
)

# Run multiple times - no duplicates created
service.create_edges(matches)
service.create_edges(matches) # Safe - same edges won't duplicate
```

**SmartGraph Support**:
- The original `3.1.1` implementation did not generate SmartGraph-compliant edge keys.
- SmartGraph-aware deterministic keys were added in a later release.

## [3.1.0] - 2026-01-08

**Version Identifier**: 3.1.0-stable

### Added - Entity Resolution Enrichments

**New Feature**: Specialized components for technical, hierarchical, and domain-specific entity resolution.

**New Components**:

1. **TypeCompatibilityFilter** (`src/entity_resolution/enrichments/type_constraints.py`)
- Pre-filters candidates using a compatibility matrix before similarity scoring.
- Prevents nonsensical matches between incompatible types.
- Supports strict and loose matching modes.

2. **HierarchicalContextResolver** (`src/entity_resolution/enrichments/context_resolver.py`)
- Blends base similarity with token overlap between parent context and candidate description.
- Resolves ambiguities in hierarchical data where parent context provides critical disambiguation.
- Configurable weight for context influence.

3. **AcronymExpansionHandler** (`src/entity_resolution/enrichments/acronym_handler.py`)
- Expands search terms using domain-specific abbreviation dictionaries.
- Critical for technical and medical domains with heavy abbreviation use.
- Supports case-sensitive and case-insensitive matching.

4. **RelationshipProvenanceSweeper** (`src/entity_resolution/enrichments/relationship_sweeper.py`)
- Remaps relationships after deduplication to canonical golden entities.
- Maintains full audit trail and provenance of original source relationships.
- Optional relationship deduplication during remapping.

### Improved - Library Infrastructure

- **Lazy Configuration Loading**: Modified logging utilities to support standalone module imports without requiring database credentials.
- **Anonymized Documentation**: Removed specific customer references and anonymized examples for public distribution.
- **Emoji Removal**: Standardized all documentation to plain text for professional distribution.

### Fixed

- **Logging**: Fixed segfaults and import-time dependencies in `entity_resolution.utils.logging`.
- **Pre-commit Hooks**: Updated to correctly handle `PYTHONPATH` during import verification.

---

## [3.0.0] - 2025-12-09

**Version Identifier**: 3.0.0-stable

This is the current production release including all major ER services extracted from customer projects.

### Added - Vector Search-Based Entity Resolution (Phase 2)

**New Feature:** Tier 3 (Vector Blocking) with Semantic Embeddings

Implements Phase 2 Tier 3 (vector blocking) using pre-trained sentence-transformers models
and vector similarity search. Enables semantic matching that goes beyond exact text
or fuzzy string matching.

**New Components:**

1. **EmbeddingService** (`src/entity_resolution/services/embedding_service.py`)
- Generate vector embeddings for database records
- Uses sentence-transformers with pre-trained models (see config/vector_search_setup.md for model comparison)
- Batch processing for efficiency (1000+ records/batch)
- Automatic embedding storage in ArangoDB documents
- Coverage tracking and statistics

2. **VectorBlockingStrategy** (`src/entity_resolution/strategies/vector_blocking.py`)
- Tier 3 (vector blocking) for semantic similarity-based candidate generation
- Cosine similarity with configurable threshold
- Optional geographic/categorical blocking constraints
- Similarity distribution analysis for threshold tuning
- Compatible with existing blocking strategies

**Key Features:**
- Finds fuzzy matches that exact and text-based blocking miss
- Handles typos, abbreviations, and semantic variations
- Configurable similarity threshold (default: see DEFAULT_SIMILARITY_THRESHOLD in source)
- Limit candidates per entity to prevent explosion
- Combines with Tier 1 (exact) and Tier 2 (fuzzy text) blocking
- Performance: ~100-500 docs/second embedding generation (CPU)

**Configuration:**
```yaml
blocking:
strategy: "vector"
vector:
embedding_model: "all-MiniLM-L6-v2"
similarity_threshold: 0.7
limit_per_entity: 20
text_fields: ["name", "company", "address"]
```

**Usage Example:**
```python
from entity_resolution.services import EmbeddingService
from entity_resolution.strategies import VectorBlockingStrategy

# Step 1: Generate embeddings
embedding_service = EmbeddingService()
embedding_service.ensure_embeddings_exist(
'customers', 
text_fields=['name', 'company', 'address']
)

# Step 2: Find similar pairs
strategy = VectorBlockingStrategy(
db=db,
collection='customers',
similarity_threshold=0.7
)
pairs = strategy.generate_candidates()
```

**Testing:**
- 300+ unit tests for EmbeddingService
- 400+ integration tests for VectorBlockingStrategy
- End-to-end example with sample data
- Performance baselines established

**Documentation:**
- Configuration guide: `config/vector_search_setup.md`
- API reference updated
- Complete example: `examples/vector_blocking_example.py`
- Research notes: `research/papers/embeddings/`

**Dependencies:**
- Added `sentence-transformers>=2.2.0`
- Added `torch>=2.0.0`

**Based on Research:**
- Ebraheem et al. (2018): "Distributed Representations of Tuples for Entity Resolution"
- See: `research/papers/embeddings/2018_Ebraheem_DistributedEntityMatching_notes.md`

**Documentation:**
- API Reference: `docs/api/API_REFERENCE.md#embedding-service`
- Configuration Guide: `config/vector_search_setup.md`
- Working Example: `examples/vector_blocking_example.py`
- Code Quality Review: `docs/development/vector-search-code-quality-review.md`

### Fixed - CRITICAL: WCC Performance Issue (100x Speedup)

**Issue:** N+1 Query Anti-Pattern 
**Impact:** 100x performance degradation on production datasets 
**Severity:** HIGH - Made WCC unusable on real data

**Problem:**
- Old implementation: 24,256 separate queries for a 24K vertex graph
- Time: 300+ seconds (5+ minutes), often timeout
- Root cause: Per-vertex AQL traversal in a loop

**Solution:**
- New implementation: 1 bulk query + Python DFS
- Time: 3-8 seconds for same graph
- **Improvement: 40-100x faster** 

**Changes:**
- Added `_find_connected_components_bulk()` method
- Fetches ALL edges in ONE query
- Builds graph in Python memory (fast, no network calls)
- Runs DFS in Python (no database round-trips)

- Added `use_bulk_fetch` parameter (default: `True`)
- `True`: Use bulk fetch + Python DFS (FAST, recommended)
- `False`: Use per-vertex AQL traversal (SLOW, only for >10M edges)

- Backward compatible
- Existing code works without changes
- Default behavior is now 40-100x faster
- Old AQL approach still available if needed

**Performance:**
- Small graphs (100 edges): 4-5x faster
- Medium graphs (16K edges): 30-40x faster
- Large graphs (1M edges): 50-100x faster
- Memory: ~3-5 MB per 16K edges (negligible for ER use cases)

**Testing:**
- 5/5 performance tests passing
- Small, medium, large graphs tested
- Both approaches produce identical results
- Default behavior verified
- Empty graph edge case handled

**Migration:**
```python
# Before (implicit, slow):
service = WCCClusteringService(db, edge_collection='similarTo')

# After (explicit, fast - but default anyway):
service = WCCClusteringService(db, edge_collection='similarTo', use_bulk_fetch=True)

# Or keep slow approach for huge graphs:
service = WCCClusteringService(db, edge_collection='similarTo', use_bulk_fetch=False)
```

**Identified by:** customer_er customer project 
**Test coverage:** `test_wcc_performance.py` (5/5 passing)

### Added
- **New Utility Modules** - Generic ER utilities ported from production implementations
- **`view_utils`**: ArangoSearch view analyzer verification and self-healing
- `resolve_analyzer_name()`: Automatically detects database-prefixed analyzer names
- `verify_view_analyzers()`: Tests view accessibility and detects analyzer issues
- `fix_view_analyzer_names()`: Recreates views with correct analyzer names
- `verify_and_fix_view_analyzers()`: Combined verification and auto-fix
- Prevents common deployment failures from analyzer name mismatches
- **`pipeline_utils`**: ER pipeline state management
- `clean_er_results()`: Removes previous ER results from collections
- Gracefully handles missing collections and errors
- Configurable collection list with sensible defaults
- **`config_utils`**: Configuration and environment utilities
- `verify_arango_environment()`: Validates required ArangoDB environment variables
- `get_arango_config_from_env()`: Loads ArangoDB config from environment
- Provides user-friendly error messages for missing configuration
- **`validation_utils`**: ER result validation
- `validate_er_results()`: Compares expected vs actual document counts
- Detects data consistency issues early
- Configurable validation rules with sensible defaults
- All utilities are exported from `entity_resolution.utils` for easy access
- Comprehensive test coverage (38 new test cases)
- See `docs/development/LIBRARY_PORT_ANALYSIS.md` for details

- **AddressERService** - Dual edge loading methods for optimal performance
- **Optimized API method**: Cross-block batching reduces API calls by 100x (285K -> ~400 calls)
- 3-4x faster than original per-block approach
- Configurable batch size via `edge_batch_size` (default: 1000)
- Good for datasets with <100K edges
- **CSV + arangoimport method**: 10-20x faster for large datasets (>100K edges)
- Exports edges to CSV and uses ArangoDB's native bulk import tool
- Single import operation vs thousands of API calls
- Automatic fallback to API method if arangoimport unavailable
- Configurable via `edge_loading_method='csv'` in config
- **Method selection**: Choose 'api' (default) or 'csv' via configuration
- **Progress logging**: Both methods log progress every 100K edges
- See `docs/development/EDGE_BULK_LOADING_ANALYSIS.md` for details

### Fixed
- **AddressERService** - Fixed analyzer name resolution for database-prefixed analyzers
- Added `_resolve_analyzer_name()` method to detect and use database-prefixed analyzer names (e.g., `database_name::analyzer_name`)
- `_setup_search_view()` now automatically detects and uses the correct analyzer names whether they're prefixed or not
- Fixes address matching issues when analyzers are stored with database prefixes in ArangoDB
- Backward compatible: works with both prefixed and non-prefixed analyzer names
- Includes fallback logic for built-in analyzers like `text_en` and `identity`

## [3.0.0] - 2025-11-17

### Added - General-Purpose ER Components

#### Core Similarity Component
- **`WeightedFieldSimilarity`** - Standalone reusable similarity computation
- Multiple algorithms (Jaro-Winkler, Levenshtein, Jaccard)
- Configurable field weights and null handling
- String normalization options
- Can be used independently or with batch services

#### Enhanced Clustering
- **`WCCClusteringService`** - Now supports multiple algorithms:
- **Python DFS** - Reliable across all ArangoDB versions, uses bulk edge fetching
- **AQL Graph** (default) - Server-side processing for large graphs
- Eliminates N+1 query problems with single bulk edge fetch

#### Address Entity Resolution
- **`AddressERService`** - Complete address deduplication pipeline
- Custom analyzer setup for address normalization
- ArangoSearch view configuration
- Blocking with registered agent handling
- Edge creation and optional clustering
- Configurable field mapping (works with any address schema)

#### Configuration-Driven ER
- **`ERPipelineConfig`** - YAML/JSON-based ER pipeline configuration
- **`ConfigurableERPipeline`** - Run complete ER pipelines from configuration files
- Automatic service instantiation
- Validation and error handling
- Standardized ER patterns

### Fixed
- **WCC Clustering Service** - Added missing `WITH` clause in AQL graph traversal queries
- Fixes "collection not known to traversal" error (ArangoDB Error 1521)
- Auto-detects vertex collections from edge `_from` and `_to` fields
- Supports both explicit and auto-detected vertex collections
- Handles multi-collection graphs correctly
- **AddressERService** - Fixed logger.success() calls (replaced with logger.info())
- **Security** - Added field name validation to prevent AQL injection
- **Test Coverage** - Added comprehensive tests for ConfigurableERPipeline, graph_utils, config, and database modules

### Changed
- **BatchSimilarityService** - Now uses WeightedFieldSimilarity internally for consistency
- **Default Constants** - Centralized in constants.py for consistency

## [2.0.0] - 2025-11-12

### Added - Enhanced Entity Resolution Components

#### New Blocking Strategies
- **`CollectBlockingStrategy`** - COLLECT-based composite key blocking
- Efficient O(n) complexity without cartesian products
- Supports multi-field blocking (phone+state, address+zip, etc.)
- Configurable filters per field
- Block size limits to prevent explosion
- **Computed fields support** - Derive blocking keys from existing fields using AQL expressions
- Extract ZIP5 from POSTAL_CODE: `LEFT(d.postal_code, 5)`
- Normalize phone numbers: `REGEX_REPLACE(d.phone, '[^0-9]', '')`
- Combine fields: `CONCAT(d.field1, '_', d.field2)`
- Filter on computed fields
- No validation conflicts with non-standard field names

- **`BM25BlockingStrategy`** - Fast fuzzy text matching
- Uses ArangoSearch BM25 scoring
- 400x faster than Levenshtein for initial filtering
- Configurable BM25 thresholds
- Limit results per entity
- Optional blocking field constraints

#### New Similarity Service
- **`BatchSimilarityService`** - Optimized similarity computation
- Batch document fetching (reduces queries from 100K+ to ~10-15)
- Multiple algorithms: Jaro-Winkler, Levenshtein, Jaccard, custom
- Configurable field weights
- Field normalization options (case, whitespace, etc.)
- Progress callbacks for long operations
- Performance: ~100K+ pairs/second for Jaro-Winkler
- Detailed per-field similarity scores available

#### New Edge Service
- **`SimilarityEdgeService`** - Bulk edge creation
- Batch insertion with configurable batch sizes
- Automatic _from/_to formatting
- Comprehensive metadata tracking
- Bidirectional edge support
- Cleanup operations for iterative workflows
- Performance: ~10K+ edges/second

#### New Clustering Service
- **`WCCClusteringService`** - Weakly Connected Components clustering
- Server-side AQL graph traversal (efficient, works on all ArangoDB 3.11+)
- Handles graphs with millions of edges
- Cluster validation methods
- Comprehensive statistics tracking
- Configurable minimum cluster size
- Automatic cluster storage
- Future: GAE enhancement path documented

### Enhanced

#### Base Classes
- **`BlockingStrategy`** - Abstract base class for all blocking strategies
- Consistent API across all blocking methods
- Built-in filter condition builders
- Pair normalization and deduplication
- Statistics tracking
- Progress reporting

#### Library Exports
- All new classes properly exported from `entity_resolution` module
- Organized imports by category (strategies, services)
- Backward compatible with existing imports

### Documentation

#### New Documentation
- **Migration Guide** (`docs/MIGRATION_GUIDE_V2.md`) - Step-by-step guide to refactor from direct implementations
- **Usage Examples** (`examples/enhanced_er_examples.py`) - 8 complete examples demonstrating all new features
- **GAE Enhancement Path** (`docs/GAE_ENHANCEMENT_PATH.md`) - Future enhancement documentation for very large graphs
- **Enhancement Plan** (`docs/LIBRARY_ENHANCEMENT_PLAN.md`) - Detailed technical specifications
- **Design Rationale** (`DESIGN_SIMPLIFICATION.md`) - Explains design decisions (AQL vs Python DFS)

#### Updated Documentation
- **README** - Added v2.0 features section at the top
- **Examples** - Comprehensive examples showing generic patterns

### Testing

#### Unit Tests
- `test_blocking_strategies.py` - Complete unit tests for blocking strategies
- `test_similarity_and_edge_services.py` - Unit tests for similarity and edge services
- `test_wcc_clustering_service.py` - Unit tests for clustering service

#### Integration Tests
- `test_integration_and_performance.py` - End-to-end integration tests with real ArangoDB
- Performance benchmarks for all components
- Complete pipeline testing

### Performance Improvements

- **Blocking**: O(n) complexity vs O(n^2) for composite keys
- **Similarity**: Batch fetching reduces network overhead by 99%+
- **Clustering**: Server-side AQL processing vs client-side Python
- **Overall**: ~87% code reduction for projects using these features

### Breaking Changes

**None** - Version 2.0 is fully backward compatible. All existing APIs remain unchanged.
New features are additive and don't modify existing functionality.

### Dependencies

- Existing: `jellyfish` and `python-Levenshtein` already in requirements.txt
- No new dependencies added

### Migration

Projects can migrate incrementally:
1. Existing code continues to work without changes
2. New features can be adopted component by component
3. See [Migration Guide](docs/guides/MIGRATION_GUIDE_V3.md) for detailed instructions

### Technical Details

#### Design Principles
- **Generic & Reusable**: No hardcoded collection or field names
- **Configuration-Driven**: All behavior controlled through parameters
- **Performance-Optimized**: Proven patterns from production use
- **Well-Documented**: Comprehensive API docs and examples

#### Quality Metrics
- Zero linter errors
- 100% type hints on public APIs
- 100% docstring coverage on public methods
- Comprehensive unit and integration tests

#### Supported Versions
- ArangoDB: 3.11+, 3.12+
- Python: 3.8+, 3.9+, 3.10+, 3.11+

---

## [1.x.x] - Previous Versions

See git history for previous version changes. Version 2.0 represents a major
enhancement adding production-grade entity resolution components while maintaining
full backward compatibility with version 1.x.

---

## Future Enhancements

### Planned Features
- ONNX Runtime GPU acceleration (CoreML on Apple Silicon, CUDA/TensorRT on Linux)
- End-to-end integration test suite with real ArangoDB in CI
- MCP server endpoint lifecycle tests
- Replace `fuzzywuzzy` dependency with `thefuzz`
- `py.typed` marker for downstream mypy consumers

### Shipped (see 3.5.1)
- ~~ONNX Runtime embedding backend~~ (3.5.1)
- ~~GraphRAG and document entity extraction~~ (3.5.1)
- ~~Geospatial-temporal validation~~ (3.5.1)
- ~~Shard-parallel address blocking for ArangoDB clusters~~ (3.5.1)
- ~~`AddressERPipeline` first-class library class~~ (3.5.1)

### How to Contribute
See CONTRIBUTING.md (if available) or open issues/PRs on the project repository.

---

**Document Version:** 2.1 
**Date:** March 30, 2026 
**Library Version:** 3.5.1
