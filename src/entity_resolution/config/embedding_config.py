"""``embedding:`` in pipeline config: the embedding model and its runtime."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class EmbeddingConfig:
    """Embedding configuration for vector-based blocking."""
    
    def __init__(
        self,
        model_name: str = 'all-MiniLM-L6-v2',
        runtime: str = 'pytorch',
        device: str = 'auto',
        provider: str = 'cpu',
        provider_options: Optional[Dict[str, Any]] = None,
        onnx_model_path: Optional[str] = None,
        startup_mode: str = 'permissive',
        coreml_use_basic_optimizations: bool = True,
        coreml_warmup_runs: int = 10,
        coreml_max_p95_latency_ms: float = 65.0,
        coreml_warmup_batch_size: int = 8,
        coreml_warmup_seq_len: int = 128,
        embedding_field: str = 'embedding_vector',
        multi_resolution_mode: bool = False,
        coarse_model_name: Optional[str] = None,
        fine_model_name: Optional[str] = None,
        embedding_field_coarse: str = 'embedding_vector_coarse',
        embedding_field_fine: str = 'embedding_vector_fine',
        profile: str = 'default',
        batch_size: int = 32,
        max_batch_size: Optional[int] = None,
    ):
        """
        Initialize embedding configuration.
        
        Args:
            model_name: Sentence-transformers model name (legacy mode or fine model)
            runtime: Embedding runtime ('pytorch' or 'onnxruntime')
            device: Device for pytorch inference ('cpu', 'cuda', 'mps', or 'auto').
                Default changed to 'auto' in 3.4.0 (MPS/CUDA parity confirmed in 3.3.0).
            provider: Provider for onnxruntime ('cpu', 'coreml', 'cuda', 'tensorrt', or 'auto')
            provider_options: Optional provider-specific options for onnxruntime
            onnx_model_path: Optional path to ONNX model artifact when using onnxruntime
            startup_mode: Runtime startup policy ('permissive' or 'strict')
            coreml_use_basic_optimizations: Use ORT_ENABLE_BASIC for CoreML sessions
            coreml_warmup_runs: Number of warmup inference probes for CoreML
            coreml_max_p95_latency_ms: Warmup p95 threshold that triggers CPU fallback
            coreml_warmup_batch_size: Warmup batch size used for synthetic CoreML probes
            coreml_warmup_seq_len: Warmup sequence length used for synthetic CoreML probes
            embedding_field: Field name for storing embeddings (legacy mode)
            multi_resolution_mode: Enable multi-resolution embeddings (coarse + fine)
            coarse_model_name: Model name for coarse embeddings (required if multi_resolution_mode=True)
            fine_model_name: Model name for fine embeddings (defaults to model_name if None)
            embedding_field_coarse: Field name for coarse embeddings
            embedding_field_fine: Field name for fine embeddings
            profile: Profile name for metadata tracking
            batch_size: Batch size for embedding generation
            max_batch_size: Hard ceiling for batch size to prevent OOM on GPU devices
        """
        self.model_name = model_name
        self.runtime = runtime
        self.device = device
        self.provider = provider
        self.provider_options = provider_options or {}
        self.onnx_model_path = onnx_model_path
        self.startup_mode = startup_mode
        self.coreml_use_basic_optimizations = coreml_use_basic_optimizations
        self.coreml_warmup_runs = coreml_warmup_runs
        self.coreml_max_p95_latency_ms = coreml_max_p95_latency_ms
        self.coreml_warmup_batch_size = coreml_warmup_batch_size
        self.coreml_warmup_seq_len = coreml_warmup_seq_len
        self.embedding_field = embedding_field
        self.multi_resolution_mode = multi_resolution_mode
        self.coarse_model_name = coarse_model_name
        self.fine_model_name = fine_model_name
        self.embedding_field_coarse = embedding_field_coarse
        self.embedding_field_fine = embedding_field_fine
        self.profile = profile
        self.batch_size = batch_size
        self.max_batch_size = max_batch_size
    
    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'EmbeddingConfig':
        """Create from dictionary."""
        return cls(
            model_name=config_dict.get('model_name', 'all-MiniLM-L6-v2'),
            runtime=config_dict.get('runtime', 'pytorch'),
            device=config_dict.get('device', 'auto'),
            provider=config_dict.get('provider', 'cpu'),
            provider_options=config_dict.get('provider_options', {}),
            onnx_model_path=config_dict.get('onnx_model_path'),
            startup_mode=config_dict.get('startup_mode', 'permissive'),
            coreml_use_basic_optimizations=config_dict.get('coreml_use_basic_optimizations', True),
            coreml_warmup_runs=config_dict.get('coreml_warmup_runs', 10),
            coreml_max_p95_latency_ms=config_dict.get('coreml_max_p95_latency_ms', 65.0),
            coreml_warmup_batch_size=config_dict.get('coreml_warmup_batch_size', 8),
            coreml_warmup_seq_len=config_dict.get('coreml_warmup_seq_len', 128),
            embedding_field=config_dict.get('embedding_field', 'embedding_vector'),
            multi_resolution_mode=config_dict.get('multi_resolution_mode', False),
            coarse_model_name=config_dict.get('coarse_model_name'),
            fine_model_name=config_dict.get('fine_model_name'),
            embedding_field_coarse=config_dict.get('embedding_field_coarse', 'embedding_vector_coarse'),
            embedding_field_fine=config_dict.get('embedding_field_fine', 'embedding_vector_fine'),
            profile=config_dict.get('profile', 'default'),
            batch_size=config_dict.get('batch_size', 32),
            max_batch_size=config_dict.get('max_batch_size'),
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result = {
            'model_name': self.model_name,
            'runtime': self.runtime,
            'device': self.device,
            'provider': self.provider,
            'provider_options': self.provider_options,
            'startup_mode': self.startup_mode,
            'coreml_use_basic_optimizations': self.coreml_use_basic_optimizations,
            'coreml_warmup_runs': self.coreml_warmup_runs,
            'coreml_max_p95_latency_ms': self.coreml_max_p95_latency_ms,
            'coreml_warmup_batch_size': self.coreml_warmup_batch_size,
            'coreml_warmup_seq_len': self.coreml_warmup_seq_len,
            'embedding_field': self.embedding_field,
            'multi_resolution_mode': self.multi_resolution_mode,
            'profile': self.profile,
            'batch_size': self.batch_size,
        }
        if self.max_batch_size is not None:
            result['max_batch_size'] = self.max_batch_size
        if self.onnx_model_path is not None:
            result['onnx_model_path'] = self.onnx_model_path
        
        if self.multi_resolution_mode:
            result.update({
                'coarse_model_name': self.coarse_model_name,
                'fine_model_name': self.fine_model_name,
                'embedding_field_coarse': self.embedding_field_coarse,
                'embedding_field_fine': self.embedding_field_fine
            })
        
        return result
    
    def validate(self) -> List[str]:
        """
        Validate embedding configuration.
        
        Returns:
            List of validation errors (empty if valid)
        """
        errors = []
        
        if self.multi_resolution_mode:
            if not self.coarse_model_name:
                errors.append(
                    "coarse_model_name is required when multi_resolution_mode=True"
                )
        
        if self.device not in ('cpu', 'cuda', 'mps', 'auto'):
            errors.append(
                "device must be 'cpu', 'cuda', 'mps', or 'auto', "
                f"got: {self.device}"
            )

        if self.runtime not in ('pytorch', 'onnxruntime'):
            errors.append(
                "runtime must be 'pytorch' or 'onnxruntime', "
                f"got: {self.runtime}"
            )

        if self.provider not in ('cpu', 'coreml', 'cuda', 'tensorrt', 'auto'):
            errors.append(
                "provider must be 'cpu', 'coreml', 'cuda', 'tensorrt', or 'auto', "
                f"got: {self.provider}"
            )

        if not isinstance(self.provider_options, dict):
            errors.append("provider_options must be a dictionary")

        if self.runtime == 'onnxruntime' and not self.onnx_model_path:
            errors.append("onnx_model_path is required when runtime == 'onnxruntime'")

        if self.startup_mode not in ('permissive', 'strict'):
            errors.append(
                "startup_mode must be 'permissive' or 'strict', "
                f"got: {self.startup_mode}"
            )
        if self.coreml_warmup_runs < 0:
            errors.append(
                f"coreml_warmup_runs must be >= 0, got: {self.coreml_warmup_runs}"
            )
        if self.coreml_max_p95_latency_ms <= 0:
            errors.append(
                "coreml_max_p95_latency_ms must be > 0, "
                f"got: {self.coreml_max_p95_latency_ms}"
            )
        if self.coreml_warmup_batch_size < 1:
            errors.append(
                f"coreml_warmup_batch_size must be >= 1, got: {self.coreml_warmup_batch_size}"
            )
        if self.coreml_warmup_seq_len < 1:
            errors.append(
                f"coreml_warmup_seq_len must be >= 1, got: {self.coreml_warmup_seq_len}"
            )
        
        if self.batch_size < 1:
            errors.append(f"batch_size must be >= 1, got: {self.batch_size}")
        if self.max_batch_size is not None and self.max_batch_size < 1:
            errors.append(f"max_batch_size must be >= 1, got: {self.max_batch_size}")
        
        return errors
