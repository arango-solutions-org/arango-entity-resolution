# Performance Guide

How to choose strategies and backends, and how to measure them on your own data.
Measured times and quality are in [BENCHMARKS.md](../BENCHMARKS.md); this guide
does not repeat them.

---

## Blocking Strategy Selection

Blocking decides how many pairs the rest of the run has to score, so tune it first.

| Strategy | Finds | Best for |
|----------|-------|----------|
| `exact` (`CollectBlockingStrategy`) | Records that agree on every key | Phone + state, address + postcode |
| `bm25` (`BM25BlockingStrategy`) | Similar text, through an ArangoSearch view | Company names, addresses |
| `vector` (`VectorBlockingStrategy`) | Similar meaning, through a native vector index (ArangoDB 3.12+) | Abbreviations, paraphrases |
| `lsh` (`LSHBlockingStrategy`) | Approximately similar embeddings, by hashing | Semantic pre-filter without a vector index |
| `HybridBlockingStrategy` (library only) | BM25 candidates checked with Levenshtein | Fuzzy names where BM25 alone returns too many pairs |

The README's [blocking table](../../README.md#blocking-strategies) lists every
strategy and which of them a configuration file can select.

### Combining Strategies

In a configuration file, list them under `strategies`:

```yaml
entity_resolution:
  blocking:
    merge_mode: union          # or intersection
    strategies:
      - {strategy: exact, fields: [{field: phone}]}
      - {strategy: bm25, search_field: name}
```

From Python, use `MultiStrategyOrchestrator`:

```python
from entity_resolution import MultiStrategyOrchestrator

orchestrator = MultiStrategyOrchestrator(
    strategies=[collect_strategy, bm25_strategy, vector_strategy],
    merge_mode="union",       # "union" for recall, "intersection" for precision
    deduplicate=True,
)
candidates = orchestrator.run()
print(orchestrator.get_statistics())
```

**Rule of thumb:** start with exact blocking on reliable fields, add BM25 for
names, then add vector blocking if true matches are still being missed.

---

## Clustering Backend Selection

| Backend | Runs in | Time | Notes |
|---------|---------|------|-------|
| `python_union_find` | Your process | Near-linear in edges | The general-purpose default |
| `python_sparse` | Your process | Linear in vertices and edges | SciPy; needs the `[sparse]` extra |
| `python_dfs` | Your process | Linear in vertices and edges | Kept for compatibility |
| `aql_graph` | ArangoDB | Depends on the server | Graph traversal; avoids fetching the edges |
| `gae_wcc` | Graph Analytics Engine | Linear in vertices and edges | Enterprise; for the largest graphs |

### Auto Backend

`auto` is the default. It counts the edges, then picks:

1. `gae_wcc`, if the count is above the threshold and GAE is enabled and reachable
2. `python_sparse`, if the count is above the threshold and SciPy is installed
3. `python_union_find` otherwise

One threshold, 2,000,000 edges unless you change it, governs both of the first two:

```yaml
entity_resolution:
  clustering:
    backend: auto
    auto_select_threshold_edges: 2000000   # the default
    sparse_backend_enabled: true           # the default
    gae:
      enabled: true                        # off by default
      deployment_mode: self_managed
      graph_name: companies_similarity_graph
```

---

## Embedding Performance

`arango-er embedding-benchmark` measures embedding speed on your records and hardware:

```bash
arango-er embedding-benchmark --collection companies --fields name,city \
  --model all-MiniLM-L6-v2 --limit 1000 --batch-size 64
```

| Model | Dimensions | Relative speed |
|-------|-----------|----------------|
| `all-MiniLM-L6-v2` (default) | 384 | Fast |
| `all-mpnet-base-v2` | 768 | Slower, usually more accurate |
| `all-distilroberta-v1` | 768 | Slower |

Embeddings are written once and stored on the records, so this cost is not paid on
every run. `EmbeddingService` defaults to batches of 32. Larger batches use a GPU
better but can run out of memory; `max_batch_size` caps them. See
[Platform Setup](PLATFORM_SETUP.md#generate-embeddings).

---

## Similarity Computation

| Algorithm | Cost per pair | Best for |
|-----------|---------------|----------|
| `exact` | Constant | Categorical fields (state, country) |
| `jaro_winkler` | Grows with the product of the string lengths | Short strings (names, cities) |
| `levenshtein` | Grows with the product of the string lengths | General string comparison |
| `jaccard` | Grows with the number of tokens | Multi-word fields (addresses) |
| `cosine` | Grows with the vector dimension | Stored embeddings |

### Field Weights

Give more weight to the fields that tell records apart:

```yaml
entity_resolution:
  similarity:
    field_weights:
      name: 0.35         # names are distinctive
      phone: 0.25        # a phone number is almost unique
      address: 0.20      # addresses vary in format
      city: 0.10         # many entities share a city
      state: 0.10        # many entities share a state
```

`arango-er profile --emit-config` suggests weights from your data.

---

## Writing Edges

Edges are written in batches of 1,000, four batches at a time. That needs no tool
besides the database connection.

- To put less load on a busy server, lower `max_workers` on `SimilarityEdgeService`, or
  `edge_write_workers` in the address pipeline. `1` writes one batch after another.
- A larger `batch_size` did not help in our measurements; writing in parallel did.
- `arangoimport` takes about as long.
- If you compute edges yourself in AQL, set `intermediateCommitCount` to 1,000 and run
  about four queries at once, each on its own key range. With the default options, one
  query that inserts everything is slow and can run a server out of memory.

[Writing edges](../BENCHMARKS.md#writing-edges) has the measurements.

---

## Benchmarking

```bash
# Compare exact and BM25 blocking against labelled pairs
arango-er benchmark \
  --collection companies \
  --ground-truth ./ground_truth.json \
  --baseline-field city \
  --search-view companies_search \
  --search-field name \
  --output-dir ./benchmark_results

# Embedding runtime diagnostics
arango-er runtime-health -c config.yaml

# Compare them with a stored baseline
arango-er runtime-health-compare -c config.yaml \
  --registry-file artifacts/runtime/runtime_registry.json
```

[Blocking Benchmarks](../development/BLOCKING_BENCHMARKS.md) describes the
ground-truth format, and the
[Runtime Health CI Runbook](../development/RUNTIME_HEALTH_CI_RUNBOOK.md) the baselines.

### Profiling Tips

1. **Blocking** is usually the bottleneck: time `generate_candidates()` first.
2. **Similarity** scales with the number of candidates, so reduce blocking output before tuning it.
3. **Clustering** is rarely the slow step until there are millions of edges.
