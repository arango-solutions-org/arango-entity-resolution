# ONNX Runtime Provider Compatibility Matrix

Platform requirements, provider selection, fallback and known limitations of
`OnnxRuntimeEmbeddingBackend`. In a configuration file, `runtime: onnxruntime`
starts and health-checks this backend; the pipeline does not generate embeddings
(see [Generate Embeddings](PLATFORM_SETUP.md#generate-embeddings)).

**Related docs:**
- [Platform Setup Guide](PLATFORM_SETUP.md) -- hardware-specific installation and configuration
- [Provider Matrix](PROVIDER_MATRIX.md) -- full provider table including PyTorch, LLMs, and clustering
- [Runtime Health CI Runbook](../development/RUNTIME_HEALTH_CI_RUNBOOK.md) -- CI gating and baseline management

---

## Provider Detail Table

### CPU (CPUExecutionProvider)

| Attribute | Value |
|-----------|-------|
| Platform | All (macOS, Linux, Windows) |
| Hardware | Any x86_64 or arm64 CPU |
| Driver versions | N/A |
| Python package | `pip install arango-entity-resolution[onnx]` (installs `onnxruntime`) |
| Auto-detection | Always available; used when no accelerator is listed |
| Known limitations | None -- universally supported |
| Performance | The baseline to compare the others with |

CPU is the default provider (`provider: cpu`). All sentence-transformers ONNX exports are expected to
work on CPU without restriction.

### CoreML (CoreMLExecutionProvider)

| Attribute | Value |
|-----------|-------|
| Platform | macOS (Apple Silicon and Intel Mac with macOS 12.3+) |
| Hardware | Apple M1/M2/M3/M4 (Neural Engine + GPU); Intel Mac (GPU only) |
| Driver versions | macOS 12.3+ (Monterey or later); Xcode Command Line Tools recommended |
| Python package | `pip install onnxruntime` (CoreML provider is built into the macOS wheel) |
| Auto-detection | Selected when `provider: auto` on Apple Silicon if CoreMLExecutionProvider is listed in `ort.get_available_providers()`; on an Intel Mac, request `coreml` explicitly |
| Known limitations | See section below |
| Performance | Not a safe assumption: in our development runs on Apple Silicon (March 2026, MiniLM models) CoreML was slower than the CPU. Benchmark your model first |

**CoreML known limitations:**

- Some ONNX opsets (>= 18) may include ops that CoreML cannot partition. In this
  case the session silently falls back to CPU for unsupported subgraphs, which can
  degrade performance below pure-CPU execution.
- CoreML compilation adds one-time startup latency (first session creation is slower).
  Use `coreml_warmup_runs` to amortize this.
- If the warmup p95 latency exceeds `coreml_max_p95_latency_ms`, the backend
  automatically falls back to CPU and records a `last_fallback_reason`.
- `coreml_use_basic_optimizations: true` is recommended to keep compilation time
  and memory usage predictable.

### CUDA (CUDAExecutionProvider)

| Attribute | Value |
|-----------|-------|
| Platform | Linux x86_64 |
| Hardware | NVIDIA GPU with CUDA Compute Capability 3.5+ |
| Driver versions | NVIDIA driver 525+, CUDA Toolkit 11.8+ or 12.x, cuDNN 8.6+ |
| Python package | `pip install onnxruntime-gpu` (replaces `onnxruntime` package) |
| Auto-detection | Selected when `provider: auto` on Linux if CUDAExecutionProvider is available and TensorRT is not |
| Known limitations | See section below |
| Performance | Not measured here; depends on the GPU, model and batch size |

**CUDA known limitations:**

- `onnxruntime-gpu` and `onnxruntime` cannot coexist in the same environment.
  Install only one.
- CUDA/cuDNN version mismatches cause silent session creation failures. Verify
  versions with `nvidia-smi` and `onnxruntime.get_device()`.
- Large models or batch sizes can trigger OOM. Reduce `max_batch_size`. The backend
  retries a failed batch once in halves, then raises the error.

### TensorRT (TensorrtExecutionProvider)

| Attribute | Value |
|-----------|-------|
| Platform | Linux x86_64 |
| Hardware | NVIDIA GPU with CUDA Compute Capability 6.1+ (Pascal or newer) |
| Driver versions | NVIDIA driver 525+, CUDA 11.8+/12.x, cuDNN 8.6+, TensorRT 8.6+ |
| Python package | `pip install onnxruntime-gpu` (TensorRT provider included in GPU wheel) |
| Auto-detection | Selected first when `provider: auto` on Linux if TensorrtExecutionProvider is available |
| Known limitations | See section below |
| Performance | Not measured here; depends on the GPU, model and batch size |

**TensorRT known limitations:**

- TensorRT engine compilation is expensive on first run (can take several minutes
  per model). Subsequent loads use cached engines if the model and hardware match.
- Not all ONNX ops are supported. Unsupported ops fall back to CUDA or CPU
  subgraph execution, which may reduce throughput gains.
- TensorRT version must match the `onnxruntime-gpu` build. Mismatches produce
  opaque initialization errors.
- TensorRT provider is only available in the `onnxruntime-gpu` package; the
  standard `onnxruntime` package does not include it.

---

## Model Compatibility

Most sentence-transformers models export to ONNX. Development runs covered exports of
`all-MiniLM-L6-v2` and `paraphrase-MiniLM-L3-v2` on the CPU and CoreML providers.
No other model, and no NVIDIA run, has a recorded result in this repository.

- Newer ONNX opsets may contain ops that CoreML or TensorRT cannot run, which then
  run on the CPU inside the same session. Check `active_session_providers` in the
  `arango-er runtime-health` output.
- Validate a fine-tuned model with `arango-er runtime-health` before production use.

---

## Fallback Chain

The provider is chosen once, from what ONNX Runtime reports as available.

### Apple Silicon

With `provider: auto`, CoreML if it is available, else CPU. After loading a CoreML
session, the backend runs `coreml_warmup_runs` batches. If their p95 latency exceeds
`coreml_max_p95_latency_ms`, it switches to CPU and records the reason in
`last_fallback_reason` (`coreml warmup p95 latency exceeded threshold: ...`).

### Everything Else

With `provider: auto`, the first of TensorRT, CUDA and CPU that is available. This is
a choice, not a chain of attempts: if TensorRT is listed but its session cannot be
created, CUDA is not tried.

### Failure Behavior

| Scenario | Behavior |
|----------|----------|
| Requested provider is not in `ort.get_available_providers()` | CPU is used; `fallback_count` incremented |
| Session creation raises an error | The error is raised; no other provider is tried |
| Provider encounters unsupported op | Subgraph runs on CPU; session stays on original provider but with mixed execution |
| `fallback_to_cpu=False` passed to `OnnxRuntimeEmbeddingBackend` | No fallback; ONNX Runtime's own error is raised. There is no configuration-file key: the pipeline always allows the fallback |
| A batch fails during inference (for example OOM) | Retried once in two halves; if a half fails, the error is raised |

Fallbacks are recorded in telemetry fields:
- `fallback_count` -- total number of fallbacks during backend lifetime
- `last_fallback_reason` -- human-readable reason for the most recent fallback
- `requested_provider` vs `resolved_provider` -- shows whether fallback occurred

Use `arango-er runtime-health` to inspect these fields:

```bash
arango-er runtime-health -c config.yaml | jq '{
  requested_provider,
  resolved_provider,
  health: {
    fallback_count: .health.fallback_count,
    last_fallback_reason: .health.last_fallback_reason
  }
}'
```

---

## Quick Reference

Provider-by-platform status:

| Provider | macOS Apple Silicon | macOS Intel | Linux x86_64 (NVIDIA) | Linux x86_64 (no GPU) | Windows |
|----------|--------------------:|------------:|----------------------:|----------------------:|--------:|
| CPU | Supported | Supported | Supported | Supported | Supported |
| CoreML | Experimental | Experimental | Not available | Not available | Not available |
| CUDA | Not available | Not available | Experimental | Not available | Not available |
| TensorRT | Not available | Not available | Experimental | Not available | Not available |

**Status definitions:**

- **Supported** -- expected to work. CI tests the runtime health commands on Linux
  and Windows CPUs when that code changes; the Apple Silicon and NVIDIA lanes need
  self-hosted runners and run only when started by hand.
- **Experimental** -- implemented but not promoted to default. Use `arango-er runtime-health-gate`
  to validate before relying on it.
- **Not available** -- provider cannot be used on this platform (hardware or
  driver dependencies are not met).

### Installation Quick Reference

| Provider | Install command |
|----------|----------------|
| CPU | `pip install arango-entity-resolution[onnx]` |
| CoreML | `pip install arango-entity-resolution[onnx]` (macOS wheel includes CoreML) |
| CUDA | `pip install onnxruntime-gpu` |
| TensorRT | `pip install onnxruntime-gpu` (TensorRT included in GPU wheel) |

### Configuration Quick Reference

Every ONNX configuration needs `onnx_model_path`; `arango-er onnx-export` creates
the model. Only the provider changes:

```yaml
# CPU (explicit)
entity_resolution:
  embedding:
    runtime: onnxruntime
    onnx_model_path: ./models/all-MiniLM-L6-v2/model.onnx
    provider: cpu
```

```yaml
# Best available: CoreML on Apple Silicon; else TensorRT, CUDA or CPU
provider: auto
```

```yaml
# CoreML, with its warmup settings
provider: coreml
coreml_use_basic_optimizations: true
coreml_warmup_runs: 10
coreml_max_p95_latency_ms: 65.0
```

```yaml
provider: cuda        # or tensorrt; both Linux
```

---

## Verification Commands

Check available providers in your environment:

```python
import onnxruntime as ort
print(ort.get_available_providers())
```

Verify runtime health and resolved provider:

```bash
arango-er runtime-health -c config.yaml
```

Run a CI gate to validate provider readiness against a baseline:

```bash
arango-er runtime-health-gate \
  -c config.yaml \
  --registry-file artifacts/runtime/runtime_registry.json \
  --label dev-mac \
  --fail-on-regression
```

Benchmark provider performance:

```bash
arango-er runtime-health-benchmark \
  -c config.yaml \
  --profile dev-mac-coreml \
  --repeats 10 \
  --output-dir artifacts/runtime/benchmark \
  --filename-prefix provider_benchmark
```
