"""
Command Line Interface for ArangoDB Entity Resolution.
"""

from __future__ import annotations

import click
import json
import os
import sys
from typing import Any, Callable, Dict

from arango import ArangoClient

from .core.configurable_pipeline import ConfigurableERPipeline
from .mcp.tools.cluster import run_get_clusters
from .mcp.tools.pipeline import run_pipeline_status
from .utils.result_collections import resolve_result_collections
from .services.ab_evaluation_runner import run_blocking_benchmark
from .services.cluster_export_service import ClusterExportService
from .services.embedding_service import EmbeddingService
from .utils.config import DatabaseConfig
from .utils.constants import get_version_string
from .utils.connection_env import with_port
from .utils.database import get_connection_args, get_database

@click.group()
@click.version_option(version=get_version_string())
def main():
    """ArangoDB Entity Resolution CLI."""
    pass


def connection_options(func: Callable[..., Any]) -> Callable[..., Any]:
    """Shared database connection options for CLI commands."""
    options = [
        click.option("--password", "-p", help="Password."),
        click.option("--username", "-u", help="Username."),
        click.option("--port", type=int, help="ArangoDB port."),
        click.option("--host", help="ArangoDB host."),
        click.option("--database", "-d", help="Database name (overrides config)."),
    ]
    for option in options:
        func = option(func)
    return func


def _resolve_connection_args(
    database: str | None,
    host: str | None,
    port: int | None,
    username: str | None,
    password: str | None,
) -> Dict[str, Any]:
    """Merge CLI overrides onto configured connection defaults."""
    try:
        args = get_connection_args()
    except Exception:
        defaults = DatabaseConfig()
        args = {
            "host": defaults.host,
            "port": defaults.port,
            "username": defaults.username,
            "password": defaults.password,
            "database": defaults.database,
        }
    if database is not None:
        args["database"] = database
    if host is not None:
        args["host"] = host
    if port is not None:
        args["port"] = port
        args["host"] = with_port(args["host"], port)
    if username is not None:
        args["username"] = username
    if password is not None:
        args["password"] = password
    return args


def _get_db_from_options(
    database: str | None,
    host: str | None,
    port: int | None,
    username: str | None,
    password: str | None,
):
    """Connect using config defaults unless CLI overrides require a direct client.

    An unreachable server is reported at once (``check_reachable``), not after
    python-arango's retries, which took about 18 seconds.
    """
    from entity_resolution.mcp.connection import check_reachable, get_arango_hosts

    args = _resolve_connection_args(database, host, port, username, password)
    if host is None and port is None and username is None and password is None:
        check_reachable(get_arango_hosts(args["host"], args["port"]))
        return get_database(args["database"])

    hosts = get_arango_hosts(args["host"], args["port"])
    check_reachable(hosts)
    client = ArangoClient(hosts=hosts)
    db = client.db(args["database"], username=args["username"], password=args["password"])
    db.properties()
    return db


def _emit_json(payload: Any) -> None:
    """Write JSON to stdout with stable formatting."""
    click.echo(json.dumps(payload, indent=2))


@main.command()
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@connection_options
def run(config, database, host, port, username, password):
    """Run an entity resolution pipeline from a configuration file."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        # Initialize and run pipeline
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        results = pipeline.run()
        
        click.echo(click.style("\nPipeline execution successful!", fg="green", bold=True))
        _emit_json(results)
        
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command()
@click.option("--collection", required=True, help="Source collection name.")
@click.option("--edge-collection", help="Similarity edge collection override.")
@click.option(
    "--include-runtime-health",
    is_flag=True,
    help="Include embedding runtime diagnostics (requires --config).",
)
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True),
    help="Pipeline YAML/JSON config used for runtime diagnostics.",
)
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional startup-mode override for runtime diagnostics.",
)
@connection_options
def status(
    collection,
    edge_collection,
    include_runtime_health,
    config_path,
    startup_mode,
    database,
    host,
    port,
    username,
    password,
):
    """Show pipeline status for a collection."""
    try:
        conn = _resolve_connection_args(database, host, port, username, password)
        result = run_pipeline_status(
            **conn,
            collection=collection,
            edge_collection=edge_collection,
        )
        if include_runtime_health:
            if not config_path:
                raise click.ClickException(
                    "--include-runtime-health requires --config <path>"
                )
            db = _get_db_from_options(database, host, port, username, password)
            pipeline = ConfigurableERPipeline(db=db, config_path=config_path)
            result["runtime_health"] = pipeline.get_embedding_runtime_health(
                startup_mode=startup_mode
            )
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command()
@click.option("--collection", required=True, help="Source collection name.")
@click.option("--limit", type=int, default=50, show_default=True, help="Maximum clusters to return.")
@click.option("--min-size", type=int, default=2, show_default=True, help="Minimum cluster size.")
@connection_options
def clusters(collection, limit, min_size, database, host, port, username, password):
    """List stored clusters and quality signals."""
    try:
        conn = _resolve_connection_args(database, host, port, username, password)
        result = run_get_clusters(
            **conn,
            collection=collection,
            limit=limit,
            min_size=min_size,
        )
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command()
@click.option("--collection", required=True, help="Source collection name.")
@click.option("--cluster-collection", help="Stored cluster collection override.")
@click.option("--edge-collection", help="Similarity edge collection override.")
@click.option("--output-dir", required=True, type=click.Path(file_okay=False), help="Directory for JSON/CSV export artifacts.")
@click.option("--filename-prefix", default="cluster_export", show_default=True, help="Filename prefix for exported artifacts.")
@click.option("--limit", type=int, help="Optional maximum number of clusters to export.")
@connection_options
def export(
    collection,
    cluster_collection,
    edge_collection,
    output_dir,
    filename_prefix,
    limit,
    database,
    host,
    port,
    username,
    password,
):
    """Export cluster results to JSON and CSV."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        service = ClusterExportService(
            db=db,
            source_collection=collection,
            edge_collection=edge_collection,
            cluster_collection=cluster_collection,
        )
        exported = service.export(
            output_dir=output_dir,
            filename_prefix=filename_prefix,
            limit=limit,
        )
        click.echo(click.style("\nExport complete!", fg="green", bold=True))
        _emit_json(
            {
                "collection": collection,
                "cluster_collection": service.cluster_collection,
                "output_files": {
                    "json": exported["json"],
                    "csv": exported["csv"],
                },
                "clusters_exported": exported["clusters_exported"],
            }
        )
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command()
@click.option("--collection", required=True, help="Source collection name.")
@click.option("--ground-truth", "ground_truth", required=True, type=click.Path(exists=True), help="Ground-truth pairs file (.json or .csv).")
@click.option("--baseline-field", "baseline_fields", multiple=True, required=True, help="Exact blocking field(s) for the baseline strategy.")
@click.option("--search-view", required=True, help="ArangoSearch view name for BM25 comparison.")
@click.option("--search-field", required=True, help="Field searched by the BM25 strategy.")
@click.option("--blocking-field", help="Optional field used to constrain BM25 comparisons.")
@click.option("--output-dir", required=True, type=click.Path(file_okay=False), help="Directory for benchmark artifacts.")
@click.option("--filename-prefix", default="blocking_benchmark", show_default=True, help="Filename prefix for benchmark artifacts.")
@click.option("--baseline-max-block-size", type=int, default=100, show_default=True, help="Maximum exact-block size.")
@click.option("--hybrid-bm25-threshold", type=float, default=2.0, show_default=True, help="Minimum BM25 score for the comparison strategy.")
@click.option("--hybrid-limit-per-entity", type=int, default=20, show_default=True, help="Maximum BM25 candidates per source record.")
@connection_options
def benchmark(
    collection,
    ground_truth,
    baseline_fields,
    search_view,
    search_field,
    blocking_field,
    output_dir,
    filename_prefix,
    baseline_max_block_size,
    hybrid_bm25_threshold,
    hybrid_limit_per_entity,
    database,
    host,
    port,
    username,
    password,
):
    """Run the supported exact-vs-BM25 blocking benchmark workflow."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        results = run_blocking_benchmark(
            db=db,
            collection_name=collection,
            ground_truth_path=ground_truth,
            baseline_fields=baseline_fields,
            search_view=search_view,
            search_field=search_field,
            blocking_field=blocking_field,
            output_dir=output_dir,
            filename_prefix=filename_prefix,
            baseline_max_block_size=baseline_max_block_size,
            hybrid_bm25_threshold=hybrid_bm25_threshold,
            hybrid_limit_per_entity=hybrid_limit_per_entity,
        )
        click.echo(click.style("\nBenchmark complete!", fg="green", bold=True))
        _emit_json(results)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)

@main.command()
@click.option("--input", "-i", "input_path", required=True, type=click.Path(exists=True), help="Input TSV/CSV file.")
@click.option("--config", "-c", "config_path", type=click.Path(exists=True), help="YAML/JSON config with etl.canonical section.")
@click.option("--output-dir", "-o", required=True, type=click.Path(file_okay=False), help="Directory for output JSONL files.")
@click.option("--header", type=click.Path(exists=True), help="Separate header file (TSV/CSV).")
@click.option("--delimiter", default="\t", show_default=True, help="Column delimiter.")
@click.option("--hub-threshold", type=int, default=50, show_default=True, help="In-degree threshold for hub classification.")
@click.option("--from-collection", default="regs", show_default=True, help="Source vertex collection name.")
@click.option("--to-collection", default="canonical_addresses", show_default=True, help="Target canonical node collection name.")
def canonicalize(input_path, config_path, output_dir, header, delimiter, hub_threshold, from_collection, to_collection):
    """Canonicalize addresses at ETL time (pre-load deduplication)."""
    from pathlib import Path
    from .etl import CanonicalResolver, AddressNormalizer
    from .config.er_config import CanonicalETLConfig, ERPipelineConfig

    try:
        etl_cfg = None
        if config_path:
            suffix = Path(config_path).suffix.lower()
            if suffix in (".yaml", ".yml"):
                pipeline_cfg = ERPipelineConfig.from_yaml(config_path)
            else:
                pipeline_cfg = ERPipelineConfig.from_json(config_path)
            etl_cfg = pipeline_cfg.canonical_etl

        if etl_cfg is not None:
            resolver = CanonicalResolver(
                normalizer=AddressNormalizer(locale=etl_cfg.locale),
                signature_fields=etl_cfg.signature_fields,
                field_mapping=etl_cfg.field_mapping,
                shard_key_field=etl_cfg.shard_key_field,
                shard_key_length=etl_cfg.shard_key_length,
                hub_threshold=etl_cfg.hub_threshold,
                hub_markers=etl_cfg.hub_markers,
                provenance=etl_cfg.provenance,
                max_variants=etl_cfg.max_variants,
            )
        else:
            resolver = CanonicalResolver(
                normalizer=AddressNormalizer(),
                hub_threshold=hub_threshold,
            )

        resolver.process_file(
            input_path,
            delimiter=delimiter,
            header_path=header,
        )

        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)

        nodes_written = resolver.write_nodes(str(out / "canonical_addresses.jsonl"))
        edges_written = resolver.write_edges(
            str(out / "hasAddress.jsonl"),
            from_collection=from_collection,
            to_collection=to_collection,
        )

        stats = resolver.stats
        stats["nodes_written"] = nodes_written
        stats["edges_written"] = edges_written

        click.echo(click.style("\nCanonicalization complete!", fg="green", bold=True))
        _emit_json(stats)

    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("estimate")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Pipeline YAML/JSON config.')
@click.option('--sample-size', type=int, default=100_000, show_default=True, help='Candidate pairs to sample for EM.')
@click.option('--max-iterations', type=int, default=50, show_default=True, help='Max EM iterations.')
@click.option('--no-term-frequencies', is_flag=True, help='Skip term-frequency table computation.')
@connection_options
def estimate(config, sample_size, max_iterations, no_term_frequencies, database, host, port, username, password):
    """Estimate Fellegi-Sunter m/u parameters via EM and persist them."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        sim_service = pipeline.build_similarity_service()
        attribute_fields = list(pipeline._effective_field_weights().keys())
        if not attribute_fields:
            raise click.ClickException("No similarity fields configured; cannot estimate parameters.")
        # Graph-context features (plan 3.1) join the EM comparison vector so FS
        # learns their m/u, but they are NOT document attributes, so term
        # frequencies are computed over the attribute fields only. The shared
        # estimator builder supplies that full vector and its configured
        # agreement thresholds.

        estimator = pipeline.build_model_parameter_estimator(sim_service)
        result = estimator.run(
            source_collection=pipeline.config.collection_name,
            sample_size=sample_size,
            with_term_frequencies=not no_term_frequencies,
            tf_fields=attribute_fields,
        )
        click.echo(click.style("\nParameter estimation complete!", fg="green", bold=True))
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("watch")
@click.option("--config", required=True, help="Path to the ER pipeline config (YAML/JSON).")
@click.option("--interval", type=float, default=5.0, show_default=True,
              help="Seconds between polls when looping.")
@click.option("--once", is_flag=True, help="Process the current backlog once and exit.")
@click.option("--batch", type=int, default=100, show_default=True,
              help="Max records to process per poll.")
@connection_options
def watch(config, interval, once, batch, database, host, port, username, password):
    """Incrementally resolve new/updated records into clusters (plan 3.3).

    Polls the source collection for records lacking an ``_er_resolved_at`` stamp
    and resolves each one — blocking, scoring, linking, and re-clustering only
    the affected component — honouring confirmed/suppressed edges.
    """
    import time as _time

    try:
        from entity_resolution.core.incremental_maintainer import IncrementalMaintainer

        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        pipeline.require_migrated_results()
        cfg = pipeline.config
        fields = list(pipeline._effective_field_weights().keys())
        if not fields:
            raise click.ClickException("No similarity fields configured; cannot resolve records.")

        maintainer = IncrementalMaintainer(
            db=db,
            collection=cfg.collection_name,
            fields=fields,
            edge_collection=cfg.edge_collection,
            cluster_collection=cfg.cluster_collection,
            confidence_threshold=cfg.similarity.threshold,
        )

        total = 0
        while True:
            keys = maintainer.pending_keys(limit=batch)
            for k in keys:
                try:
                    maintainer.resolve_and_commit(k)
                    total += 1
                except Exception as exc:  # keep the watcher alive on per-record errors
                    click.echo(click.style(f"  [warn] {k}: {exc}", fg="yellow"), err=True)
            if keys:
                click.echo(f"Resolved {len(keys)} record(s) (total {total}).")
            if once:
                break
            if not keys:
                _time.sleep(interval)
        click.echo(click.style(f"Done. Resolved {total} record(s).", fg="green"))
    except click.ClickException:
        raise
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("profile")
@click.option("--collection", required=True, help="Collection to profile.")
@click.option("--sample-size", type=int, default=1000, show_default=True, help="Documents to sample.")
@click.option("--emit-config", is_flag=True, help="Emit a generated similarity config instead of the raw profile.")
@connection_options
def profile(collection, sample_size, emit_config, database, host, port, username, password):
    """Profile a collection's fields and suggest comparators (plan 1.4)."""
    try:
        from entity_resolution.learning import FieldProfiler

        db = _get_db_from_options(database, host, port, username, password)
        profiler = FieldProfiler(db=db, collection=collection, sample_size=sample_size)
        prof = profiler.profile()
        if emit_config:
            _emit_json(profiler.emit_similarity_config(prof))
        else:
            _emit_json(prof)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("repair-clusters")
@click.option("--collection", required=True, help="Source (vertex) collection name.")
@click.option("--edge-collection", help="Similarity edge collection (default: <collection>_similarity_edges).")
@click.option("--cluster-collection", help="Cluster collection (default: <collection>_clusters).")
@click.option("--min-coherence", type=float, default=0.5, show_default=True, help="Mean intra-cluster score below which a cluster is flagged.")
@click.option("--auto-split/--queue-only", default=False, help="Auto-split safe bridges (else queue all flagged clusters).")
@connection_options
def repair_clusters(collection, edge_collection, cluster_collection, min_coherence, auto_split, database, host, port, username, password):
    """Flag low-coherence clusters and split bridge-joined ones (plan 1.3)."""
    try:
        from entity_resolution.services.cluster_repair_service import ClusterRepairService

        db = _get_db_from_options(database, host, port, username, password)
        edge_collection, cluster_collection = resolve_result_collections(
            db, collection, edge_collection, cluster_collection
        )
        service = ClusterRepairService(
            db=db,
            edge_collection=edge_collection,
            vertex_collection=collection,
            cluster_collection=cluster_collection,
            min_coherence=min_coherence,
        )
        result = service.repair(auto_split=auto_split)
        click.echo(click.style("\nCluster repair complete!", fg="green", bold=True))
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("migrate")
@click.option(
    "--status",
    "status_only",
    is_flag=True,
    help="Show current/pending schema version without applying anything.",
)
@click.option(
    "--target",
    type=int,
    default=None,
    help="Apply migrations only up to this version (default: latest).",
)
@connection_options
def migrate(status_only, target, database, host, port, username, password):
    """Apply pending ER schema migrations (or show status with --status)."""
    try:
        from entity_resolution.migrations import MigrationRunner

        db = _get_db_from_options(database, host, port, username, password)
        runner = MigrationRunner(db)
        if status_only:
            _emit_json(runner.status())
            return
        result = runner.migrate(target=target)
        click.echo(click.style("\nSchema migration complete!", fg="green", bold=True))
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("migrate-collections")
@click.option("--collection", "collections", multiple=True,
              help="Source collection to move (repeatable). Default: every one with results.")
@click.option("--apply", is_flag=True, help="Move the results. Without it, only report what would move.")
@connection_options
def migrate_collections(collections, apply, database, host, port, username, password):
    """Move results from similarTo and entity_clusters to each collection's own.

    Those two were the defaults for every collection through 3.16. The defaults are
    now <collection>_similarity_edges and <collection>_clusters. Stop pipelines and
    the Workbench first.
    """
    try:
        from entity_resolution.migrations import migrate_shared_collections

        db = _get_db_from_options(database, host, port, username, password)
        report = migrate_shared_collections(db, collections or None, apply=apply)
        _emit_json(report)
        if not apply:
            click.echo("Nothing was changed. Add --apply to move the results.", err=True)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("address-resolve")
@connection_options
@click.option("--collection", "-c", required=True, help="Address collection name.")
@click.option("--edge-collection", default="address_sameAs", help="Edge collection for matches.")
@click.option("--config", "config_path", type=click.Path(exists=True), help="YAML config file for field mapping.")
@click.option("--max-block-size", type=int, default=100, help="Max block size for blocking.")
@click.option("--cluster/--no-cluster", default=True, help="Run WCC clustering after edge creation.")
def address_resolve(collection, edge_collection, config_path, max_block_size, cluster, **conn_kwargs):
    """Run address entity resolution pipeline."""
    try:
        db = _get_db_from_options(**conn_kwargs)

        if config_path:
            from .core.address_pipeline import AddressERPipeline
            pipeline = AddressERPipeline.from_yaml(db, config_path)
        else:
            from .core.address_pipeline import AddressERPipeline
            config = {
                "collection": collection,
                "field_mapping": {
                    "street": "street",
                    "city": "city",
                    "state": "state",
                    "postal_code": "postal_code",
                },
                "edge_collection": edge_collection,
                "max_block_size": max_block_size,
                "cluster": cluster,
                "create_edges": True,
            }
            pipeline = AddressERPipeline(db, config)

        results = pipeline.run()
        click.echo(click.style("Address resolution complete!", fg="green", bold=True))
        _emit_json(results)

    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("onnx-export")
@click.argument("model_name")
@click.option("--output-dir", "-o", required=True, help="Directory to write the ONNX model and tokenizer.")
@click.option("--quantize/--no-quantize", default=False, help="Apply INT8 dynamic quantization.")
def onnx_export(model_name, output_dir, quantize):
    """Export a sentence-transformers model to ONNX format."""
    try:
        from .services.onnx_model_exporter import export_model

        click.echo(f"Exporting {model_name} to {output_dir} ...")
        result = export_model(model_name, output_dir, quantize=quantize)
        click.echo(click.style("Export complete!", fg="green", bold=True))
        _emit_json(result)
    except ImportError as e:
        click.echo(click.style(f"Missing dependency: {e}", fg="red"), err=True)
        click.echo("Install with: pip install optimum[onnxruntime] onnx", err=True)
        sys.exit(1)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("embedding-benchmark")
@connection_options
@click.option("--collection", "-c", required=True, help="Collection to embed.")
@click.option("--fields", required=True, help="Comma-separated fields to concatenate for embedding.")
@click.option("--model", default="all-MiniLM-L6-v2", help="Sentence-transformer model name.")
@click.option("--limit", type=int, default=100, help="Number of records to benchmark.")
@click.option("--batch-size", type=int, default=64, help="Batch size for embedding.")
def embedding_benchmark(collection, fields, model, limit, batch_size, **conn_kwargs):
    """Benchmark embedding generation speed."""
    import time as _time

    try:
        db = _get_db_from_options(**conn_kwargs)

        field_list = [f.strip() for f in fields.split(",")]
        cursor = db.aql.execute(
            "FOR doc IN @@col LIMIT @lim RETURN doc",
            bind_vars={"@col": collection, "lim": limit},
        )
        docs = list(cursor)
        if not docs:
            click.echo(click.style("No documents found.", fg="yellow"))
            return

        texts = [
            " ".join(str(doc.get(f, "")) for f in field_list).strip()
            for doc in docs
        ]
        texts = [t for t in texts if t]

        click.echo(f"Benchmarking {len(texts)} texts with {model} ...")

        svc = EmbeddingService(model_name=model, device="auto", batch_size=batch_size)
        encoder = svc.model  # loads on first access: keep that out of the timing

        start = _time.time()
        embeddings = encoder.encode(texts, batch_size=batch_size, show_progress_bar=False)
        elapsed = _time.time() - start

        result = {
            "model": model,
            "device": svc.device,
            "records": len(texts),
            "batch_size": batch_size,
            "embedding_dim": embeddings.shape[1] if hasattr(embeddings, "shape") else "?",
            "elapsed_seconds": round(elapsed, 3),
            "records_per_second": round(len(texts) / elapsed, 1),
        }
        click.echo(click.style("Benchmark complete!", fg="green", bold=True))
        _emit_json(result)

    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command()
@connection_options
@click.option("--serve-port", type=int, default=8787, show_default=True, help="Port for the UI server.")
@click.option("--serve-host", default="127.0.0.1", show_default=True, help="Host for the UI server.")
@click.option("--open", "auto_open", is_flag=True, help="Open browser after startup.")
@click.option("--dev", is_flag=True, help="Enable CORS for localhost:5173 (Vite dev server).")
@click.option("--readonly", is_flag=True, help="Disable mutation endpoints.")
@click.option(
    "--auth-token",
    default=None,
    help="Shared secret required on all /api and /ws requests. "
    "Falls back to the ER_UI_AUTH_TOKEN environment variable.",
)
@click.option(
    "--insecure",
    is_flag=True,
    help="Allow binding to a non-loopback host without an auth token (NOT recommended).",
)
@click.option("--collection", "default_collection", default=None,
              help="Collection the Workbench opens on when the browser has none selected.")
@click.option(
    "--rate-limit",
    type=int,
    default=None,
    help="Max API requests per client IP per 60s window (default: unlimited).",
)
def ui(database, host, port, username, password, serve_port, serve_host, auto_open, dev, readonly, auth_token, insecure, rate_limit, default_collection):
    """Launch the Entity Resolution web UI."""
    import os as _os_auth
    auth_token = (auth_token or _os_auth.getenv("ER_UI_AUTH_TOKEN") or "").strip() or None

    is_public_bind = serve_host not in _LOOPBACK_BINDS
    if is_public_bind and not auth_token:
        if not insecure:
            click.echo(
                click.style(
                    f"Refusing to bind the UI to non-loopback host '{serve_host}' without "
                    "authentication.\n\nProvide --auth-token / ER_UI_AUTH_TOKEN, bind to "
                    "127.0.0.1, or pass --insecure to override (NOT recommended).",
                    fg="red",
                ),
                err=True,
            )
            sys.exit(1)
        click.echo(
            click.style(
                f"WARNING: UI is bound to non-loopback host '{serve_host}' with NO "
                "authentication. Anyone who can reach this host has full database access.",
                fg="yellow",
                bold=True,
            ),
            err=True,
        )
    try:
        import entity_resolution.ui.app  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError:
        click.echo(
            click.style(
                'The UI extra is not installed. Install it with:\n\n'
                '  pip install "arango-entity-resolution[ui]"\n',
                fg="red",
            ),
            err=True,
        )
        sys.exit(1)

    args = _resolve_connection_args(database, host, port, username, password)
    conn_params = {
        "host": args["host"],
        "port": args["port"],
        "username": args["username"],
        "password": args["password"],
        "database": args["database"],
    }

    db = None
    try:
        db = _get_db_from_options(database, host, port, username, password)
    except Exception as e:
        click.echo(click.style(f"Warning: Could not connect to ArangoDB: {e}", fg="yellow"), err=True)
        click.echo(click.style("Starting UI without database — API calls will return errors until a connection is available.", fg="yellow"))

    _serve_ui(
        db, conn_params, serve_host=serve_host, serve_port=serve_port, auto_open=auto_open,
        dev=dev, readonly=readonly, auth_token=auth_token, rate_limit=rate_limit,
        default_collection=default_collection,
    )


#: Addresses only this machine can reach.
_LOOPBACK_BINDS = frozenset({"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1"})


def _env_list(name: str) -> list[str]:
    """A comma-separated environment variable, as a list."""
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


def _serve_ui(
    db: Any,
    conn_params: Dict[str, Any],
    *,
    serve_host: str,
    serve_port: int,
    auto_open: bool = False,
    dev: bool = False,
    readonly: bool = False,
    auth_token: str | None = None,
    rate_limit: int | None = None,
    default_collection: str | None = None,
) -> None:
    """Serve the Workbench on ``db``. Shared by ``ui`` and ``demo``."""
    from entity_resolution.ui.app import FRONTEND_MISSING, create_app, frontend_installed
    import uvicorn

    if not frontend_installed():
        click.echo(click.style(f"Warning: {FRONTEND_MISSING}", fg="yellow"), err=True)

    import os as _os
    alias_env = _os.getenv("ARANGO_COLLECTION_ALIASES", "").strip()
    collection_aliases: dict[str, str] = {}
    if alias_env:
        for pair in alias_env.split(","):
            if "=" in pair:
                k, v = pair.split("=", 1)
                collection_aliases[k.strip()] = v.strip()

    from entity_resolution.ui.auth import parse_reviewers
    reviewers = parse_reviewers(_os.getenv("ER_UI_REVIEWERS"))

    allowed_origins = ["http://localhost:5173"] if dev else None
    # A token already keeps other pages out, since they cannot send it, and
    # --insecure on a public address accepts any caller by choice.
    allowed_hosts = None
    if not auth_token and serve_host in _LOOPBACK_BINDS:
        from entity_resolution.ui.hosts import LOOPBACK_HOSTS
        allowed_hosts = [*LOOPBACK_HOSTS, *_env_list("ER_UI_ALLOWED_HOSTS")]
    app = create_app(
        db,
        readonly=readonly,
        allowed_origins=allowed_origins,
        connection_params=conn_params,
        collection_aliases=collection_aliases,
        auth_token=auth_token,
        reviewers=reviewers,
        rate_limit=rate_limit,
        default_collection=default_collection,
        allowed_hosts=allowed_hosts,
        llm_base_urls=_env_list("ER_UI_LLM_BASE_URLS"),
        llm_api_key_envs=_env_list("ER_UI_LLM_API_KEY_ENVS"),
    )

    if auto_open:
        import threading
        import time
        import webbrowser

        def _open_browser():
            time.sleep(1.5)
            webbrowser.open(f"http://{serve_host}:{serve_port}")

        threading.Thread(target=_open_browser, daemon=True).start()

    click.echo(click.style(f"Starting Entity Resolution UI on http://{serve_host}:{serve_port}", fg="green", bold=True))
    uvicorn.run(app, host=serve_host, port=serve_port)


if __name__ == '__main__':
    main()


# The runtime-health / runtime-quality commands live in cli_runtime; importing
# it registers them on `main`. At the end, because it imports names from here.
from . import cli_runtime  # noqa: E402,F401
from . import cli_demo  # noqa: E402,F401
