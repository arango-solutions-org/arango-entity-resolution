# Your AI agent thinks Acme Corp and ACME Corporation are two different companies

*Why knowledge graphs and agents need entity resolution, and an open-source
accelerator for doing it on ArangoDB*

---

A knowledge graph is useful because it gathers everything known about a customer,
a product or a supplier in one place, connected to everything related to it. When
the same entity appears as two or three separate nodes, that knowledge is split
between them, and every question about the entity gets a partial answer.

Duplicates get into a knowledge graph from several directions. Combine
customer data from a CRM, a billing system and a support desk, and each system
brings its own ID and its own spelling of the same company, with nothing linking
the copies. A single source is rarely clean either. One CRM can hold the same
customer twice because two salespeople entered it, an import ran twice, or the
customer signed up again with a new email address. With no shared key, nothing in
the data says the rows are one company.

Duplication is hardest to avoid when the graph is extracted from unstructured
text. An LLM reading contracts, reports or emails creates a node for each name it
finds, and the same organization turns up as "Acme", "Acme Corp" and "ACME
Corporation Inc." across documents, sometimes within one. Unless those mentions
are resolved, each spelling becomes its own node, and the facts extracted from one
document never connect to the facts from another.

![Three sources of duplicates (several systems, one system with repeat entries, text extraction) produce three separate Acme nodes, each linked to part of what is known; after entity resolution, one Acme node holds all of it.](images/diagram-1-duplicates.png)
*Duplicates split what a graph knows about one company across several nodes.
Entity resolution brings it back to one.*

Everything that reads the graph inherits the problem. Reports count one customer
as several. A fraud check misses that three accounts belong to the same person.
An AI agent answers from whichever copy its retrieval step finds and never sees
the others.

Finding and linking those duplicates is called entity resolution. It also goes by
record linkage, matching or deduplication. Teams usually either buy a commercial
product or service for it, or write their own matching rules. I wrote
[arango-entity-resolution](https://github.com/arango-solutions-org/arango-entity-resolution)
(AER) as another option for data in ArangoDB: an open-source accelerator,
packaged as a Python library, that gives you a working pipeline, a review UI and
tools for AI agents to start from. This article walks through an example, how the
library works, and where it is still weak.

## What duplicate records look like

Here are five records from three systems. The company and the people are made up,
but CRM, billing and support exports look like this:

| Source | Name | Address | Contact |
|---|---|---|---|
| CRM | Acme Corp | 12 Harbor St, Portland OR | j.wu@acme.com |
| CRM | Acme Corporation | 12 Harbour Street, Portland, Oregon | |
| Billing | ACME CORPORATION INC | PO Box 4471, Portland OR | ap@acme.com |
| Support | Acme, Inc. | 12 Harbor St. Portland | Jenny Wu |
| Support | Acme Inc | 880 Fifth Ave, Seattle WA | |

The first four are the same customer. The fifth might be a Seattle office of the
same company or a different firm with a similar name. Nothing in the record tells
you which.

Suppose an agent is asked how many open tickets Acme has and whether it owes
money. It may find the tickets under "Acme, Inc." and never see the invoices under
"ACME CORPORATION INC". The model is doing its job; the data has five Acmes in it.
The records need to be linked before anyone asks the question.

## Why simple matching is not enough

Exact matching fails on every row. "Harbor" and "Harbour", "Corp" and
"Corporation", a PO box in billing and a street address everywhere else: these
are ordinary differences, and any one of them breaks an equality check.

Fuzzy matching copes with spelling differences, but comparing every record with
every other gets expensive fast, because the number of pairs grows with the
square of the data. DBLP-Scholar, a public benchmark, has 2,616 records on one
side and 64,263 on the other. That is 168 million possible pairs, nearly all of
them obviously different.

You also have to pick a score threshold, and no single value works everywhere. On
DBLP-ACM, a clean set of paper citations, a threshold of 0.8 gives an F1 score
(precision and recall combined, from 0 to 1) of 0.935, close to the best 0.937.
On Abt-Buy, a set of product listings, 0.8 gives 0.067 and the best threshold,
0.35, gives 0.541. Across four public datasets the best threshold
ranged from 0.34 to 0.77.

Matches also chain together. If A matches B and B matches C, all three are treated
as one entity even when A and C have little in common. That is how "Acme Corp"
gets linked to "ACME CORPORATION INC" through "Acme Corporation". It is also how
one bad match merges two different companies. So the output should be clusters
you can check as a whole, rather than a list of matching pairs.

## How the pipeline works

AER runs in five steps. The first is cheap and throws out almost every pair, so
the expensive comparisons only run on what is left.

![The pipeline from source records through blocking, scoring, match edges, clustering and golden records, with an optional LLM step for uncertain pairs. On DBLP-Scholar, 168 million possible pairs become 68,057 candidates after blocking.](images/diagram-2-pipeline.png)
*The pipeline on DBLP-Scholar: blocking cuts 168 million possible pairs to
68,057 candidates before any detailed scoring.*

Blocking picks the pairs worth comparing. For text, the default is BM25 full-text
search: each record looks up other records that share its less common words. Other options block on exact keys such as ZIP
code and city, embedding similarity, or identifiers shared in an existing graph. On DBLP-Scholar, BM25 blocking kept
99.6% of the true matches and dropped 99.96% of the 168 million pairs.

Scoring compares each remaining pair field by field. By default it takes a
weighted average of per-field similarities, and you choose the similarity function
and weight for each field. The other option is Fellegi-Sunter, a statistical model
that works out from the data how much agreement on each field should count, so a
shared rare surname counts for more than a shared "Smith". It needs no labeled
examples. In the benchmarks, weighted similarity did better on free text such as
product descriptions, and Fellegi-Sunter did better on structured records with
many fields. On FEBRL, a structured dataset of person records, Fellegi-Sunter
scores F1 0.995 at the default threshold, against 0.547 for weighted similarity.

Each pair scoring above the threshold becomes a match edge between the two
records.

Clustering groups the records into entities by finding connected components: sets
of records joined by a chain of match edges. Five backends do this, from plain
Python up to ArangoDB's Graph Analytics Engine for very large graphs, and `auto`
picks one by graph size.

The last step merges each cluster into a golden record. Where sources disagree on
a field, a source ranking decides which value wins, and every source record keeps
a link to its golden record.

An optional step sends pairs with borderline scores to an LLM for a match or
no-match answer. It goes through litellm, so any hosted or local model works. The
limits section below has the measurements.

## Why ArangoDB has an Unfair Advantage for Entity Resolution

ArangoDB is a multi-model graph database that stores JSON documents, connects them
with edges to form a graph, and keeps full-text (BM25), vector, and geospatial
indexes on the same collections, all queried with one language, AQL.

Entity resolution uses most of that. The source records are documents. Blocking
queries a full-text or vector index on the same collection. Match edges are graph
edges between those documents, and golden records are more documents linked back
to their sources. Otherwise you would typically need a document store, a search
engine, a vector database and a graph database, with records copied between them.
Here it all stays in one database.

![Left: a document store synced to a search engine, a vector database and a graph database. Right: one ArangoDB database holding the records, their full-text and vector indexes, the match edges and the golden records.](images/diagram-3-one-database.png)
*Records, indexes, match edges and golden records in one database, with nothing
copied between systems.*

One requirement: vector blocking needs ArangoDB 3.12 or later with a vector index,
and there is no fallback if the index is missing.

## Running it from the command line, Python or an agent

![The arango-er command line, the Python classes, an AI agent calling MCP tools through arango-er-mcp, and a reviewer in the Workbench all run the same resolution pipeline against ArangoDB. The Workbench also writes reviewers' decisions straight to the database.](images/diagram-4-ways-in.png)
*The command line, Python, an agent over MCP and the Workbench all run the same
pipeline. The Workbench also writes reviewers' decisions back to the database.*

On the command line, you describe the pipeline in a YAML file:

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
    backend: auto
    min_cluster_size: 2
    store_results: true
```

```bash
arango-er run --config er_config.yaml --host localhost --port 8529 -u root -p "$ARANGO_PASSWORD"
arango-er clusters --collection companies --limit 20
```

`arango-er profile --collection companies --emit-config` samples your data and
suggests a similarity configuration to start from.

In Python, the same configuration runs through `ConfigurableERPipeline`:

```python
from arango import ArangoClient
from entity_resolution import ConfigurableERPipeline, ERPipelineConfig

db = ArangoClient(hosts="http://localhost:8529").db(
    "_system", username="root", password="..."
)
config = ERPipelineConfig.from_yaml("er_config.yaml")
results = ConfigurableERPipeline(db=db, config=config).run()

print(results["blocking"]["candidate_pairs"])
print(results["clustering"]["clusters_found"])
```

For records that arrive one at a time, `IncrementalResolver` matches a single
record against what is already stored, without a batch run:

```python
from entity_resolution.core.incremental_resolver import IncrementalResolver

resolver = IncrementalResolver(
    db, "companies", fields=["name", "address"], confidence_threshold=0.9
)
for hit in resolver.resolve({"name": "Acme, Inc.", "address": "12 Harbor St. Portland"}):
    print(hit["_key"], hit["score"], hit["match"], hit["field_scores"])
```

For AI agents, `arango-er-mcp` runs the library as an MCP server with 17 tools,
over stdio or SSE. An agent can call `resolve_entity` to look up existing records
that match one it just extracted, `explain_match` to see the field-by-field scores
behind a match, or `resolve_and_commit` to add a record and re-cluster only the
part of the graph it affects. Other tools, such as `profile_fields` and
`recommend_resolution_strategy`, help it choose settings before running anything.

## Reviewing the results

Some decisions need a person. No score can tell you whether the Seattle "Acme Inc"
is a branch office or a different company. For those, the library includes a web
UI, the Workbench, started with `arango-er ui`.

The review queue shows each uncertain pair field by field, with its score and,
if an LLM judged it, the LLM's verdict and reasoning. The reviewer accepts or
overrules it.

![A pair in the Workbench review queue: Harbor Logistics Group and Harbor Freight Partners, both in Seattle, scored 0.80. The LLM answered no match and explains why; the reviewer decides.](images/workbench-review-pair.png)
*Two Seattle companies with similar names. The score alone would call them a
match; the LLM disagrees and says why.*

The clusters page draws each entity as a graph of its match edges, and a reviewer
can remove a record or split the cluster.

![Cluster detail in the Workbench: four Boston records, one for Bluefield Analytics Consulting and three for Bluefin Analytics, joined by match edges scored 0.87 to 0.96.](images/workbench-cluster-overmerged.png)
*A wrong merge from the demo data. Every edge scores between 0.87 and 0.96 and
the cluster's quality is 0.95, yet record 16 is a different company. This is the
kind of mistake a person has to catch.*

Each golden record shows which source each field came from, which rule chose it,
and where the sources disagreed.

![Golden record for Northgate Supply Co: each merged field with its value, the source record it came from, the survivorship rule, and a warning where the three sources disagreed.](images/workbench-golden-record.png)
*The golden record for one demo company, built from three source records.
Warning signs mark fields where the sources disagreed.*

Reviewers' decisions also tune the pipeline. Once they have corrected at least
20 scored errors, the review page can suggest which range of scores to send for
review, based only on their decisions. Before that, it says there is not enough
data yet.

## How other projects use it

Several projects on ArangoDB use the library instead of their own matching.

A data fabric checks each incoming record against a hub of canonical entities
before storing it. The library's resolver links the record to an entity,
abstains when the best candidate is too weak or too close to the runner-up, or
refuses a match into another customer's account, and gives a reason each time.

A customer-context graph matches companies and people mentioned in Slack threads
and documents to the CRM's account records. It uses `IncrementalResolver` with the
threshold raised from 0.8 to 0.93, because a wrong merge would put one account's
facts into another's golden record, and a missed link does less harm. It also adds
its own rule that no cluster may span two customer accounts.

A chip-design knowledge graph links entities that an LLM extracted from
specification documents to the hardware modules that implement them, using the
library's weighted field similarity (name weighted 0.7, description 0.3).

A fraud-analytics project calls the steps directly to deduplicate people.

## Limits

All the published numbers are unsupervised, meaning no labeled training pairs
were used. Pairwise F1 is 0.937 on DBLP-ACM and 0.840 on DBLP-Scholar (both
bibliographic), and 0.541 on Abt-Buy and 0.488 on Amazon-Google (both product
listings). For comparison, published figures for Ditto, a matcher built on a
fine-tuned language model, are around 0.91 and 0.75 on the two product datasets; I
did not rerun those. Noisy product text is where AER is weakest.

The LLM step helps on the pairs it sees, but only with a capable model. On 200
hard Amazon-Google pairs, the score threshold alone was right 56.5% of the time.
Gemini 3.8 Flash was right 81.0% of the time and Claude Opus 5 82.0%, at about
$0.002 and $0.011 per pair. A local llama3.1:8b scored 51.0%: it said "match" for
87% of the pairs when only 38% were matches. The good models gained mostly by
finding missed matches rather than by rejecting wrong ones. The default review
range (0.55 to 0.80) held only 8.5% of the errors on that dataset; 0.30 to 0.95
held 61%.

Thresholds still need care. The library can estimate one from the score
distribution, and on DBLP-ACM that got 97% of the best F1 with no labels. On both
product datasets the scores show no clear gap between matches and non-matches, so
it declines rather than guess. With a few hundred labeled
pairs, supervised threshold selection found the best threshold on every dataset
tested.

Scale is the biggest gap. Blocking 66,879 records takes about 17 minutes on a
laptop, compared with 7 seconds for 4,910. Splink on Spark and Senzing report
results at 100 million records and more, and AER has not shown anything close.
Incremental updates do not yet undo a merge when an updated record stops
matching.

Before relying on it, label a few hundred pairs from your own data and measure
it there.

## Try the demo

The fastest way to see the whole thing, including the Workbench, is the demo:

```bash
pip install "arango-entity-resolution[ui]"
arango-er demo --open
```

It starts ArangoDB in Docker (reachable only from your machine), loads 44 made-up
company records from a CRM, a billing system and web sign-ups, each writing names
its own way, resolves them and opens the Workbench. The data also includes look-alikes, such as Bluefin Analytics and Bluefield
Analytics Consulting, two different Boston firms in the same ZIP code. They score
as a match and end up in one cluster, so there are wrong merges to find and split.

If Ollama is running, a local model checks the borderline pairs and nothing leaves
your machine. As the numbers above suggest, it accepts too many matches: in one
run, llama3.1:8b raised the match count from 33 to 43. Use `--llm none` to
skip that step, or `--host` and `--port` to use your own ArangoDB server.

To try the agent tools instead, install the `[mcp]` extra and run
`arango-er-mcp --demo`, which loads sample data and serves the tools to Claude
Desktop. The code, benchmark scripts and full results are on
[GitHub](https://github.com/arango-solutions-org/arango-entity-resolution), and the
package is on [PyPI](https://pypi.org/project/arango-entity-resolution/).
