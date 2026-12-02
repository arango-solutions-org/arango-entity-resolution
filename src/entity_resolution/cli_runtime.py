"""The ``runtime-health*`` and ``runtime-quality*`` commands of ``arango-er``.

Registered on the ``arango-er`` group defined in :mod:`entity_resolution.cli`,
which imports this module; split out to keep ``cli.py`` under the repository's
1,500-line limit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import click
from click.core import ParameterSource

from .cli import _emit_json, _get_db_from_options, connection_options, main
from .core.configurable_pipeline import ConfigurableERPipeline
from .services.embedding_service import EmbeddingService
from .services.runtime_activation_evidence_service import RuntimeActivationEvidenceService
from .services.runtime_benchmark_service import RuntimeBenchmarkService
from .services.runtime_compare_report_service import RuntimeCompareReportService
from .services.runtime_profile_registry import RuntimeProfileRegistry
from .services.runtime_quality_benchmark_service import RuntimeQualityBenchmarkService
from .services.runtime_quality_gate_service import RuntimeQualityGateService
from .services.runtime_quality_policy_service import RuntimeQualityPolicyService
from .services.runtime_telemetry_service import RuntimeTelemetryService


def _build_runtime_quality_metrics(
    corpus: str,
    model_name: str,
    device: str,
    batch_size: int,
) -> Dict[str, Any]:
    """Compute quality metrics from benchmark corpus using embedding service."""
    corpus_payload = RuntimeQualityBenchmarkService.load_corpus(corpus)
    embedding_service = EmbeddingService(
        model_name=model_name,
        device=device,
        batch_size=batch_size,
    )

    def _embed_texts(texts: List[str]) -> Any:
        records = [{"text": text} for text in texts]
        vectors = embedding_service.generate_embeddings_batch(
            records=records,
            text_fields=["text"],
            batch_size=batch_size,
            show_progress=False,
        )
        return vectors.tolist()

    metrics = RuntimeQualityBenchmarkService.run_benchmark(
        corpus=corpus_payload,
        embed_texts=_embed_texts,
    )
    metrics.setdefault("metadata", {})
    metrics["metadata"]["model_name"] = model_name
    metrics["metadata"]["requested_device"] = device
    metrics["metadata"]["resolved_device"] = embedding_service.device
    metrics["metadata"]["batch_size"] = batch_size
    return metrics


@main.command("runtime-health")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@connection_options
def runtime_health(config, startup_mode, database, host, port, username, password):
    """Show embedding runtime/provider diagnostics from configuration."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        _emit_json(pipeline.get_embedding_runtime_health(startup_mode=startup_mode))
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-health-export")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option(
    "--output-dir",
    required=True,
    type=click.Path(file_okay=False),
    help="Directory where runtime health JSON artifacts will be written.",
)
@click.option(
    "--filename-prefix",
    default="runtime_health",
    show_default=True,
    help="Filename prefix for runtime health artifacts.",
)
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@connection_options
def runtime_health_export(
    config,
    output_dir,
    filename_prefix,
    startup_mode,
    database,
    host,
    port,
    username,
    password,
):
    """Export embedding runtime diagnostics to a timestamped JSON artifact."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        snapshot = pipeline.get_embedding_runtime_health(startup_mode=startup_mode)
        output_file = RuntimeTelemetryService.export_snapshot(
            snapshot=snapshot,
            output_dir=output_dir,
            filename_prefix=filename_prefix,
        )
        _emit_json(
            {
                "output_file": output_file,
                "snapshot": snapshot,
            }
        )
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-health-benchmark")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option("--repeats", type=int, default=5, show_default=True, help="Number of repeated runtime-health probes.")
@click.option(
    "--warmup-runs",
    type=int,
    default=0,
    show_default=True,
    help="Warmup probes to run before measured benchmark repeats.",
)
@click.option(
    "--profile",
    default="default",
    show_default=True,
    help="Benchmark profile label included in output metadata.",
)
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False),
    help="Optional output directory to persist benchmark JSON artifact.",
)
@click.option(
    "--filename-prefix",
    default="runtime_benchmark",
    show_default=True,
    help="Filename prefix for persisted benchmark artifacts.",
)
@connection_options
def runtime_health_benchmark(
    config,
    repeats,
    warmup_runs,
    profile,
    startup_mode,
    output_dir,
    filename_prefix,
    database,
    host,
    port,
    username,
    password,
):
    """Benchmark repeated runtime-health checks and summarize setup latency."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        result = RuntimeBenchmarkService.run_benchmark(
            probe=lambda: pipeline.get_embedding_runtime_health(startup_mode=startup_mode),
            repeats=repeats,
            warmup_runs=warmup_runs,
            profile=profile,
        )
        result.setdefault("metadata", {})
        result["metadata"]["startup_mode"] = startup_mode or "default"
        result["metadata"]["config"] = {
            "config_path": str(config),
        }
        if output_dir:
            result["output_file"] = RuntimeBenchmarkService.export_benchmark(
                benchmark_result=result,
                output_dir=output_dir,
                filename_prefix=filename_prefix,
            )
        _emit_json(result)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-quality-compare")
@click.option(
    "--current-metrics",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to current quality metrics JSON.",
)
@click.option(
    "--baseline-metrics",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to baseline quality metrics JSON.",
)
@click.option(
    "--cosine-drift-max",
    type=float,
    default=0.01,
    show_default=True,
    help="Maximum allowed cosine drift.",
)
@click.option(
    "--topk-overlap-min",
    type=float,
    default=0.95,
    show_default=True,
    help="Minimum allowed top-k overlap.",
)
@click.option(
    "--fail-on-regression/--no-fail-on-regression",
    default=False,
    show_default=True,
    help="Exit with code 2 when a quality regression is detected.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False),
    help="Optional output directory for JSON/Markdown/CSV quality comparison artifacts.",
)
@click.option(
    "--filename-prefix",
    default="runtime_quality_compare",
    show_default=True,
    help="Filename prefix for quality comparison artifacts when --output-dir is provided.",
)
def runtime_quality_compare(
    current_metrics,
    baseline_metrics,
    cosine_drift_max,
    topk_overlap_min,
    fail_on_regression,
    output_dir,
    filename_prefix,
):
    """Compare quality metrics against baseline thresholds."""
    try:
        current = RuntimeQualityGateService.load_metrics(current_metrics)
        baseline = RuntimeQualityGateService.load_metrics(baseline_metrics)
        comparison = RuntimeQualityGateService.compare_metrics(
            current=current,
            baseline=baseline,
            cosine_drift_max=cosine_drift_max,
            topk_overlap_min=topk_overlap_min,
        )
        if output_dir:
            comparison["output_files"] = RuntimeCompareReportService.export_report(
                comparison=comparison,
                output_dir=output_dir,
                filename_prefix=filename_prefix,
            )
        _emit_json(comparison)
        if fail_on_regression and comparison["regressions"]["quality_regression"]:
            sys.exit(2)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-quality-corpus-init")
@click.option(
    "--output",
    "output_path",
    required=True,
    type=click.Path(dir_okay=False),
    help="Output path for benchmark corpus JSON scaffold.",
)
@click.option(
    "--overwrite/--no-overwrite",
    default=False,
    show_default=True,
    help="Overwrite output file if it already exists.",
)
def runtime_quality_corpus_init(output_path, overwrite):
    """Create a scaffold benchmark corpus for runtime quality checks."""
    try:
        corpus_file = RuntimeQualityBenchmarkService.scaffold_corpus(
            path=output_path,
            overwrite=overwrite,
        )
        _emit_json({"corpus_file": corpus_file})
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-quality-benchmark")
@click.option(
    "--corpus",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Benchmark corpus JSON path.",
)
@click.option(
    "--model-name",
    default="all-MiniLM-L6-v2",
    show_default=True,
    help="Sentence-transformers model used for corpus embedding.",
)
@click.option(
    "--device",
    default="cpu",
    show_default=True,
    help="Embedding device ('cpu', 'cuda', 'mps', or 'auto').",
)
@click.option(
    "--batch-size",
    type=int,
    default=32,
    show_default=True,
    help="Batch size for embedding generation.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False),
    help="Optional output directory for metrics JSON artifact.",
)
@click.option(
    "--filename-prefix",
    default="runtime_quality_metrics",
    show_default=True,
    help="Filename prefix for metrics artifacts when --output-dir is provided.",
)
def runtime_quality_benchmark(
    corpus,
    model_name,
    device,
    batch_size,
    output_dir,
    filename_prefix,
):
    """Run corpus-driven embedding quality benchmark and emit metrics."""
    try:
        metrics = _build_runtime_quality_metrics(
            corpus=corpus,
            model_name=model_name,
            device=device,
            batch_size=batch_size,
        )

        if output_dir:
            metrics["output_file"] = RuntimeQualityBenchmarkService.export_metrics(
                metrics=metrics,
                output_dir=output_dir,
                filename_prefix=filename_prefix,
            )

        _emit_json(metrics)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-quality-policy-validate")
@click.option(
    "--policy-file",
    default="ci/runtime-quality/quality_gate_policy.json",
    show_default=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Quality gate policy JSON path to validate.",
)
def runtime_quality_policy_validate(policy_file):
    """Validate runtime quality policy file and referenced artifacts."""
    try:
        RuntimeQualityPolicyService.validate_policy_file(policy_file)
        _emit_json({"ok": True, "policy_file": policy_file})
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-quality-baseline")
@click.option(
    "--corpus",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Benchmark corpus JSON path.",
)
@click.option(
    "--model-name",
    default="all-MiniLM-L6-v2",
    show_default=True,
    help="Sentence-transformers model used for corpus embedding.",
)
@click.option(
    "--device",
    default="cpu",
    show_default=True,
    help="Embedding device ('cpu', 'cuda', 'mps', or 'auto').",
)
@click.option(
    "--batch-size",
    type=int,
    default=32,
    show_default=True,
    help="Batch size for embedding generation.",
)
@click.option(
    "--output-dir",
    default="artifacts/quality",
    show_default=True,
    type=click.Path(file_okay=False),
    help="Directory where stable baseline metrics file will be written.",
)
@click.option(
    "--baseline-filename",
    default="baseline_metrics.json",
    show_default=True,
    help="Stable baseline metrics filename.",
)
@click.option(
    "--overwrite/--no-overwrite",
    default=True,
    show_default=True,
    help="Overwrite baseline file if it already exists.",
)
def runtime_quality_baseline(
    corpus,
    model_name,
    device,
    batch_size,
    output_dir,
    baseline_filename,
    overwrite,
):
    """Generate and persist stable baseline quality metrics in one command."""
    try:
        metrics = _build_runtime_quality_metrics(
            corpus=corpus,
            model_name=model_name,
            device=device,
            batch_size=batch_size,
        )
        baseline_path = str(Path(output_dir) / baseline_filename)
        output_file = RuntimeQualityBenchmarkService.write_metrics_file(
            metrics=metrics,
            output_path=baseline_path,
            overwrite=overwrite,
        )
        _emit_json(
            {
                "output_file": output_file,
                "metrics": metrics,
            }
        )
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-health-baseline")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option(
    "--registry-file",
    required=True,
    type=click.Path(dir_okay=False),
    help="JSON registry file for runtime baselines.",
)
@click.option("--label", help="Optional baseline label (e.g., host or model profile).")
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@connection_options
def runtime_health_baseline(
    config,
    registry_file,
    label,
    startup_mode,
    database,
    host,
    port,
    username,
    password,
):
    """Capture and store a runtime health baseline entry."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        snapshot = pipeline.get_embedding_runtime_health(startup_mode=startup_mode)
        baseline = RuntimeProfileRegistry.upsert_baseline(
            registry_file=registry_file,
            snapshot=snapshot,
            label=label,
        )
        _emit_json({"registry_file": registry_file, "baseline": baseline})
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-health-compare")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option(
    "--registry-file",
    required=True,
    type=click.Path(dir_okay=False, exists=True),
    help="JSON registry file containing runtime baselines.",
)
@click.option("--label", help="Optional baseline label (must match stored label).")
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@click.option(
    "--latency-regression-pct",
    type=float,
    default=20.0,
    show_default=True,
    help="Percent latency increase threshold to flag regression.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False),
    help="Optional output directory for JSON/Markdown/CSV comparison artifacts.",
)
@click.option(
    "--filename-prefix",
    default="runtime_compare",
    show_default=True,
    help="Filename prefix for comparison artifacts when --output-dir is provided.",
)
@connection_options
def runtime_health_compare(
    config,
    registry_file,
    label,
    startup_mode,
    latency_regression_pct,
    output_dir,
    filename_prefix,
    database,
    host,
    port,
    username,
    password,
):
    """Compare current runtime health against a stored baseline."""
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        snapshot = pipeline.get_embedding_runtime_health(startup_mode=startup_mode)
        comparison = RuntimeProfileRegistry.compare_snapshot(
            registry_file=registry_file,
            snapshot=snapshot,
            label=label,
            latency_regression_pct=latency_regression_pct,
        )
        if output_dir:
            comparison["output_files"] = RuntimeCompareReportService.export_report(
                comparison=comparison,
                output_dir=output_dir,
                filename_prefix=filename_prefix,
            )
        _emit_json(comparison)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-health-gate")
@click.option('--config', '-c', type=click.Path(exists=True), required=True, help='Path to YAML/JSON configuration file.')
@click.option(
    "--registry-file",
    required=True,
    type=click.Path(dir_okay=False),
    help="JSON registry file containing runtime baselines.",
)
@click.option("--label", help="Optional baseline label (must match stored label).")
@click.option(
    "--startup-mode",
    type=click.Choice(["permissive", "strict"], case_sensitive=False),
    help="Optional override for embedding startup policy.",
)
@click.option(
    "--latency-regression-pct",
    type=float,
    default=20.0,
    show_default=True,
    help="Percent latency increase threshold to flag regression.",
)
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False),
    help="Optional output directory for JSON/Markdown/CSV comparison artifacts.",
)
@click.option(
    "--filename-prefix",
    default="runtime_gate",
    show_default=True,
    help="Filename prefix for comparison artifacts when --output-dir is provided.",
)
@click.option(
    "--fail-on-regression/--no-fail-on-regression",
    default=False,
    show_default=True,
    help="Exit with code 2 when a regression is detected.",
)
@click.option(
    "--bootstrap-baseline/--no-bootstrap-baseline",
    default=False,
    show_default=True,
    help="Create/update baseline automatically when none exists for the current key.",
)
@click.option(
    "--quality-current-metrics",
    type=click.Path(exists=True, dir_okay=False),
    help="Optional current quality metrics JSON path for combined health+quality gating.",
)
@click.option(
    "--quality-baseline-metrics",
    type=click.Path(exists=True, dir_okay=False),
    help="Optional baseline quality metrics JSON path for combined health+quality gating.",
)
@click.option(
    "--quality-corpus",
    type=click.Path(exists=True, dir_okay=False),
    help="Optional benchmark corpus path to compute current quality metrics on the fly.",
)
@click.option(
    "--quality-model-name",
    default="all-MiniLM-L6-v2",
    show_default=True,
    help="Model name used when --quality-corpus is provided.",
)
@click.option(
    "--quality-device",
    default="cpu",
    show_default=True,
    help="Embedding device used when --quality-corpus is provided.",
)
@click.option(
    "--quality-batch-size",
    type=int,
    default=32,
    show_default=True,
    help="Batch size used when --quality-corpus is provided.",
)
@click.option(
    "--quality-cosine-drift-max",
    type=float,
    default=0.01,
    show_default=True,
    help="Quality gate max cosine drift threshold.",
)
@click.option(
    "--quality-topk-overlap-min",
    type=float,
    default=0.95,
    show_default=True,
    help="Quality gate min top-k overlap threshold.",
)
@connection_options
def runtime_health_gate(
    config,
    registry_file,
    label,
    startup_mode,
    latency_regression_pct,
    output_dir,
    filename_prefix,
    fail_on_regression,
    bootstrap_baseline,
    quality_current_metrics,
    quality_corpus,
    quality_model_name,
    quality_device,
    quality_batch_size,
    quality_baseline_metrics,
    quality_cosine_drift_max,
    quality_topk_overlap_min,
    database,
    host,
    port,
    username,
    password,
):
    """
    Run runtime health, compare against baseline, optionally export artifacts.

    This is the CI-friendly one-shot command for runtime readiness gates.
    """
    try:
        db = _get_db_from_options(database, host, port, username, password)
        pipeline = ConfigurableERPipeline(db=db, config_path=config)
        snapshot = pipeline.get_embedding_runtime_health(startup_mode=startup_mode)
        comparison = RuntimeProfileRegistry.compare_snapshot(
            registry_file=registry_file,
            snapshot=snapshot,
            label=label,
            latency_regression_pct=latency_regression_pct,
        )
        if not comparison.get("baseline_found", False) and bootstrap_baseline:
            baseline = RuntimeProfileRegistry.upsert_baseline(
                registry_file=registry_file,
                snapshot=snapshot,
                label=label,
            )
            comparison["baseline_bootstrapped"] = True
            comparison["baseline"] = baseline.get("snapshot")
            comparison["baseline_entry"] = baseline
        else:
            comparison["baseline_bootstrapped"] = False

        if output_dir:
            comparison["output_files"] = RuntimeCompareReportService.export_report(
                comparison=comparison,
                output_dir=output_dir,
                filename_prefix=filename_prefix,
            )

        ctx = click.get_current_context()

        quality_inputs_provided = any(
            [quality_current_metrics, quality_corpus, quality_baseline_metrics]
        )
        corpus_option_explicitly_set = any(
            ctx.get_parameter_source(param_name) != ParameterSource.DEFAULT
            for param_name in ("quality_model_name", "quality_device", "quality_batch_size")
        )
        if corpus_option_explicitly_set and not quality_corpus:
            raise click.ClickException(
                "Options --quality-model-name/--quality-device/--quality-batch-size require --quality-corpus."
            )
        if quality_inputs_provided:
            if not quality_baseline_metrics:
                raise click.ClickException(
                    "Quality gate requires --quality-baseline-metrics when quality inputs are provided."
                )
            if quality_current_metrics and quality_corpus:
                raise click.ClickException(
                    "Specify only one of --quality-current-metrics or --quality-corpus."
                )
            if not quality_current_metrics and not quality_corpus:
                raise click.ClickException(
                    "Quality gate requires either --quality-current-metrics or --quality-corpus."
                )

        if quality_baseline_metrics and (quality_current_metrics or quality_corpus):
            if quality_current_metrics:
                quality_current = RuntimeQualityGateService.load_metrics(quality_current_metrics)
                quality_current_source = "metrics_file"
            else:
                quality_current = _build_runtime_quality_metrics(
                    corpus=quality_corpus,
                    model_name=quality_model_name,
                    device=quality_device,
                    batch_size=quality_batch_size,
                )
                quality_current_source = "corpus_benchmark"
            quality_baseline = RuntimeQualityGateService.load_metrics(quality_baseline_metrics)
            quality_comparison = RuntimeQualityGateService.compare_metrics(
                current=quality_current,
                baseline=quality_baseline,
                cosine_drift_max=quality_cosine_drift_max,
                topk_overlap_min=quality_topk_overlap_min,
            )
            comparison["quality_gate"] = quality_comparison
            comparison["quality_gate"]["current_source"] = quality_current_source

        _emit_json(comparison)

        regressions = comparison.get("regressions", {})
        has_regression = bool(
            regressions.get("latency_regression") or regressions.get("fallback_regression")
        )
        if comparison.get("quality_gate"):
            has_regression = has_regression or bool(
                comparison["quality_gate"]["regressions"]["quality_regression"]
            )
        if fail_on_regression and has_regression:
            sys.exit(2)
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)


@main.command("runtime-activation-summary")
@click.option(
    "--artifacts-root",
    default="artifacts",
    show_default=True,
    help="Root artifact directory containing runtime/ and quality/ subdirectories.",
)
@click.option(
    "--output-json",
    default="artifacts/runtime/activation_summary.json",
    show_default=True,
    type=click.Path(dir_okay=False),
    help="Path to write machine-readable activation summary JSON.",
)
@click.option(
    "--output-md",
    default="artifacts/runtime/activation_summary.md",
    show_default=True,
    type=click.Path(dir_okay=False),
    help="Path to write markdown activation checklist summary.",
)
def runtime_activation_summary(artifacts_root, output_json, output_md):
    """Summarize runtime matrix artifacts into activation evidence files."""
    try:
        summary = RuntimeActivationEvidenceService.summarize(artifacts_root=artifacts_root)
        markdown = RuntimeActivationEvidenceService.to_markdown(summary)

        output_json_path = Path(output_json)
        output_json_path.parent.mkdir(parents=True, exist_ok=True)
        output_json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

        output_md_path = Path(output_md)
        output_md_path.parent.mkdir(parents=True, exist_ok=True)
        output_md_path.write_text(markdown + "\n", encoding="utf-8")

        _emit_json(
            {
                "artifacts_root": artifacts_root,
                "output_files": {
                    "json": str(output_json_path),
                    "markdown": str(output_md_path),
                },
                "checklist": summary.get("checklist", {}),
            }
        )
    except Exception as e:
        click.echo(click.style(f"Error: {e}", fg="red"), err=True)
        sys.exit(1)
