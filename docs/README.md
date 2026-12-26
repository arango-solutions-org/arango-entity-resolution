# Documentation Index

**Current Version:** 3.15.10 ([changelog](../CHANGELOG.md))

## Start Here

- [README](../README.md) - what the library does, installation and a five-minute example
- [Quick Start](guides/QUICK_START.md) - run a pipeline from the command line
- [Demo and sample data](development/AVAILABLE_DATASETS.md) - what `arango-er demo` loads, and the datasets the tests and benchmarks use

## Guides

- [Custom Collections](guides/CUSTOM_COLLECTIONS_GUIDE.md) - resolve your own data
- [Computed Fields](guides/COMPUTED_FIELDS_GUIDE.md) - derive a blocking key with AQL
- [Platform Setup](guides/PLATFORM_SETUP.md) - generate embeddings on a CPU, Apple Silicon, NVIDIA or ONNX Runtime
- [Vector Search Setup](../config/vector_search_setup.md) - vector index and vector blocking
- [Performance](guides/PERFORMANCE_GUIDE.md) - choose strategies and backends
- [Provider Matrix](guides/PROVIDER_MATRIX.md) - embedding runtimes, LLM providers and clustering backends
- [ONNX Runtime Provider Compatibility](guides/PROVIDER_COMPATIBILITY_MATRIX.md) - providers, selection and fallback
- [Advanced Modules](guides/ADVANCED_MODULES_GUIDE.md) - orchestration, addresses, geospatial, GraphRAG, incremental resolution, feedback and ETL
- [Enrichments](enrichments.md) - type constraints, context, acronyms and relationship provenance
- [Migrating to v3](guides/MIGRATION_GUIDE_V3.md) - from v1.x, v2.x or your own scripts
- [MCP Options Migration](development/MCP_OPTIONS_MIGRATION_GUIDE.md) - from top-level MCP arguments to `options`

## Reference

- [API Reference](api/API_REFERENCE.md) - CLI, MCP and Python
- [Example configuration](../config/er_config.example.yaml) - a pipeline file to copy and adapt
- [Examples](../examples/) - runnable scripts
- [Security](../SECURITY.md) - credentials, Workbench and MCP authentication, reporting a vulnerability

## Architecture

- [System Design](architecture/DESIGN.md) - the current architecture in brief, then the original design
- [Diagrams](diagrams/README.md)
- [Graph Algorithms](architecture/GRAPH_ALGORITHMS_EXPLANATION.md) - why matches become a graph, and how it is clustered
- [Web UI Design](architecture/ENTITY_RESOLUTION_UI.md)
- [GAE Clustering](development/GAE_ENHANCEMENT_PATH.md)
- [Tuple Embedding Serialization](development/TUPLE_EMBEDDING_SERIALIZATION.md)
- [Centralized ER Service](architecture/CENTRALIZED_ER_SERVICE.md) - a proposal, not built

## Status and Evidence

- [PRD](PRD.md) - requirements and roadmap
- [Benchmarks](BENCHMARKS.md) - measured quality and speed, and how to reproduce them
- [Project Health Scorecard](PROJECT_HEALTH_SCORECARD.md)
- [SOTA and Competitive Scorecard](SOTA_COMPETITIVE_SCORECARD.md)
- [Enrichment validation](validation/README.md)
- [Research notes](../research/README.md) and [bibliography](../research/bibliography.md)

## Development

- [Contributing](../CONTRIBUTING.md)
- [Testing](TESTING.md) and the [test database](../config/test-database.md)
- [Git Hooks](development/GIT_HOOKS.md)
- [Release Checklist](development/RELEASE_CHECKLIST.md)
- [Blocking Benchmarks](development/BLOCKING_BENCHMARKS.md)
- [Runtime Health CI Runbook](development/RUNTIME_HEALTH_CI_RUNBOOK.md)
- [Provider Rollout Runbook](development/PROVIDER_ROLLOUT_RUNBOOK.md)

## Historical Documents

Plans, reviews and test reports from earlier versions are kept for reference and not
updated. They are in [`archive/`](archive/) and [`testing/`](testing/README.md), or, in
other folders, open with a "Historical document" note. The main ones are:

- [Project Evolution](development/PROJECT_EVOLUTION.md)
- [Release brief for 3.3 to 3.5](development/NEXT_RELEASE_IMPLEMENTATION_BRIEF.md)
- [June 2026 review](PROJECT_REVIEW_2026-06.md) and its [implementation plan](IMPLEMENTATION_PLAN_2026-06.md)
