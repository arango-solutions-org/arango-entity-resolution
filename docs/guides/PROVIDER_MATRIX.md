# Provider Matrix

The embedding runtimes, LLM providers and clustering backends you can choose from.
For ONNX Runtime providers in detail, see
[ONNX Runtime Provider Compatibility](PROVIDER_COMPATIBILITY_MATRIX.md).

---

## Embedding Runtime Providers

| Runtime | Device | Platform | Status | Notes |
|---------|--------|----------|--------|-------|
| PyTorch | CPU | All | Supported | Default fallback, always works |
| PyTorch | CUDA | Linux + NVIDIA | Supported | Requires `torch` with CUDA build |
| PyTorch | MPS | macOS Apple Silicon | Supported | macOS 12.3+, PyTorch 2.0+ |
| ONNX Runtime | CPU | All | Supported | `[onnx]` extra |
| ONNX Runtime | CoreML | macOS | Experimental | Falls back to CPU if unavailable or slow at warmup |
| ONNX Runtime | CUDA | Linux + NVIDIA | Experimental | `pip install onnxruntime-gpu` |
| ONNX Runtime | TensorRT | Linux + NVIDIA | Experimental | `pip install onnxruntime-gpu` |

---

## LLM Providers

"Supported" below means the provider works through the verifier. It says
nothing about whether a given model is any good at match verification, and on
that the measurements are blunt: on 200 ambiguous Amazon-Google pairs,
`llama3.1:8b` scored **0.510** accuracy against **0.565** for the plain score
threshold, while `gemini-3.8-flash` scored **0.810** at about $2.00 per 1,000
pairs. A smaller local model is not expected to do better than the 8B one. See
[BENCHMARKS.md](../BENCHMARKS.md#llm-verification-of-the-ambiguous-band-measured),
and measure on your own data before relying on any model here.

| Provider | Model Example | API Key Env Var | Local | Status |
|----------|--------------|-----------------|-------|--------|
| Ollama | `llama3.1:8b` | None (local) | Yes | Supported; measured below the score threshold |
| OpenRouter | `google/gemini-2.0-flash` | `OPENROUTER_API_KEY` | No | Supported |
| OpenAI | `gpt-4o` | `OPENAI_API_KEY` | No | Supported |
| Anthropic | `claude-3-5-sonnet` | `ANTHROPIC_API_KEY` | No | Supported |

### LLM Configuration

```yaml
active_learning:
  llm:
    provider: ollama          # or openrouter, openai, anthropic
    model: llama3.1:8b
    base_url: http://localhost:11434
    timeout_seconds: 60
    healthcheck_on_start: true
```

### Healthcheck

```python
from entity_resolution import LLMMatchVerifier, LLMProviderConfig

config = LLMProviderConfig(provider="ollama", model="llama3.1:8b")
verifier = LLMMatchVerifier.from_provider_config(config)
print(verifier.healthcheck())
# {'ok': True, 'model': 'ollama/llama3.1:8b', 'latency_ms': ..., 'error': None}
```

---

## Clustering Backends

| Backend | Type | Dependencies | Best For | Status |
|---------|------|-------------|----------|--------|
| `python_dfs` | Local | None | Compatibility with older runs | Supported |
| `python_union_find` | Local | None | General purpose; what `auto` picks below its threshold | Supported |
| `python_sparse` | Local | `[sparse]` extra (SciPy) | Large graphs | Supported |
| `aql_graph` | Server-side | None | Server-side processing | Supported |
| `gae_wcc` | Enterprise | GAE Engine | Millions of edges | Supported |
| `auto` | Selector | Varies | Automatic best choice | Supported (default) |

### Auto-Selection Logic

See [Auto Backend](PERFORMANCE_GUIDE.md#auto-backend) in the Performance Guide.

---

## What CI Tests

| Workflow | Platform | Python | Covers |
|----------|----------|--------|--------|
| Python Library | Linux | 3.11, 3.12, 3.13 | Unit tests, without a database |
| Runtime platform matrix, when that code changes | Linux and Windows, CPU | 3.11 | Runtime health and quality commands |
| Runtime platform matrix, started by hand | Apple Silicon, Linux + NVIDIA (self-hosted) | 3.11 | The same commands |

Database-backed tests run against ArangoDB 3.12: see [Testing](../TESTING.md).

---

## Optional Dependency Groups

Install only what you need:

```bash
pip install arango-entity-resolution          # core only
pip install arango-entity-resolution[ml]      # + sentence-transformers, torch
pip install arango-entity-resolution[onnx]    # + onnxruntime
pip install arango-entity-resolution[sparse]  # + scipy (sparse clustering)
pip install arango-entity-resolution[llm]     # + litellm
pip install arango-entity-resolution[mcp]     # + MCP server
pip install arango-entity-resolution[ui]      # + steward Workbench (FastAPI)
pip install arango-entity-resolution[onnx-export]  # + ONNX model export
pip install arango-entity-resolution[ml,llm]  # combine extras
```
