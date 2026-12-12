# arango-entity-resolution

**An open-source accelerator for entity resolution on ArangoDB: it finds the
records that describe the same real-world entity and links them into one.**

## The problem

A knowledge graph gathers everything known about a customer, product or
supplier in one place. Duplicates split that knowledge across nodes, so every
question gets a partial answer. They come from combining
systems ("Acme Corp" in the CRM, "ACME CORPORATION INC" in billing), from one
system that holds the same customer twice, and, hardest to avoid, from extracting
graphs from text, where an LLM creates a new node for every spelling it reads. Teams
usually buy a product or service for this, or write their own rules.

## What it does

Five steps. The first cheaply discards almost every pair, so detailed comparison
runs only on what survives:

1. **Blocking** finds candidate pairs with full-text (BM25), exact-key or
   vector search.
2. **Scoring** compares candidates field by field, with weighted similarity or a
   Fellegi-Sunter model learned from the data without labels.
3. **Match edges** store each accepted pair as a graph edge.
4. **Clustering** groups connected records into entities.
5. **Golden records** merge each cluster into one record linked to its sources.

An optional step sends uncertain pairs to an LLM.

## Why on ArangoDB

ArangoDB is a multi-model graph database: JSON documents, graph edges, and
full-text, vector and geospatial indexes on the same collections, all queried
with AQL. Records, indexes, match edges and golden records live in one database
instead of four (a document store, a search engine, a vector database
and a graph database).

## How you use it

- From the command line, `arango-er run --config er_config.yaml`.
- From Python, `ConfigurableERPipeline`, or `IncrementalResolver` for one record
  at a time.
- From an agent, `arango-er-mcp` serves 17 MCP tools, including `resolve_entity`
  and `resolve_and_commit`.
- For people, the Workbench (`arango-er ui`) shows uncertain pairs with the
  LLM's reasoning, draws clusters as graphs for splitting wrong merges, and
  traces each golden-record field to its source.

## Used by

A data fabric resolving incoming records against canonical entities; a
customer-context graph linking Slack and document mentions to CRM accounts; a
chip-design knowledge graph linking LLM-extracted entities to code; and a
fraud-analytics project deduplicating people.

## Where it stands

Without labeled training data, pairwise F1 is 0.937 on DBLP-ACM citations and 0.541 on Abt-Buy
product listings, where learned matchers do better. The best threshold ranges
from 0.34 to 0.77 across four public datasets, so tune it on your data.
Blocking 66,879 records takes about 17 minutes on a laptop; 100M-record scale is
not yet shown.

## Try it

```bash
pip install "arango-entity-resolution[ui]"
arango-er demo --open
```

The demo loads invented company records into a local Docker ArangoDB, resolves
them and opens the Workbench.

github.com/arango-solutions-org/arango-entity-resolution
