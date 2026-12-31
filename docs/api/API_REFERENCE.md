# API Reference

Current reference for the shipped public surface of `arango-entity-resolution`.

This document focuses on the interfaces users are most likely to touch directly:

- CLI entrypoints
- MCP server entrypoints
- configuration-driven pipelines
- core Python services

For what changed in each release, see the [CHANGELOG](../../CHANGELOG.md).

---

## Installation Extras

```bash
pip install arango-entity-resolution
pip install "arango-entity-resolution[mcp]"          # MCP server
pip install "arango-entity-resolution[llm]"          # LLM match verification
pip install "arango-entity-resolution[ml]"           # embeddings (sentence-transformers, torch)
pip install "arango-entity-resolution[ui]"           # steward Workbench
pip install "arango-entity-resolution[onnx]"         # run an exported ONNX model
pip install "arango-entity-resolution[onnx-export]"  # export a model to ONNX
pip install "arango-entity-resolution[sparse]"       # scipy clustering backend
```

## Entry Points

| Command | Purpose |
|---------|---------|
| `arango-er` | Run pipelines and use the current CLI surface |
| `arango-er-demo` | Same as `arango-er demo`: resolve fictional multi-source company data and open the steward Workbench on it |
| `arango-er-mcp` | Start the MCP server |

---

## CLI Reference

`arango-er <command> --help` is the authoritative list of a command's options.
Commands that connect to ArangoDB take `--database`, `--host`, `--port`,
`--username` and `--password`, and otherwise read the
[environment](#connection-environment-variables).

| Command | Purpose |
|---------|---------|
| `run` | Run a pipeline from a YAML or JSON configuration file |
| `status` | Show document, edge and cluster counts for a collection |
| `clusters` | List stored clusters and their quality signals |
| `export` | Export clusters and statistics to JSON and CSV |
| `watch` | Resolve new and updated records into clusters incrementally |
| `repair-clusters` | Flag low-coherence clusters and split bridge-joined ones |
| `migrate` | Apply pending schema migrations, or show them with `--status` |
| `migrate-collections` | Move results out of `similarTo` and `entity_clusters`, the shared defaults before 3.17. Reports only, unless given `--apply` |
| `profile` | Profile a collection's fields; `--emit-config` suggests a similarity config |
| `estimate` | Estimate Fellegi-Sunter parameters by EM and store them |
| `canonicalize` | Canonicalize addresses in a file before loading it |
| `address-resolve` | Run the address resolution pipeline |
| `benchmark` | Compare exact and BM25 blocking against ground truth |
| `demo` | Resolve fictional company records and open the Workbench |
| `ui` | Start the steward Workbench |
| `embedding-benchmark` | Measure embedding generation speed |
| `onnx-export` | Export a sentence-transformers model to ONNX |
| `runtime-health` | Show embedding runtime and provider diagnostics |
| `runtime-health-export` | Write those diagnostics to a timestamped JSON file |
| `runtime-health-benchmark` | Benchmark repeated health checks |
| `runtime-health-baseline` | Store a runtime health baseline |
| `runtime-health-compare` | Compare runtime health with a stored baseline |
| `runtime-health-gate` | Run the health and quality checks as a CI gate |
| `runtime-quality-corpus-init` | Create a scaffold corpus for quality checks |
| `runtime-quality-benchmark` | Measure embedding quality on a corpus |
| `runtime-quality-baseline` | Store baseline quality metrics |
| `runtime-quality-compare` | Compare quality metrics with a baseline |
| `runtime-quality-policy-validate` | Validate a quality policy file |
| `runtime-activation-summary` | Summarise runtime matrix artifacts |

The `runtime-*` commands are described in the
[Runtime Health CI Runbook](../development/RUNTIME_HEALTH_CI_RUNBOOK.md). The most
used commands follow.

### `arango-er run`

Run a configuration-driven entity-resolution pipeline.

```bash
arango-er run --config config/er_config.example.yaml
```

Common connection overrides:

```bash
arango-er run --config my_config.yaml \
  --database mydb --host localhost --port 8529 -u root -p secret
```

### `arango-er status`

Inspect the current ER state for a collection.

```bash
arango-er status --collection companies
```

Returns a JSON summary including:
- `total_documents`
- `edge_stats`
- `cluster_count`
- collection names used for edges and clusters

### `arango-er clusters`

List stored clusters and their quality signals.

```bash
arango-er clusters --collection companies --limit 20 --min-size 2
```

Returns cluster entries containing:
- `cluster_id`
- `members`
- `size`
- `representative`
- `edge_count`
- `average_similarity`
- `min_similarity`
- `max_similarity`
- `density`
- `quality_score`

### `arango-er export`

Export stored clusters and pipeline statistics to JSON and CSV.

```bash
arango-er export --collection companies --output-dir ./exports
```

Output artifacts:
- one JSON envelope with `metadata`, `stats`, and `clusters`
- one flat CSV summary with cluster-level quality fields

### `arango-er benchmark`

Run the supported exact-vs-BM25 blocking benchmark workflow.

```bash
arango-er benchmark \
  --collection companies \
  --ground-truth ./ground_truth.json \
  --baseline-field city \
  --search-view companies_search \
  --search-field name \
  --output-dir ./benchmark_results
```

This command is built on `ABEvaluationHarness` and writes JSON/CSV benchmark artifacts.

---

## MCP Server Reference

Start the MCP server:

```bash
arango-er-mcp
arango-er-mcp --transport sse --port 8080
```

### Tools

| Tool | Purpose |
|------|---------|
| `list_collections` | List document and edge collections with counts |
| `find_duplicates` | Run blocking, similarity and clustering on a collection |
| `pipeline_status` | Document, edge and cluster counts for a collection |
| `resolve_entity` | Find existing records that match a given record (read-only) |
| `resolve_entity_cross_collection` | Link entities across two collections |
| `resolve_and_commit` | Resolve one record into the graph and re-cluster the affected component (writes) |
| `explain_match` | Field-by-field explanation of a pair's score |
| `get_clusters` | Stored clusters with quality metadata |
| `merge_entities` | Preview a golden record for a set of records |
| `profile_dataset` | Profile a dataset for the advisor tools |
| `profile_fields` | Profile fields and optionally emit a similarity config |
| `recommend_resolution_strategy` | Rank strategy families from a profile and objectives |
| `recommend_blocking_candidates` | Rank blocking keys from a profile |
| `evaluate_blocking_plan` | Estimate a blocking plan's pair volume and risks |
| `estimate_feature_weights` | Estimate field weights and a threshold from labeled pairs |
| `simulate_pipeline_variants` | Compare several pipeline configurations |
| `export_recommended_config` | Export a recommendation as YAML or JSON |

Several tools take an `options` object as well as top-level arguments: see the
[MCP Options Migration Guide](../development/MCP_OPTIONS_MIGRATION_GUIDE.md).

### Resources

- `arango://collections/{collection}/summary`
- `arango://clusters/{collection}/{key}`

Use `stdio` for Claude Desktop and local IDE integrations. Use SSE only for clients that support remote HTTP MCP connections. SSE binds to `127.0.0.1` and refuses any other host without a token: see [SECURITY.md](../../SECURITY.md#web-ui-and-mcp-sse-authentication).

---

## Connection Environment Variables

| Variable | Default | Notes |
|----------|---------|-------|
| `ARANGO_HOST` | `localhost` | |
| `ARANGO_PORT` | `8529` | |
| `ARANGO_ENDPOINT` | unset | Full URL, `https://` included. `arango-er` uses it only where `ARANGO_HOST` or `ARANGO_PORT` is unset; the MCP server prefers it to both. An explicit `--host` wins over all three |
| `ARANGO_TLS` | unset | `true` connects to `ARANGO_HOST`, or a `--host` without a scheme, over `https` |
| `ARANGO_USERNAME` | `root` | |
| `ARANGO_PASSWORD` | none | `ARANGO_ROOT_PASSWORD` is also accepted; there is no built-in password |
| `ARANGO_DATABASE` | `entity_resolution` for `arango-er`, `_system` for the MCP server | Set it rather than rely on the default |

---

## Configuration-Driven Pipeline

Primary classes:

```python
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline
```

### Key Config Objects

- `BlockingConfig`
- `SimilarityConfig`
- `ClusteringConfig`
- `EmbeddingConfig`
- `ActiveLearningConfig`
- `ERPipelineConfig`

### Example

```python
from entity_resolution.config.er_config import (
    BlockingConfig,
    ClusteringConfig,
    ERPipelineConfig,
    SimilarityConfig,
)
from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline

cfg = ERPipelineConfig(
    entity_type="company",
    collection_name="companies",
    edge_collection="companies_similarity_edges",
    cluster_collection="companies_clusters",
    blocking=BlockingConfig(strategy="exact", fields=["name", "city"]),
    similarity=SimilarityConfig(
        threshold=0.85,
        field_weights={"name": 0.7, "city": 0.3},
        transformers={"name": ["company_suffix"]},
    ),
    clustering=ClusteringConfig(store_results=True),
)

pipeline = ConfigurableERPipeline(db=db, config=cfg)
results = pipeline.run()
```

---

## Python Services

### Blocking

- `CollectBlockingStrategy`
- `BM25BlockingStrategy`
- `VectorBlockingStrategy`
- `LSHBlockingStrategy`
- `GraphEmbeddingBlockingStrategy` (import from `entity_resolution.strategies`)
- `HybridBlockingStrategy`
- `GeographicBlockingStrategy`
- `GraphTraversalBlockingStrategy`
- `ShardParallelBlockingStrategy`
- `MultiStrategyOrchestrator`, which combines several

### Similarity and Matching

- `WeightedFieldSimilarity`
- `BatchSimilarityService`
- `SimilarityEdgeService`
- `CrossCollectionMatchingService`
- `IncrementalResolver` (import from `entity_resolution.core.incremental_resolver`)
- `SemanticCanonicalHubResolver` (import from `entity_resolution.canonical_hub`)

### Clustering and Consolidation

- `WCCClusteringService`
- `GoldenRecordPersistenceService`

### Reporting and Evaluation

- `ClusterExportService`
- `ABEvaluationHarness`
- `run_blocking_benchmark()`

### LLM / Reasoning

- `LLMMatchVerifier`
- `AdaptiveLLMVerifier`
- `FeedbackStore`
- `ThresholdOptimizer`

### Embedding Service

- `EmbeddingService`
- `OnnxRuntimeEmbeddingBackend`

---

## Data Shapes

### Candidate Pair Shape

Blocking strategies typically return:

```python
{
    "doc1_key": "a1",
    "doc2_key": "a2",
    "method": "collect_blocking",
}
```

### Ground-Truth Shape for Benchmarks

```json
[
  {"record_a_id": "a1", "record_b_id": "a2", "is_match": true}
]
```

### Exported Cluster Shape

```json
{
  "cluster_id": "cluster_000001",
  "size": 2,
  "member_keys": ["a1", "a2"],
  "edge_count": 1,
  "average_similarity": 0.91,
  "density": 1.0,
  "quality_score": 0.95
}
```

---

## Related Documentation

- [Quick Start Guide](../guides/QUICK_START.md)
- [Advanced Modules Guide](../guides/ADVANCED_MODULES_GUIDE.md)
- [Testing Guide](../TESTING.md)
- [Blocking Benchmarks](../development/BLOCKING_BENCHMARKS.md)
- [README](../../README.md)
