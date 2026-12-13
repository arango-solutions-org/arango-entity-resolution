# Diagrams

Four diagrams for the article; the one-pager can reuse Diagram 2. Each comes as
Mermaid source plus a description of what it has to show, so it can be rebuilt
in any tool.

Rendered PNGs are in `images/diagram-*.png` (Mermaid 11, `neutral` theme, 17px
Helvetica, rendered at 2x). Re-render them after editing a source here.

None of the existing `docs/diagrams/*.mermaid` files were reused. They show
current and retired components together (Foxx services, a demo layer), run to
20–40 boxes each, and `arango-multimodel.mermaid` labels BM25 "400x faster than
Levenshtein", a claim that belonged to the phrase-match defect described in
`docs/BENCHMARKS.md`.

## Diagram 1: How duplicates split what a graph knows

**Must show:** three panels, left to right. Left, the three ways duplicates
arrive: several source systems, one system with repeat entries, and entities an
LLM extracted from text. Middle, the graph before resolution: three unlinked
Acme nodes, each holding part of what is known (support tickets on one, an
overdue invoice on another, a contract on the third). Right, the graph after
entity resolution: one Acme node holding all three. The point is the opening
paragraph's: a duplicate splits what is known about an entity, so every question
gets a partial answer, and resolution puts it back together. No counts or
figures on the diagram.

```mermaid
%%{init: {"flowchart": {"rankSpacing": 28, "nodeSpacing": 30}}}%%
graph TB
  subgraph In["Where duplicates come from"]
    direction TB
    M["Several systems"]
    S["One system, entered twice"]
    T["Text extraction"]
  end
  subgraph Before["Before: three Acme nodes, each knowing part of the story"]
    direction TB
    A1["Acme, Inc."] --- F1["tickets"]
    A2["ACME CORP INC"] --- F2["invoice"]
    A3["Acme"] --- F3["contract"]
  end
  subgraph After["After: one entity that knows all of it"]
    direction TB
    E(("Acme")) --- G1["tickets"]
    E --- G2["invoice"]
    E --- G3["contract"]
  end
  In --> Before
  Before ==>|"entity resolution"| After
```

## Diagram 2: The pipeline and how many pairs survive each step

**Must show:** the five steps in two rows (finding and scoring pairs, then building entities), with the edge labels naming what
flows between them, and a count under each step showing the narrowing. The
counts are DBLP-Scholar's: 168M possible pairs, 68,057 candidates after blocking
(`docs/BENCHMARKS.md:25`). Leave the later counts out rather than invent them,
or take them from a real run.

```mermaid
graph TB
  subgraph R1["Find and score candidate pairs"]
    direction LR
    S[("Source records<br/>168M possible pairs")] --> B["Blocking<br/>68,057 candidates"] --> SC["Scoring"] -.->|"uncertain pairs"| L["LLM verdict<br/>(optional)"]
  end
  subgraph R2["Build entities"]
    direction LR
    E["Match edges"] --> C["Clustering"] --> G["Golden records"]
  end
  R1 ==>|"matches"| R2
```

## Diagram 3: One database instead of four

**Must show:** two panels. Left, the usual stack: a document or relational store,
a search engine, a vector database and a graph database, with sync jobs copying
records between them. Right, one ArangoDB database holding the record collection, a search view
and vector index over that collection, the match-edge collection and the golden
records, each labeled with the pipeline step that uses it. Keep product
names off the left panel unless the author wants them.

```mermaid
graph LR
  subgraph Usual["Usual approach: four systems"]
    direction TB
    D1[("Document or<br/>relational store")]
    S1[("Search engine")]
    V1[("Vector database")]
    G1[("Graph database")]
    D1 -.->|sync| S1
    D1 -.->|sync| V1
    D1 -.->|sync| G1
  end
  subgraph Arango["With ArangoDB: one database"]
    direction TB
    REC[("Records<br/>JSON documents")]
    IDX["Full-text and vector indexes<br/>queried by blocking"]
    EDG[("Match edges<br/>written by scoring,<br/>walked by clustering")]
    GOLD[("Golden records<br/>linked to their sources")]
    REC --- IDX
    REC --- EDG
    EDG --- GOLD
  end
  Usual ~~~ Arango
```

## Diagram 4: Four ways in

**Must show:** a person at a terminal (CLI with YAML), a Python application, an
AI agent over MCP and a person in the Workbench, all calling the same pipeline,
which reads and writes one ArangoDB database. Name two or three MCP tools on the
agent's arrow so a reader sees what an agent can actually ask. The Workbench also
writes reviewers' decisions (verdicts, merges, splits, golden-record edits)
straight to the database.

```mermaid
graph LR
  CLI["arango-er run<br/>(YAML config)"] --> P[Resolution pipeline]
  PY["Python<br/>ConfigurableERPipeline<br/>IncrementalResolver"] --> P
  AG["AI agent"] -->|"MCP: resolve_entity,<br/>explain_match, resolve_and_commit"| M[arango-er-mcp] --> P
  RV["Reviewer"] --> UI["Workbench<br/>(arango-er ui)"] -->|run| P
  P <--> DB[(ArangoDB)]
  UI <-->|"review, merge, split,<br/>edit golden records"| DB
```
