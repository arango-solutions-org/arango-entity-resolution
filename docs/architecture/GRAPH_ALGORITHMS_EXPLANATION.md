# Graph Algorithms in Entity Resolution: Idempotent Edges and WCC Clustering

## Overview

This document explains why our entity resolution system uses graph-based algorithms and how they solve fundamental challenges in record linkage and deduplication.

## The Entity Resolution Challenge

Entity resolution is fundamentally a **connectivity problem**. When we determine that two records are similar (e.g., "John Smith" and "Jon Smith"), we're not just making a binary decision - we're establishing a **relationship** that has broader implications for the entire dataset.

### The Transitive Relationship Problem

Consider this real-world scenario:
- **Record A**: "John Smith, 123 Main St"
- **Record B**: "Jon Smith, 123 Main Street" 
- **Record C**: "J. Smith, 123 Main St"

Traditional pairwise matching might find:
- A <-> B (similar names, same address) -> Score: 0.85
- A <-> C (similar names, same address) -> Score: 0.75
- B <-> C (different name format) -> Score: 0.65

If our threshold is 0.7, traditional approaches would miss the B <-> C connection, resulting in two separate clusters: {A, B} and {A, C}, which doesn't make sense since A appears in both.

## The Graph Solution

### Why Graphs?

**Graph-based entity resolution** treats similarity relationships as edges in a graph, where:
- **Vertices** = Individual records
- **Edges** = Similarity relationships above threshold
- **Connected Components** = Entity clusters

This approach handles **transitive closure**: If A connects to B, and A connects to C, then A, B, and C should all be in the same entity cluster, even if B and C don't directly match well.

## Writing Edges So a Rerun Is Safe

If every run inserted new edges, a second run would duplicate the first, and a run
that failed halfway could not simply be repeated.

`SimilarityEdgeService` avoids both by deriving each edge's `_key` from the two
records it joins. The same pair always produces the same key, so the write either
creates the edge or meets the one already there:

| Setting | What happens to an existing edge |
|---------|----------------------------------|
| `update_existing=False` (the service's default) | Kept as first written |
| `update_existing=True` (what the pipeline uses) | Score and metadata are refreshed; a steward's verdict on the edge is kept |

An edge holds `_from`, `_to`, `similarity` and the run's metadata. Scores are
replaced, never averaged: an average of two algorithms' scores would mean neither.

## Weakly Connected Components (WCC) Clustering

### The Algorithm

A weakly connected component is a set of records joined, directly or through others,
by similarity edges. `WCCClusteringService` finds them, with a choice of backend:

- `python_union_find`, `python_sparse` and `python_dfs` fetch the edges and work in Python
- `aql_graph` traverses the graph inside ArangoDB
- `gae_wcc` uses the Graph Analytics Engine

All give the same clusters. The threshold is applied earlier: only pairs that score
at or above it become edges. See
[Clustering Backend Selection](../guides/PERFORMANCE_GUIDE.md#clustering-backend-selection).

### Real-World Example

Consider these similarity relationships:
- Record A <-> Record B: 0.85 similarity
- Record A <-> Record C: 0.75 similarity 
- Record D <-> Record E: 0.90 similarity
- Record B <-> Record F: 0.80 similarity

With threshold 0.7, WCC creates:
- **Cluster 1**: [A, B, C, F] - all connected through A and B
- **Cluster 2**: [D, E] - connected directly

### Why WCC vs Simple Clustering?

#### 1. **Transitive Closure**
- If A -> B and B -> C, then A, B, C are in same cluster
- Even if A <-> C similarity is below threshold individually
- Handles **chain connections**: A->B->C->D

#### 2. **Complex Relationship Patterns**
- **Star patterns**: A connects to B, C, D, E (A is the "hub")
- **Dense clusters**: Everyone connected to everyone 
- **Bridge connections**: Records that link separate groups

### The Weakness: One Wrong Edge

Transitive closure also spreads mistakes. A single false match between two otherwise
separate groups merges them into one cluster. So each stored cluster carries signals
that show how well it holds together:

| Field | Meaning |
|-------|---------|
| `size`, `edge_count` | Records and edges in the cluster |
| `average_similarity`, `min_similarity`, `max_similarity` | Scores of its edges |
| `density` | Edges present, divided by edges possible |
| `quality_score` | 0.4 × density + 0.6 × average similarity |

`arango-er repair-clusters` flags clusters with low coherence, and can split those
held together by a single bridge.

## Data Flow

```
Candidate pairs -> Scores -> Edges at or above the threshold -> WCC -> Clusters with quality signals
```

## Use Cases and Examples

### E-commerce Customer Deduplication
```
Customer A: "John Doe, john.doe@email.com, 555-1234"
Customer B: "J. Doe, john.doe@gmail.com, 555-1234" 
Customer C: "John D., jdoe@email.com, 555-1234"
```
-> WCC clusters all three despite different email formats

### Healthcare Patient Matching
```
Patient A: "Smith, Mary, DOB: 1985-01-15, SSN: ***-**-1234"
Patient B: "Mary Smith, DOB: 01/15/1985, Insurance: ABC123"
Patient C: "M. Smith, DOB: 1/15/85, Phone: 555-9876"
```
-> WCC connects through partial information overlap

### Business Entity Resolution
```
Company A: "ABC Corp, 123 Business St, New York"
Company B: "ABC Corporation, 123 Business Street, NY"
Company C: "ABC Co., Tax ID: 12-3456789"
```
-> WCC handles name variations and incomplete data

WCC is only as good as the edges it is given. The [benchmarks](../BENCHMARKS.md)
measure the matching that produces them.
