# Custom Collections Guide

How to resolve your own collections: find out what is in them, choose fields,
create the ArangoSearch view that BM25 blocking needs, and run a pipeline.

Nothing has to be installed in the database. Earlier versions used a Foxx service
with `/entity-resolution/setup/...` endpoints. That service is gone, and
everything below uses the Python library and the `arango-er` command.

The examples assume a python-arango database handle:

```python
from arango import ArangoClient

db = ArangoClient(hosts="http://localhost:8529").db(
    "your_database", username="root", password="..."
)
```

---

## 1. Profile the Collection

The pipeline reads whatever fields your records have, so there is no schema to
register. Start by looking at them:

```bash
arango-er profile --collection accounts
arango-er profile --collection accounts --emit-config
```

The first command reports each field's semantic type, completeness and
cardinality. The second suggests a `similarity:` section to start from.

## 2. Choose Blocking Fields

Blocking decides which pairs are compared at all, so a pair it misses is never
found.

| Your data | Strategy | What to set |
|-----------|----------|-------------|
| A reliable key, such as phone, email, or city and state | `exact` | `fields`: a pair must agree on all of them |
| Names or addresses spelled differently | `bm25` | `search_field`, and a view (step 3) |
| Text with similar meaning but different words | `vector` | an embedding field: see [Vector Search Setup](../../config/vector_search_setup.md) |

If the key you need is not stored, derive it: see the
[Computed Fields Guide](COMPUTED_FIELDS_GUIDE.md).

## 3. Create a View for BM25 Blocking

Skip this step for `exact` blocking. BM25 blocking searches an ArangoSearch view.
The pipeline looks for one named `<collection_name>_search` and does not create it.

```python
collection = "accounts"

db.create_arangosearch_view(
    name=f"{collection}_search",
    properties={
        "links": {
            collection: {
                "fields": {
                    "account_name": {"analyzers": ["text_en"]},
                    # the optional blocking_field is compared as a stored value,
                    # so it does not need to be in the view
                }
            }
        }
    },
)
```

The analyzer must be `text_en`, which is what BM25 blocking searches with. A large
collection takes a while to index, and the view returns fewer matches until it
finishes.

## 4. Run the Pipeline

```yaml
entity_resolution:
  entity_type: company
  collection_name: accounts

  blocking:
    strategy: bm25
    search_field: account_name
    blocking_field: state        # optional: candidates must have the same state

  similarity:
    algorithm: jaro_winkler
    threshold: 0.80
    field_weights:
      account_name: 0.6
      website: 0.2
      phone: 0.2
    transformers:
      account_name: [company_suffix]
      phone: [digits_only]

  clustering:
    store_results: true
```

```bash
arango-er run --config accounts.yaml
arango-er clusters --collection accounts
```

Edges are stored in `accounts_similarity_edges` and clusters in `accounts_clusters`:
the source collection's name with a suffix. `arango-er status`, `arango-er clusters`,
the Workbench and the MCP tools look there. You can set `edge_collection` and
`cluster_collection` to other names, but those tools will not find the results by
themselves. If a run says that results are still in `similarTo` or
`entity_clusters`, see
[Results from 3.16 and earlier](MIGRATION_GUIDE_V3.md#results-from-316-and-earlier).

---

## Several Collections

Give each collection its own configuration. Its edges and clusters get collections
of their own by default.

To link records *between* two collections, such as CRM accounts and billing
customers, use `CrossCollectionMatchingService`, or the
`resolve_entity_cross_collection` MCP tool. See
[`cross_collection_matching_examples.py`](../../examples/cross_collection_matching_examples.py).

To resolve one slice of a collection that holds several, set `scope`: see
[Resolving one scope of a shared collection](../../README.md#resolving-one-scope-of-a-shared-collection).

---

## Troubleshooting

### Blocking returns no candidates

1. **Field names.** They are case-sensitive and must match the stored attributes.
   `arango-er profile --collection <name>` lists them.
2. **The view (BM25).** Check that it exists, has the name the pipeline expects, and
   indexes `search_field` with `text_en`:

   ```python
   print([v["name"] for v in db.views()])
   print(db.view("accounts_search")["links"])
   ```

3. **Block sizes (exact).** Blocks larger than `max_block_size` (100 by default) are
   skipped, so a field with few distinct values can lose every pair. Add a second
   field, or raise the limit.
4. **Filters.** `blocking.filters` applies to both records of every pair.

### Candidates, but no matches

Lower `similarity.threshold`, or set `similarity.auto_threshold: true`. The best
threshold varies a lot between datasets: see
[Threshold selection](../BENCHMARKS.md#threshold-selection).

### "Config keys that nothing reads were ignored"

A key is misspelled or in the wrong section. The warning names the closest key the
loader knows.

---

## Next Steps

- [Performance Guide](PERFORMANCE_GUIDE.md): choosing strategies and backends
- [Advanced Modules Guide](ADVANCED_MODULES_GUIDE.md): addresses, incremental
  resolution, GraphRAG
- [API Reference](../api/API_REFERENCE.md)
