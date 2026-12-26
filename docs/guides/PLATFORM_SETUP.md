# Platform Setup Guide

How to run embedding generation on a CPU, on Apple Silicon, on an NVIDIA GPU, or
through ONNX Runtime.

---

## Generate Embeddings

Vector, LSH and other embedding-based blocking read vectors already stored on your
records. **The pipeline does not create them.** The `embedding:` section of a
configuration file starts the runtime and reports whether it works; write the
vectors first with `EmbeddingService`:

```python
from entity_resolution import EmbeddingService

service = EmbeddingService(
    model_name="all-MiniLM-L6-v2",
    device="auto",          # CUDA, then MPS, then CPU; the default here is "cpu"
    max_batch_size=256,     # cap the batch size on a GPU
)
stats = service.ensure_embeddings_exist("companies", text_fields=["name", "city"])
print(stats["generated"])
```

[Vector Search Setup](../../config/vector_search_setup.md) covers the vector index
and blocking on the result.

---

## CPU (All Platforms)

A CPU needs no extra setup.

```bash
pip install arango-entity-resolution[ml]
```

```yaml
entity_resolution:
  embedding:
    device: cpu
    runtime: pytorch
```

---

## Apple Silicon (MPS)

Apple M1/M2/M3/M4 chips support Metal Performance Shaders (MPS) for GPU-accelerated PyTorch inference.

### Prerequisites

- macOS 12.3+ (Monterey or later)
- Python 3.11+
- PyTorch 2.0+ (ships with MPS support)

### Installation

```bash
pip install arango-entity-resolution[ml]
```

No additional drivers required — MPS is built into macOS.

### Configuration

```yaml
entity_resolution:
  embedding:
    device: auto    # auto-detects MPS on Apple Silicon
    runtime: pytorch
```

Or explicitly:

```yaml
entity_resolution:
  embedding:
    device: mps
    runtime: pytorch
```

### Verification

```python
import torch
print(torch.backends.mps.is_available())  # True on Apple Silicon
print(torch.backends.mps.is_built())      # True if PyTorch built with MPS
```

### Performance Notes

- Measure MPS against the CPU on your own records with `arango-er embedding-benchmark`
- Some operations may fall back to CPU silently — check logs for warnings
- A larger `max_batch_size` is possible on machines with more unified memory

---

## Linux CUDA (NVIDIA GPUs)

### Prerequisites

- NVIDIA GPU with CUDA Compute Capability 3.5+
- CUDA Toolkit 11.8+ or 12.x
- cuDNN 8.6+
- NVIDIA driver 525+

### Installation

```bash
# Install PyTorch with CUDA support
pip install torch --index-url https://download.pytorch.org/whl/cu121
pip install arango-entity-resolution[ml]
```

### Configuration

```yaml
entity_resolution:
  embedding:
    device: auto    # auto-detects CUDA
    runtime: pytorch
```

### Verification

```python
import torch
print(torch.cuda.is_available())        # True
print(torch.cuda.get_device_name(0))    # e.g., "NVIDIA A100"
print(torch.cuda.get_device_properties(0).total_memory / 1e9)  # GB
```

### OOM Protection

If you encounter CUDA out-of-memory errors, reduce `max_batch_size`:

```python
service = EmbeddingService(device="cuda", max_batch_size=64)   # reduce until stable
```

`EmbeddingService` logs a warning that suggests a smaller batch and raises the
error; it does not retry.

---

## ONNX Runtime (Optional)

ONNX Runtime is an alternative inference backend. `EmbeddingService` does not use
it: run an exported model with `OnnxRuntimeEmbeddingBackend`. In a configuration
file, `runtime: onnxruntime` starts and health-checks the session.

### Installation

```bash
# CPU only
pip install arango-entity-resolution[onnx]

# GPU (CUDA)
pip install onnxruntime-gpu

# Export a model, with its tokenizer
pip install "arango-entity-resolution[onnx-export]"
arango-er onnx-export all-MiniLM-L6-v2 --output-dir ./models/all-MiniLM-L6-v2
```

```python
from entity_resolution import OnnxRuntimeEmbeddingBackend

backend = OnnxRuntimeEmbeddingBackend("./models/all-MiniLM-L6-v2/model.onnx")
vectors = backend.encode(["Acme Corp Boston", "Acme Corporation Boston"])
```

### Supported Providers

| Provider | Platform | Install |
|----------|----------|---------|
| CPUExecutionProvider | All | `pip install onnxruntime` |
| CUDAExecutionProvider | Linux + NVIDIA | `pip install onnxruntime-gpu` |
| TensorrtExecutionProvider | Linux + NVIDIA | `pip install onnxruntime-gpu` |
| CoreMLExecutionProvider | macOS | `pip install onnxruntime` (built-in on macOS wheels) |

### Configuration

```yaml
entity_resolution:
  embedding:
    runtime: onnxruntime
    provider: auto         # selects best available
    onnx_model_path: ./models/all-MiniLM-L6-v2/model.onnx   # required
```

### Provider Auto-Selection

When `provider: auto`:

1. **Apple Silicon**: CoreML if available, else CPU
2. **Everything else**: TensorRT, then CUDA, then CPU (the first one ONNX Runtime lists)

[ONNX Runtime Provider Compatibility](PROVIDER_COMPATIBILITY_MATRIX.md) describes what happens when a provider fails.

---

## Device Auto-Detection

`device: auto` is the default in a configuration file (`EmbeddingService` itself defaults to `cpu`). It checks:

1. Check for CUDA (`torch.cuda.is_available()`)
2. Check for MPS (`torch.backends.mps.is_available()`)
3. Fall back to CPU

The resolved device is included in the pipeline's results, and on the service:

```python
service = EmbeddingService(model_name="all-MiniLM-L6-v2", device="auto")
print(service.device)  # "mps", "cuda", or "cpu"
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `device: auto` selects CPU despite GPU | PyTorch not built with GPU support | Reinstall PyTorch with correct index URL |
| CUDA OOM errors | Batch too large for GPU memory | Reduce `max_batch_size` |
| MPS crash on older macOS | MPS requires macOS 12.3+ | Update macOS or use `device: cpu` |
| ONNX CoreML fallback to CPU | CoreML provider not in wheel | Check `ort.get_available_providers()` |
