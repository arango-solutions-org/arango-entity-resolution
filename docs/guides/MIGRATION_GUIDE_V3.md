# Migrating to v3

For projects that use v1.x or v2.x of the library, or their own entity-resolution
scripts, and want to move to v3. For changes within v3, see the
[CHANGELOG](../../CHANGELOG.md).

---

## Before You Start

- **Python 3.11 or later.** 3.12.x is the last release line that installs on 3.10.
- **ArangoDB 3.12** is the supported baseline. Vector blocking requires it.
- Record a baseline of your current results (candidate pairs, matches, clusters and
  runtime) so you can compare afterwards.

```bash
pip install --upgrade arango-entity-resolution
arango-er --version
```

If a database holds results from an earlier version, check for schema migrations:

```bash
arango-er migrate --status
arango-er migrate
```

---

## What Replaces What

| Before | In v3 |
|--------|-------|
| Foxx service and its `/entity-resolution/...` endpoints | Removed. Use the Python library, the CLI or the MCP server |
| Hand-written orchestration script | `ConfigurableERPipeline` with a YAML file |
| Hand-written blocking AQL | `CollectBlockingStrategy`, `BM25BlockingStrategy` and [others](../../README.md#blocking-strategies) |
| Hand-written similarity AQL | `BatchSimilarityService` |
| Hand-written connected components | `WCCClusteringService` |
| Hand-written address matching | `AddressERPipeline` |

### Deprecated settings

These still work and emit a warning:

| Deprecated | Use |
|------------|-----|
| `clustering.wcc_algorithm` | `clustering.backend` |
| `WCCClusteringService(use_bulk_fetch=...)` | `WCCClusteringService(backend=...)` |
| Top-level MCP tool arguments that have an `options` equivalent | `options`: see the [MCP Options Migration Guide](../development/MCP_OPTIONS_MIGRATION_GUIDE.md) |

`blocking.strategy: arangosearch` is also accepted, as an alias of `bm25`.

`WCCClusteringService` has no `algorithm` argument, although earlier versions of
this guide showed one. Pass `backend="python_dfs"` instead.

---

## Moving to a Configuration File

This is the shortest route, and replaces an orchestration script entirely:

```yaml
entity_resolution:
  entity_type: company
  collection_name: companies
  edge_collection: companies_similarity_edges
  cluster_collection: companies_clusters

  blocking:
    strategy: exact
    fields: [phone, state]
    max_block_size: 100

  similarity:
    algorithm: jaro_winkler
    threshold: 0.75
    field_weights:
      company_name: 0.4
      ceo_name: 0.3
      address: 0.2
      city: 0.1

  clustering:
    backend: auto
    min_cluster_size: 2
    store_results: true
```

```python
from entity_resolution import ConfigurableERPipeline

pipeline = ConfigurableERPipeline(db=db, config_path="er_config.yaml")
results = pipeline.run()
```

---

## Moving One Stage at a Time

Each stage can also be used on its own, so you can replace one part of a script and
compare its output with your baseline before moving on.

```python
from entity_resolution import (
    BatchSimilarityService,
    BM25BlockingStrategy,
    CollectBlockingStrategy,
    MultiStrategyOrchestrator,
    SimilarityEdgeService,
    WCCClusteringService,
)

# Blocking: two strategies, combined and de-duplicated
phone = CollectBlockingStrategy(
    db=db,
    collection="companies",
    blocking_fields=["phone", "state"],
    filters={"phone": {"not_null": True, "not_equal": ["0"]}, "state": {"not_null": True}},
)
name = BM25BlockingStrategy(
    db=db,
    collection="companies",
    search_view="companies_search",   # must already exist
    search_field="company_name",
    blocking_field="state",
)
candidates = MultiStrategyOrchestrator(strategies=[phone, name]).run()
pairs = [(c["doc1_key"], c["doc2_key"]) for c in candidates]

# Similarity: returns (key1, key2, score) for pairs at or above the threshold
similarity = BatchSimilarityService(
    db=db,
    collection="companies",
    field_weights={"company_name": 0.4, "ceo_name": 0.3, "address": 0.2, "city": 0.1},
)
matches = similarity.compute_similarities(candidate_pairs=pairs, threshold=0.75)

# Edges, then clusters
edges = SimilarityEdgeService(
    db=db, edge_collection="companies_similarity_edges", vertex_collection="companies"
)
edges.create_edges(matches=matches, metadata={"method": "hybrid"})

clustering = WCCClusteringService(
    db=db,
    edge_collection="companies_similarity_edges",
    cluster_collection="companies_clusters",
    vertex_collection="companies",
)
clusters = clustering.cluster(store_results=True)
```

Blocking strategies return a list of dictionaries, not tuples, which is why the
pairs are built explicitly.

### Addresses

```python
from entity_resolution import AddressERPipeline

pipeline = AddressERPipeline(db, {
    "collection": "addresses",
    "field_mapping": {
        "street": "ADDRESS_LINE_1",
        "city": "PRIMARY_TOWN",
        "state": "TERRITORY_CODE",
        "postal_code": "POSTAL_CODE",
    },
    "edge_collection": "address_sameAs",
})
results = pipeline.run()
print(results["edges_created"], results["cluster_count"])
```

---

## Checking the Result

Compare candidate pairs, matches and clusters with your baseline. Scores can differ
slightly even with the same weights, because text is Unicode-normalised (NFKC) before
it is compared. If you have labeled pairs, `arango-er benchmark` compares blocking
strategies against them.

---

## Related Documentation

- [Quick Start](QUICK_START.md)
- [Custom Collections Guide](CUSTOM_COLLECTIONS_GUIDE.md)
- [API Reference](../api/API_REFERENCE.md)
- [Advanced Modules Guide](ADVANCED_MODULES_GUIDE.md)
