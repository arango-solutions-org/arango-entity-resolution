# ArangoDB Entity Resolution

An open-source accelerator for entity resolution on ArangoDB.

A knowledge graph built from several sources holds the same customer, company or person many times, written differently in each. Resolving those duplicates usually means buying a commercial tool or service, or spending months building blocking, matching, clustering and review yourself. This accelerator gives you a working pipeline that you configure instead:
- record blocking;
- field-level and probabilistic scoring;
- graph clustering and golden records;
- a steward review UI;
- optional LLM verification;
- an MCP server for AI agents.

It all runs where your graph already lives. Matching quality and speed are measured on public benchmarks of up to 66,879 records: see [Benchmark Results](#benchmark-results) and the [scale limits](docs/BENCHMARKS.md#scale-limits).

**Version 3.16.0** | [Changelog](CHANGELOG.md) | [PyPI](https://pypi.org/project/arango-entity-resolution/)

## Installation

```bash
pip install arango-entity-resolution

# With optional features
pip install "arango-entity-resolution[mcp]"       # MCP server for AI agents
pip install "arango-entity-resolution[llm]"       # LLM match verification
pip install "arango-entity-resolution[ml]"        # Vector embeddings (sentence-transformers)
pip install "arango-entity-resolution[ui]"        # Steward Workbench web UI
pip install "arango-entity-resolution[onnx]"      # ONNX Runtime embedding backend
pip install "arango-entity-resolution[sparse]"    # scipy clustering backend for very large graphs
pip install "arango-entity-resolution[mcp,llm,ml,ui,onnx,sparse]"  # Everything
```

## Quick Start

### Try it in five minutes

You need Docker and Python 3.11 or later. Start ArangoDB and install the library:

```bash
docker run -d --name arangodb -p 8529:8529 -e ARANGO_ROOT_PASSWORD=letmein arangodb:3.12
pip install arango-entity-resolution
```

Then resolve six customer records, written three different ways, into two entities:

```python
from arango import ArangoClient
from entity_resolution import ConfigurableERPipeline, ERPipelineConfig

db = ArangoClient(hosts="http://localhost:8529").db("_system", username="root", password="letmein")
customers = db.collection("customers") if db.has_collection("customers") else db.create_collection("customers")
customers.truncate()
customers.insert_many([
    {"_key": "1", "name": "Acme Corporation",      "city": "Boston",  "phone": "617-555-0100"},
    {"_key": "2", "name": "ACME Corp.",            "city": "Boston",  "phone": "(617) 555-0100"},
    {"_key": "3", "name": "Acme Corp",             "city": "Boston",  "phone": "6175550100"},
    {"_key": "4", "name": "Globex Industries",     "city": "Chicago", "phone": "312-555-0199"},
    {"_key": "5", "name": "Globex Industries Inc", "city": "Chicago", "phone": "312 555 0199"},
    {"_key": "6", "name": "Initech",               "city": "Austin",  "phone": "512-555-0142"},
])

config = ERPipelineConfig.from_dict({"entity_resolution": {
    "collection_name": "customers",
    "blocking": {"strategy": "exact", "fields": ["city"]},       # only compare records in the same city
    "similarity": {
        "field_weights": {"name": 0.6, "phone": 0.4},
        "transformers": {"name": ["company_suffix"], "phone": ["digits_only"]},
        "threshold": 0.8,
    },
}})
ConfigurableERPipeline(db=db, config=config).run()

for cluster in db.collection("customers_clusters").all():
    print(sorted(cluster["member_keys"]))   # ['1', '2', '3'] and ['4', '5']
```

From here, point `collection_name` at your own data, choose a blocking strategy that suits it, and open the steward Workbench (`arango-er ui`) to review the results.

### See the Workbench on demo data

```bash
pip install "arango-entity-resolution[ui]"
arango-er demo --open
```

The demo resolves fictional company records from three systems (a CRM, billing and web sign-ups), each writing the same company its own way, and opens the steward Workbench on the result. It starts its own ArangoDB in Docker, reachable only from your machine. If [Ollama](https://ollama.com) is running, a local model checks the uncertain pairs; nothing leaves your machine. `--llm none` skips that step, and `--host`/`--port` use a server you already run instead of Docker. On a server, the demo uses a database of its own (`aer_demo`) and refuses one that holds anything else.

The data includes different companies with similar names in the same city. Most of these look-alike pairs score as a match, such as Bluefin Analytics and Bluefield Analytics Consulting (Boston, same postcode), so the Clusters page has wrong merges to find and split.

### CLI

```bash
# Run a pipeline from YAML config
arango-er run --config config/er_config.example.yaml

# Inspect clusters
arango-er status --collection companies
arango-er clusters --collection companies --limit 20

# Export results
arango-er export --collection companies --output-dir ./exports
```

### Python

With a YAML config file and a python-arango database handle `db`, as in the five-minute example:

```python
from entity_resolution import ConfigurableERPipeline, ERPipelineConfig

config = ERPipelineConfig.from_yaml("config/er_config.example.yaml")  # in this repository
pipeline = ConfigurableERPipeline(config=config, db=db)
results = pipeline.run()

print(f"Candidates: {results['blocking']['candidate_pairs']}")
print(f"Clusters:   {results['clustering']['clusters_found']}")
```

### MCP Server (AI Agent Integration)

```bash
# stdio for Claude Desktop / Cursor
arango-er-mcp

# SSE for remote clients
arango-er-mcp --transport sse --port 8080
```

Exposes 17 tools and 2 resources for any MCP-compatible AI agent. See [MCP Tools](#mcp-tools) below for the full inventory.

## How It Works

Entity resolution runs as a multi-stage pipeline, each stage narrowing candidates and increasing precision:

```
Data Sources → Blocking → Similarity → Clustering → Golden Records
                 ↓            ↓            ↓
              99%+ pair    Field-level   Graph-based
              reduction    scoring       grouping
```

**Stage 1 — Record Blocking** reduces O(n²) comparisons to O(n) using ArangoSearch full-text indexes, phonetic matching, n-gram overlap, vector similarity, and location keys (state, city or ZIP code).

**Stage 2 — Similarity Scoring** computes field-level similarity (Jaro-Winkler, Levenshtein, Jaccard) with configurable weights and a Fellegi-Sunter probabilistic framework.

**Stage 3 — Clustering** groups matched pairs into entity clusters using Weakly Connected Components with pluggable backends (Union-Find, DFS, scipy sparse, AQL graph, or GAE enterprise).

**Stage 4 — Golden Record Generation** fuses cluster members into authoritative master records with source ranking, conflict resolution, and full audit trail.

Optional AI stages can be inserted into the pipeline:

- **LLM Match Verification** — auto-calls an LLM for ambiguous pairs in a configurable confidence band (0.55–0.80 by default; [measured results](docs/BENCHMARKS.md#llm-verification-of-the-ambiguous-band-measured))
- **GraphRAG Entity Extraction** — extracts entities from unstructured documents and links them to the graph
- **Geospatial-Temporal Validation** — confirms or rejects matches based on location and time feasibility

## Key Features

### Blocking Strategies

Six strategies can be selected from pipeline configuration with
`blocking.strategy`; four more are Python classes you construct yourself.

| Strategy | `blocking.strategy` | Use Case |
|----------|---------------------|----------|
| **Exact / COLLECT** | `exact` | High-precision blocking on email, phone, composite keys |
| **BM25** | `bm25` | Token matching ranked by BM25 over an ArangoSearch view; pair completeness 0.890–1.000 on the four [Leipzig benchmarks](docs/BENCHMARKS.md#summary) |
| **ArangoSearch** | `arangosearch` | Alias of `bm25` |
| **Vector / ANN** | `vector` | Semantic similarity via sentence-transformers embeddings; **requires** ArangoDB 3.12+ with a native `APPROX_NEAR_COSINE` vector index (no brute-force fallback) |
| **LSH** | `lsh` | Locality-sensitive hashing for high-dimensional data |
| **Graph embedding** | `graph_embedding` | node2vec embeddings of an existing relationship graph; needs `blocking.edge_collection`; small/medium graphs |
| **Hybrid** | library only: `HybridBlockingStrategy` | BM25 retrieval re-scored with Levenshtein |
| **Geographic** | library only: `GeographicBlockingStrategy` | Blocks on state, city, city and state, ZIP code range or ZIP prefix; no coordinate distance (see `GeospatialValidator` for that) |
| **Graph Traversal** | library only: `GraphTraversalBlockingStrategy` | Shared-identifier network analysis |
| **Shard-Parallel** | library only: `ShardParallelBlockingStrategy` | Optimised for sharded ArangoDB clusters |

`blocking.filters` restricts blocking to the records that match it, on **both** sides of every candidate pair, for every strategy above. Use it to resolve one scope of a collection that holds several, such as one ontology among many:

```yaml
blocking:
  strategy: bm25
  search_field: label
  filters:
    ontology_id: {equals: onto_a}
    expired: {in: [NEVER]}
```

Operators: `not_null`, `equals`, `not_equal`, `in`, `min_length`, `max_length`, `contains` and `regex`. Every value is bound as a query parameter, and an unknown operator is an error rather than being skipped. Vector search applies the candidate-side filter after the index's top-k and over-fetches to compensate, so a narrow filter in a large collection can still return fewer neighbours than `limit_per_entity`.

A config key that nothing reads, usually a misspelling, raises a `UserWarning` naming it and the key it most resembles, instead of silently running the default.

### Resolving one scope of a shared collection

One collection can hold several independent slices, such as many ontologies, and be resolved one slice at a time. `scope` names the slice. Blocking reads only records in it, on both sides of every pair. Every edge the run writes carries it. Clustering follows only edges whose two records are in it, under every backend, and replaces only that scope's clusters instead of truncating the collection. Scoped clusters have stable keys (the scope's values plus a hash of the members) and carry `scope`. Membership is decided by the records, so a steward's verdict edges count.

```yaml
entity_resolution:
  collection_name: ontology_classes
  edge_collection: class_similarity
  cluster_collection: class_clusters
  scope: {ontology_id: onto_a}

  blocking:
    fields: [{field: label}]
    filters: {expired: {equals: NEVER}}
    merge_mode: union            # or intersection
    strategies:                  # several strategies in one run
      - {strategy: bm25, search_field: label}
      - {strategy: vector, embedding_field: label_embedding, similarity_threshold: 0.85}

  similarity:
    threshold: 0.75
    field_weights: {label: 0.4, uri: 0.2, label_embedding: 0.2, graph_context: 0.2}
    field_algorithms: {uri: exact, label_embedding: cosine}
    field_policies: {uri: match_only}    # a URI match counts; a mismatch is neutral
    normalization: {fold_accents: true}  # NFKC runs by default
    graph_context:
      neighbor_identity: uri             # compare neighbours by uri, not _id
      features: [neighbor_jaccard]
      relations:
        - {name: parents, collection: subclass_of, direction: outbound, weight: 2,
           edge_filters: {expired: {equals: NEVER}}}
        - {name: properties, collection: rdfs_domain, direction: inbound,
           edge_filters: {expired: {equals: NEVER}}}

  edges:
    metadata: {run_id: r42}
    include_field_scores: true
```

Each entry of `blocking.strategies` overrides the section's own settings and adds to its `filters`. Each graph relation scores as `graph_<name>`: the Jaccard of the two records' neighbours over that relation. `graph_context` combines the relations by weight. Any of them can be weighted in `field_weights` like an attribute. When neither record has a neighbour over a relation, its score is unknown, not 0: it leaves the weighting, and takes the null level under Fellegi-Sunter. `GoldenRecordPersistenceService(scope=...)` builds and retires golden records inside one scope.

Weight graph evidence lightly when another field already decides most pairs. On the OAEI Anatomy ontology-matching benchmark, with the label as that field, graph evidence lowered the best F1 as a weighted field. Under `scoring_method: fellegi_sunter` it added a little. See [BENCHMARKS.md](docs/BENCHMARKS.md#graph-evidence-on-ontology-matching-measured). Set `features: []` to use the relations alone, without the three union features.

### Clustering Backends

The default `backend: auto` selects the best available backend based on edge count, optional dependencies, and whether the ArangoDB Graph Analytics Engine is reachable:

| Backend | Best For | Selection |
|---------|----------|-----------|
| `python_union_find` | General purpose | Default when GAE is unavailable |
| `python_dfs` | Reliable DFS traversal | Explicit only |
| `python_sparse` | Very large dense graphs | Auto-selected above 2M edges when scipy installed |
| `aql_graph` | Server-side processing | Explicit only |
| `gae_wcc` | Enterprise-scale (millions of edges) | Auto-selected when GAE is enabled and reachable |

#### GAE Clustering (Enterprise)

For graphs too large for in-process clustering, the `gae_wcc` backend offloads WCC to the [ArangoDB Graph Analytics Engine](https://docs.arangodb.com/stable/data-science/graph-analytics-engine/) — a dedicated compute cluster. The backend manages the full lifecycle: engine deployment, graph loading, WCC execution, result storage, and cleanup.

```yaml
clustering:
  backend: auto
  gae:
    enabled: true
    deployment_mode: self_managed   # or auto: create and delete a temporary graph
    graph_name: companies_similarity_graph
    engine_size: e16
    auto_cleanup: true
    timeout_seconds: 3600
```

Supports both self-managed deployments (JWT auth) and ArangoGraph Managed Platform (oasisctl bearer token). The platform is chosen by the environment, not the config file: set `GAE_DEPLOYMENT_MODE=amp` for ArangoGraph; the default is `self_managed`.

### Embedding & GPU Support

Vector blocking reads embeddings already stored on your records. The pipeline does not create them: generate them first with `EmbeddingService.ensure_embeddings_exist` ([how](docs/guides/PLATFORM_SETUP.md#generate-embeddings)). With `device="auto"` it picks the best available hardware:

| Device | Platform | How to use |
|--------|----------|------------|
| **CUDA** | Linux / Windows with NVIDIA GPU | `device: auto` (auto-detected) or `device: cuda` |
| **MPS** | macOS with Apple Silicon | `device: auto` (auto-detected) or `device: mps` |
| **CPU** | Any platform | `device: cpu` (fallback) |

The `embedding:` section of a configuration file starts that runtime at the beginning of a run and reports its health:

```yaml
embedding:
  model_name: all-MiniLM-L6-v2
  device: auto              # selects CUDA > MPS > CPU at runtime
  runtime: pytorch          # or onnxruntime, which also needs onnx_model_path
```

`OnnxRuntimeEmbeddingBackend` (`pip install "arango-entity-resolution[onnx]"`) runs a sentence-transformers model exported to ONNX with `arango-er onnx-export` (`[onnx-export]` extra).

### LLM Match Curation

When similarity scoring produces ambiguous pairs (default 0.55–0.80 confidence), the pipeline can auto-delegate them to an LLM for a match/no-match decision, without manual review.

**Measured, on 200 ambiguous Amazon-Google pairs** ([full results](docs/BENCHMARKS.md#llm-verification-of-the-ambiguous-band-measured)) — the model matters, and not in the direction the provider table suggests:

| Judge | Accuracy on those pairs | Cost / 1,000 pairs |
|---|---|---|
| score threshold alone | 0.565 | — |
| `ollama/llama3.1:8b` (local) | **0.510** | $0 |
| `openrouter/google/gemini-3.8-flash` | **0.810** | ~$2.00 |
| `openrouter/anthropic/claude-opus-5` | **0.820** | ~$11.20 |

Two things follow. A competent model is worth a lot — +0.25 accuracy on exactly the pairs the score cannot settle. And **a small local model is not competent at this**: llama3.1:8b answered "match" for 87% of pairs when 38% were matches, and scored below the threshold it was meant to improve on (not a significant difference, but no evidence it helps). Verify on your own data before trusting a local model here.

Note also what improves: these models raise accuracy by recovering **recall**. All three *over-merge* — precision is their weakest dimension (0.67 and 0.68 for the two that work). If precision is your constraint, this tier is not the fix.

The default 0.55–0.80 band was never derived from data, and it is narrow. On Amazon-Google it contains only 8.5% of the matcher's errors, so verification there has little to work with; a wider band (0.30–0.95) reaches 61%. Derive the band from labelled pairs instead of accepting the default:

```python
from entity_resolution.learning.review_band import measure_review_bands, select_review_band

# scores: {(key_a, key_b): similarity}; labels: {(key_a, key_b): is_match}
selection = select_review_band(scores, labels, threshold=0.8)
print(selection.band, selection.measurement.error_share, selection.warning)
print(measure_review_bands(scores, labels, threshold=0.8).to_dict())  # compare candidate bands
```

`select_review_band` returns the narrowest band holding 80% of the scored errors, and declines (keeping the default, with a warning) when fewer than 20 labelled errors have a score. `labelled_scores_from_feedback(store)` builds `scores` and `labels` from the human verdicts in a feedback store. A run that leaves the band unset reports `review_band: {"source": "default"}` in its `active_learning` statistics and logs a warning.

The verifier works with any provider supported by [litellm](https://docs.litellm.ai/), including fully local models that need no API key:

| Provider | Example model string | API key required |
|----------|---------------------|------------------|
| **Ollama** (local) | `ollama/llama3.1:8b`, `ollama/mistral` | No — but see the measurements above |
| **OpenRouter** | `openrouter/google/gemini-2.0-flash` | `OPENROUTER_API_KEY` |
| **OpenAI** | `openai/gpt-4o` | `OPENAI_API_KEY` |
| **Anthropic** | `anthropic/claude-3-5-sonnet-20241022` | `ANTHROPIC_API_KEY` |

```yaml
active_learning:
  enabled: true
  llm:
    provider: ollama                # local LLM, no API key needed
    model: llama3.1:8b
    base_url: http://localhost:11434
    timeout_seconds: 120
    healthcheck_on_start: true      # probe the provider when the pipeline starts
  mask_fields: [ssn, email]         # hash these values before they leave the network
  # low_threshold / high_threshold set the review band. Left unset, the band is
  # the unmeasured 0.55-0.80 default; derive yours with select_review_band.
  refresh_every: 100               # re-optimize thresholds every N verifications
```

**What leaves the network.** By default the provider receives every field of both
records except those starting with `_`. Fields listed in `mask_fields` are sent
as a stable hash instead, so the model can still see that two values are equal
but never sees the values. Masking costs verdict quality on anything fuzzy, so
reserve it for identifiers. A local `ollama/` model sends nothing off the machine.
`fallback_provider` is not implemented: the config still parses it, but a failed
call is not retried against another provider, and setting it raises a `UserWarning`.

The LLM receives both records, the overall similarity score, and field-level scores, and returns a structured JSON verdict with decision, confidence, and reasoning. When the LLM overrides a score, the system synthesises a new score that pushes the pair above or below the thresholds so downstream clustering reflects the decision.

**Active Learning** wraps the verifier in a feedback loop (`AdaptiveLLMVerifier`). Every verdict is persisted to a feedback store in ArangoDB. Human corrections can be recorded via `record_human_correction()`, and the system periodically re-optimizes the low/high thresholds based on accumulated feedback — reducing LLM calls over time as the thresholds converge on the data distribution.

### MCP Tools

The MCP server exposes 17 tools organized into two groups — core ER operations and an advisory layer that helps an AI agent decide *how* to resolve before running the pipeline.

#### Core ER Tools

| Tool | What it does |
|------|-------------|
| `list_collections` | Discover all document/edge collections with counts |
| `find_duplicates` | Run the full blocking → similarity → clustering pipeline |
| `pipeline_status` | Document count, edge stats, cluster count for a collection |
| `resolve_entity` | Find existing records matching a given record (read-only) |
| `resolve_entity_cross_collection` | Link entities across two collections with field mapping |
| `explain_match` | Field-level similarity breakdown between two records |
| `get_clusters` | Return entity clusters with quality metadata (density, similarity stats) |
| `merge_entities` | Preview a golden record merge ("most_complete", "newest", or "first") |
| `resolve_and_commit` | Resolve one record into the graph: link it to its matches and re-cluster only the affected component (writes, unlike `resolve_entity`) |

#### Advisor Tools

An AI agent can use the advisor tools to analyze a dataset, choose the right strategy (including pre-ingest canonicalization vs post-ingest matching), tune weights, and simulate pipeline variants — all before executing anything.

| Tool | What it does |
|------|-------------|
| `profile_dataset` | Profile fields: null rates, distinct counts, heavy hitters, duplicate/hub risk |
| `profile_fields` | Profile fields (semantic type, completeness, cardinality, sample values); optionally emit a recommended similarity config |
| `recommend_resolution_strategy` | Rank strategy families from a profile and objective constraints |
| `recommend_blocking_candidates` | Rank single-field and composite blocking keys by fit score |
| `evaluate_blocking_plan` | Estimate pair volume, block-size distribution, and risk flags |
| `estimate_feature_weights` | Estimate field weights and threshold from labeled pairs |
| `simulate_pipeline_variants` | Compare multiple pipeline configs (runtime, memory, precision, recall) |
| `export_recommended_config` | Export a recommendation as deployable YAML/JSON with SHA256 hash |

The `recommend_resolution_strategy` tool evaluates five strategy families and ranks them against your data profile and objectives:

| Strategy | When it fits |
|----------|-------------|
| `hybrid_block_then_weighted_match` | General purpose — balanced precision, recall, throughput |
| `pre_ingest_canonicalize_then_match` | Canonicalize addresses/names *before* loading to reduce variant noise |
| `deterministic_rules_then_review` | Auditable rule-based matching with human review |
| `embedding_first_nearest_neighbor` | Semantic recall on noisy text (requires embeddings) |
| `graph_first_collective_resolution` | Multi-hop graph reasoning for complex relationship networks |

For address resolution specifically, there is a dedicated `AddressERPipeline` that handles street/city/state/postal normalization, custom analyzers, and address-specific blocking — usable standalone or as part of the recommended strategy.

#### Resources

| URI | Returns |
|-----|---------|
| `arango://collections/{collection}/summary` | Document count, inferred schema, sample documents |
| `arango://clusters/{collection}/{key}` | Full cluster details with all member documents |

### Other Integrations
- **Canonical-hub resolution** — `entity_resolution.canonical_hub` resolves one record to an existing canonical entity, or abstains or refuses with a stated reason, under an explicit precision and scope policy (read-only; native vector index only)
- **ONNX Runtime** — an alternative inference backend for exported embedding models
- **Incremental Resolver** — real-time single-record matching without batch re-run

### Web UI (Optional)

A browser-based interface for analysts and data stewards who need to interact with entity resolution results without writing code.

```bash
pip install "arango-entity-resolution[ui]"
arango-er ui --serve-port 8787 --open    # --port is the ArangoDB port
```

| Screen | What it does |
|--------|-------------|
| **Dashboard** | Operational overview — document counts, cluster stats, pending reviews, pipeline history |
| **Review Queue** | Side-by-side record comparison with field-level similarity scores, LLM reasoning display, and one-click human verdicts (keyboard shortcuts: M/N/S) |
| **Cluster Browser** | Paginated cluster list with quality scores, drill-down to interactive graph visualization (React Flow) |
| **Pipeline Runner** | Configure and execute pipelines with real-time WebSocket progress tracking |
| **Config Builder** | Visual pipeline configuration with advisor tool integration (strategy recommendations, weight estimation, variant simulation) |
| **Entity Resolver** | Interactive single-record resolution for testing |
| **Golden Records** | Field-level provenance, source ranking, and conflict resolution |

The UI calls the same Python services as the CLI and MCP server — no new resolution logic. See [UI Design](docs/architecture/ENTITY_RESOLUTION_UI.md) for architecture details.

## Configuration

Pipelines are driven by YAML (or JSON) configuration:

```yaml
entity_resolution:
  entity_type: company
  collection_name: companies

  blocking:
    strategy: exact
    fields:
      - field: state
      - field: city

  similarity:
    algorithm: jaro_winkler
    threshold: 0.80
    field_weights:
      name: 0.40
      address: 0.30
      phone: 0.20
      email: 0.10

  clustering:
    backend: auto          # picks best available backend
    min_cluster_size: 2
    store_results: true
```

See [`config/er_config.example.yaml`](config/er_config.example.yaml) for an example that shows the optional sections.

## Why ArangoDB?

Entity resolution requires document storage, graph traversal, full-text search, and vector similarity — typically needing 3–4 separate systems. ArangoDB handles all of these natively:

- **Documents** — flexible schema for heterogeneous source records
- **Graphs** — native WCC, traversals, and relationship modeling
- **ArangoSearch** — integrated full-text search with phonetic, n-gram, and BM25 analyzers
- **Vectors** — embedding storage with native vector-index ANN search (`APPROX_NEAR_COSINE`); vector blocking requires ArangoDB 3.12+ (no brute-force fallback)

This eliminates the integration overhead of Elasticsearch + Neo4j + PostgreSQL stacks and keeps blocking, similarity, clustering, and golden records in a single transactional system.

## Benchmark Results

Measured on standard public benchmarks, unsupervised — no labelled training
pairs. **Linkage** tasks (match source A against source B), Leipzig DBS group:

| Dataset | Records | Pair completeness | Pairwise F1 | B-cubed F1 | Magellan (supervised) |
|---------|---------|------------------|-------------|------------|----------------------|
| DBLP-ACM | 4.9K | 1.000 | 0.937 | 0.977 | ~0.98 |
| DBLP-Scholar | 66.9K | 0.996 | 0.840 | 0.987 | ~0.89 |
| Abt-Buy | 2.2K | 0.957 | 0.541 | 0.779 | ~0.43 |
| Amazon-Google | 4.6K | 0.890 | 0.488 | 0.852 | ~0.49 |

**Deduplication** tasks (match a collection against itself), FEBRL person
records — ten structured fields rather than two free-text ones:

| Dataset | Records | Scoring | Pairwise F1 | F1 at default 0.8 | B-cubed F1 |
|---------|---------|---------|-------------|-------------------|------------|
| febrl1 | 1.0K | weighted | 0.998 | 0.759 | 0.999 |
| febrl1 | 1.0K | **Fellegi-Sunter (binary)** | **1.000** | **0.998** | **1.000** |
| febrl3 | 5.0K | weighted | 0.9936 | 0.547 | 0.9963 |
| febrl3 | 5.0K | **Fellegi-Sunter (multi-level)** | **0.9954** | **0.9950** | **0.9989** |

The two tables disagree about which scoring method to use, and that is the
finding: weighted similarity wins on free text, Fellegi-Sunter wins on
structured multi-field records. Which one applies is predictable before you
run anything, from how much your fields differ in how often they agree by
chance — no labels required.

Note the middle column. On structured records the two methods are close at their
best threshold, and the real difference shows at the shipped default: 0.9950
against 0.547 on febrl3. Fellegi-Sunter's posteriors are calibrated, so it does
not require you to find the operating point first.

Binary Fellegi-Sunter fits febrl1 but collapses on febrl3, which is why the
febrl3 row uses comparison levels; the full nine-row comparison is in
[BENCHMARKS.md](docs/BENCHMARKS.md#structured-multi-field-records-where-fellegi-sunter-wins).
Reproduce with `python scripts/run_er_benchmarks.py --dataset all` (linkage), and
for the dedup rows `--dataset febrl1 --scoring-method fellegi_sunter` and
`--dataset febrl3 --scoring-method fellegi_sunter --comparison-levels auto`. Full method, per-dataset detail, scale limits, and
comparison caveats are in [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## Performance

Blocking turns the quadratic comparison into a short candidate list. Measured on an
Apple Silicon laptop against single-node ArangoDB 3.12 (detail and method in
[docs/BENCHMARKS.md](docs/BENCHMARKS.md)):

| Dataset | Records | Possible pairs | Candidate pairs | Blocking | Scoring |
|---------|---------|----------------|-----------------|----------|---------|
| Abt-Buy | 2,173 | 1.2M | 10,895 | 1.7s | 0.2s |
| Amazon-Google | 4,589 | 4.4M | 25,808 | 16.2s | 1.0s |
| DBLP-ACM | 4,910 | 6.0M | 32,278 | 7.1s | 0.3s |
| DBLP-Scholar | 66,879 | 168M | 68,057 | 1160s | 0.8s |

Blocking time grows faster than the data: DBLP-Scholar has ~14x the records of
DBLP-ACM and takes ~160x as long. Throughput beyond these sizes has not been
measured.

Clustering backends scale from Union-Find (general purpose) through scipy sparse (large dense graphs) to GAE enterprise (millions of edges on dedicated compute).

## Project Structure

```
src/entity_resolution/
├── core/           Entity resolver, configurable pipeline, incremental resolver, orchestrator
├── services/       Blocking, similarity, clustering, embedding, export services
│   └── clustering_backends/   Union-Find, DFS, Sparse, AQL, GAE
├── strategies/     Exact, BM25, vector, LSH, graph, geographic, hybrid, shard-parallel blocking
├── mcp/            MCP server (17 tools, 2 resources)
├── reasoning/      LLM verifier, GraphRAG, feedback/active learning
├── enrichments/    Type constraints, context resolver, acronym handler, provenance sweeper
├── etl/            Canonical resolver, normalizers, arangoimport integration
├── similarity/     Weighted field similarity, geospatial/temporal validators
├── config/         YAML/JSON pipeline configuration
└── utils/          Database, logging, validation, constants
```

## Documentation

| Resource | Description |
|----------|-------------|
| [Documentation Index](docs/README.md) | Complete navigation |
| [Quick Start](docs/guides/QUICK_START.md) | Get started in 5 minutes |
| [API Reference](docs/api/API_REFERENCE.md) | CLI, MCP, Python, and config reference |
| [Advanced Modules Guide](docs/guides/ADVANCED_MODULES_GUIDE.md) | Orchestrator, GraphRAG, geospatial, feedback, ETL |
| [Performance Guide](docs/guides/PERFORMANCE_GUIDE.md) | Tuning and scaling |
| [Platform Setup](docs/guides/PLATFORM_SETUP.md) | Generating embeddings on CPU, Apple Silicon, NVIDIA and ONNX Runtime |
| [Provider Matrix](docs/guides/PROVIDER_MATRIX.md) | LLM and embedding provider comparison |
| [Migration Guide](docs/guides/MIGRATION_GUIDE_V3.md) | Upgrading from v1.x or v2.x |
| [Benchmarks](docs/BENCHMARKS.md) | Measured results on public ER benchmarks |
| [PRD](docs/PRD.md) | Requirements and roadmap |

## Examples

| Example | Description |
|---------|-------------|
| [`yaml_config_pipeline.py`](examples/yaml_config_pipeline.py) | Config-driven end-to-end pipeline |
| [`clustering_backend_comparison.py`](examples/clustering_backend_comparison.py) | Compare all clustering backends |
| [`multi_strategy_orchestration.py`](examples/multi_strategy_orchestration.py) | Union/intersection blocking modes |
| [`onnx_runtime_embedding.py`](examples/onnx_runtime_embedding.py) | ONNX export and fast inference |
| [`incremental_resolution.py`](examples/incremental_resolution.py) | Real-time streaming resolution |
| [`ollama_llm_verification.py`](examples/ollama_llm_verification.py) | Local LLM match verification |
| [`vector_blocking_example.py`](examples/vector_blocking_example.py) | Semantic similarity blocking |

## Development

```bash
# Install with dev + test deps
pip install -e ".[dev,test,mcp,llm,ml]"

# Or use the Makefile
make install-all
make test          # all tests
make test-unit     # unit tests only
make lint          # flake8
make format        # black
make typecheck     # mypy
make build         # sdist + wheel
```

Pre-commit hooks validate syntax, check for hardcoded credentials, and verify critical imports. Pre-push hooks run the full test suite against a temporary ArangoDB instance.

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers setup, running the checks and integration tests, and what a pull request needs.

## License

[Apache License 2.0](LICENSE)
