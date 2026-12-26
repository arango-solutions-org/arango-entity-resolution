# Quick Start Guide

Run your first pipeline from the command line. For a self-contained Python example
with sample records, see [Try it in five minutes](../../README.md#try-it-in-five-minutes).

---

## 1. Install

You need Python 3.11 or later and an ArangoDB server (3.12 for vector blocking).

```bash
pip install arango-entity-resolution
```

Optional extras:

```bash
pip install "arango-entity-resolution[mcp]"
pip install "arango-entity-resolution[llm]"
pip install "arango-entity-resolution[ml]"
pip install "arango-entity-resolution[ui]"
```

## 2. Point the Library at ArangoDB

Set the standard environment variables:

```bash
export ARANGO_HOST=localhost
export ARANGO_PORT=8529
export ARANGO_USERNAME=root
export ARANGO_PASSWORD=your-password
export ARANGO_DATABASE=your-database
```

## 3. Run a Pipeline

Save this as `er_config.yaml`. It assumes a `companies` collection whose records
have `name` and `city`:

```yaml
entity_resolution:
  entity_type: "company"
  collection_name: "companies"
  edge_collection: "companies_similarity_edges"
  cluster_collection: "companies_clusters"
  blocking:
    strategy: "exact"
    fields: ["city"]        # only compare records in the same city
  similarity:
    algorithm: "jaro_winkler"
    threshold: 0.85
    field_weights:
      name: 0.7
      city: 0.3
  clustering:
    store_results: true
```

Run it:

```bash
arango-er run --config ./er_config.yaml
```

## 4. Inspect Results

Check the pipeline state:

```bash
arango-er status --collection companies
```

List stored clusters:

```bash
arango-er clusters --collection companies --limit 20
```

Review them in the browser (needs the `[ui]` extra):

```bash
arango-er ui --open
```

## 5. Export Results

```bash
arango-er export --collection companies --output-dir ./exports
```

This writes:
- one JSON export with metadata, stats, and clusters
- one CSV cluster summary with quality fields

## 6. Run a Blocking Benchmark

This compares exact blocking with BM25 blocking, so it needs an ArangoSearch view
over the collection; [Custom Collections](CUSTOM_COLLECTIONS_GUIDE.md) shows how to
create one. Create a ground-truth file:

```json
[
  {"record_a_id": "a1", "record_b_id": "a2", "is_match": true}
]
```

Run the benchmark:

```bash
arango-er benchmark \
  --collection companies \
  --ground-truth ./ground_truth.json \
  --baseline-field city \
  --search-view companies_search \
  --search-field name \
  --output-dir ./benchmark_results
```

## 7. Start the MCP Server

For local IDE / Claude Desktop use:

```bash
arango-er-mcp
```

For remote HTTP MCP clients:

```bash
arango-er-mcp --transport sse --port 8080
```

## 8. Enable Advanced Options

### Field Transformers

```yaml
similarity:
  transformers:
    phone: ["e164"]
    state: ["state_code"]
    name: ["company_suffix"]
```

### Active Learning

Sends uncertain pairs to an LLM. Needs the `[llm]` extra and a provider: see the
[Provider Matrix](PROVIDER_MATRIX.md#llm-providers).

```yaml
active_learning:
  enabled: true
  feedback_collection: "companies_llm_feedback"
  refresh_every: 25
  low_threshold: 0.55
  high_threshold: 0.80
```

---

## Related Docs

- [API Reference](../api/API_REFERENCE.md)
- [Custom Collections Guide](CUSTOM_COLLECTIONS_GUIDE.md)
- [Advanced Modules Guide](ADVANCED_MODULES_GUIDE.md)
- [Performance Guide](PERFORMANCE_GUIDE.md)
- [README](../../README.md)
