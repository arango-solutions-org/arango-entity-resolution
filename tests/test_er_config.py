"""
Unit Tests for ER Configuration System

Comprehensive tests for ERPipelineConfig and related configuration classes.
"""

import pytest
import sys
import os
import tempfile
from pathlib import Path

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from entity_resolution.config.er_config import (
    ERPipelineConfig,
    BlockingConfig,
    SimilarityConfig,
    ClusteringConfig,
    EmbeddingConfig,
    ActiveLearningConfig,
)


class TestBlockingConfig:
    """Test cases for BlockingConfig."""
    
    def test_initialization_defaults(self):
        """Test initialization with defaults."""
        config = BlockingConfig()
        
        assert config.strategy == 'exact'
        assert config.max_block_size == 100
        assert config.min_block_size == 2
        assert config.fields == []
    
    def test_initialization_custom(self):
        """Test initialization with custom values."""
        config = BlockingConfig(
            strategy='bm25',
            max_block_size=50,
            min_block_size=3,
            fields=[{'name': 'field1'}]
        )
        
        assert config.strategy == 'bm25'
        assert config.max_block_size == 50
        assert config.min_block_size == 3
        assert len(config.fields) == 1
    
    def test_from_dict(self):
        """Test creation from dictionary."""
        config_dict = {
            'strategy': 'arangosearch',
            'max_block_size': 200,
            'min_block_size': 2,
            'fields': []
        }
        
        config = BlockingConfig.from_dict(config_dict)
        
        assert config.strategy == 'arangosearch'
        assert config.max_block_size == 200
    
    def test_to_dict(self):
        """Test conversion to dictionary."""
        config = BlockingConfig(
            strategy='exact',
            max_block_size=100
        )
        
        config_dict = config.to_dict()
        
        assert config_dict['strategy'] == 'exact'
        assert config_dict['max_block_size'] == 100

    def test_from_dict_vector_fields(self):
        config = BlockingConfig.from_dict({
            'strategy': 'vector',
            'embedding_field': 'embedding_vector_fine',
            'similarity_threshold': 0.82,
            'limit_per_entity': 15,
        })
        assert config.strategy == 'vector'
        assert config.embedding_field == 'embedding_vector_fine'
        assert config.similarity_threshold == 0.82
        assert config.limit_per_entity == 15

    def test_from_dict_lsh_fields(self):
        config = BlockingConfig.from_dict({
            'strategy': 'lsh',
            'num_hash_tables': 12,
            'num_hyperplanes': 10,
            'random_seed': 7,
        })
        assert config.strategy == 'lsh'
        assert config.num_hash_tables == 12
        assert config.num_hyperplanes == 10
        assert config.random_seed == 7


class TestSimilarityConfig:
    """Test cases for SimilarityConfig."""
    
    def test_initialization_defaults(self):
        """Test initialization with defaults."""
        from entity_resolution.utils.constants import DEFAULT_SIMILARITY_THRESHOLD, DEFAULT_BATCH_SIZE
        
        config = SimilarityConfig()
        
        assert config.algorithm == 'jaro_winkler'
        assert config.threshold == DEFAULT_SIMILARITY_THRESHOLD  # 0.75
        assert config.batch_size == DEFAULT_BATCH_SIZE  # 5000
        assert config.field_weights == {}
        assert config.transformers == {}
    
    def test_from_dict(self):
        """Test creation from dictionary."""
        config_dict = {
            'algorithm': 'levenshtein',
            'threshold': 0.8,
            'batch_size': 1000,
            'field_weights': {'name': 0.5, 'address': 0.5},
            'transformers': {'phone': ['digits_only']},
        }
        
        config = SimilarityConfig.from_dict(config_dict)
        
        assert config.algorithm == 'levenshtein'
        assert config.threshold == 0.8
        assert config.field_weights['name'] == 0.5
        assert config.transformers['phone'] == ['digits_only']

    def test_to_dict_includes_transformers(self):
        """Test transformer config round-trips."""
        config = SimilarityConfig(
            field_weights={'name': 1.0},
            transformers={'state': ['state_code']},
        )

        config_dict = config.to_dict()

        assert config_dict['transformers'] == {'state': ['state_code']}


class TestClusteringConfig:
    """Test cases for ClusteringConfig."""
    
    def test_initialization_defaults(self):
        """Test initialization with defaults."""
        config = ClusteringConfig()

        assert config.algorithm == 'wcc'
        assert config.min_cluster_size == 2
        assert config.store_results is True
        assert config.backend == 'auto'
    
    def test_from_dict(self):
        """Test creation from dictionary."""
        config_dict = {
            'algorithm': 'wcc',
            'min_cluster_size': 3,
            'store_results': False,
            'wcc_algorithm': 'aql_graph'
        }
        
        config = ClusteringConfig.from_dict(config_dict)
        
        assert config.min_cluster_size == 3
        assert config.store_results is False
        assert config.wcc_algorithm == 'aql_graph'


class TestEmbeddingConfig:
    """Test cases for EmbeddingConfig."""

    def test_initialization_defaults(self):
        config = EmbeddingConfig()
        assert config.model_name == 'all-MiniLM-L6-v2'
        assert config.runtime == 'pytorch'
        assert config.device == 'auto'
        assert config.provider == 'cpu'
        assert config.provider_options == {}
        assert config.onnx_model_path is None
        assert config.startup_mode == 'permissive'
        assert config.coreml_use_basic_optimizations is True
        assert config.coreml_warmup_runs == 10
        assert config.coreml_max_p95_latency_ms == 65.0
        assert config.coreml_warmup_batch_size == 8
        assert config.coreml_warmup_seq_len == 128

    def test_from_dict_with_runtime_provider(self):
        config = EmbeddingConfig.from_dict({
            'model_name': 'my-model',
            'runtime': 'onnxruntime',
            'provider': 'auto',
            'provider_options': {'arena_extend_strategy': 'kSameAsRequested'},
            'onnx_model_path': '/tmp/model.onnx',
            'batch_size': 64,
        })
        assert config.runtime == 'onnxruntime'
        assert config.provider == 'auto'
        assert config.provider_options['arena_extend_strategy'] == 'kSameAsRequested'
        assert config.onnx_model_path == '/tmp/model.onnx'
        assert config.batch_size == 64

    def test_to_dict_roundtrip_includes_new_fields(self):
        config = EmbeddingConfig(
            runtime='onnxruntime',
            provider='cuda',
            provider_options={'foo': 'bar'},
            onnx_model_path='/models/embed.onnx',
            startup_mode='strict',
        )
        out = config.to_dict()
        assert out['runtime'] == 'onnxruntime'
        assert out['provider'] == 'cuda'
        assert out['provider_options'] == {'foo': 'bar'}
        assert out['onnx_model_path'] == '/models/embed.onnx'
        assert out['startup_mode'] == 'strict'
        assert out['coreml_use_basic_optimizations'] is True
        assert out['coreml_warmup_runs'] == 10
        assert out['coreml_max_p95_latency_ms'] == 65.0

    def test_validate_accepts_auto_and_mps(self):
        config = EmbeddingConfig(device='auto')
        assert config.validate() == []
        config = EmbeddingConfig(device='mps')
        assert config.validate() == []

    def test_validate_rejects_onnxruntime_without_model_path(self):
        config = EmbeddingConfig(runtime='onnxruntime')
        errors = config.validate()
        assert any('onnx_model_path' in e for e in errors)

    def test_validate_rejects_unknown_startup_mode(self):
        config = EmbeddingConfig(startup_mode='hard_fail')
        errors = config.validate()
        assert any('startup_mode' in e for e in errors)

    def test_validate_rejects_invalid_coreml_warmup_settings(self):
        config = EmbeddingConfig(
            coreml_warmup_runs=-1,
            coreml_max_p95_latency_ms=0,
            coreml_warmup_batch_size=0,
            coreml_warmup_seq_len=0,
        )
        errors = config.validate()
        assert any('coreml_warmup_runs' in e for e in errors)
        assert any('coreml_max_p95_latency_ms' in e for e in errors)
        assert any('coreml_warmup_batch_size' in e for e in errors)
        assert any('coreml_warmup_seq_len' in e for e in errors)


class TestActiveLearningConfig:
    """Test cases for ActiveLearningConfig."""

    def test_initialization_defaults(self):
        config = ActiveLearningConfig()
        assert config.enabled is False
        assert config.refresh_every == 100
        assert config.low_threshold == 0.55
        assert config.high_threshold == 0.80

    def test_from_dict(self):
        config = ActiveLearningConfig.from_dict({
            'enabled': True,
            'feedback_collection': 'companies_feedback',
            'refresh_every': 5,
            'model': 'openrouter/test',
            'low_threshold': 0.6,
            'high_threshold': 0.82,
        })
        assert config.enabled is True
        assert config.feedback_collection == 'companies_feedback'
        assert config.refresh_every == 5
        assert config.model == 'openrouter/test'

    def test_validate_invalid_thresholds(self):
        config = ActiveLearningConfig(enabled=True, low_threshold=0.85, high_threshold=0.80)
        errors = config.validate()
        assert any('low_threshold' in e for e in errors)


class TestERPipelineConfig:
    """Test cases for ERPipelineConfig."""
    
    def test_initialization(self):
        """Test basic initialization."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses'
        )
        
        assert config.entity_type == 'address'
        assert config.collection_name == 'addresses'
        assert config.edge_collection == 'addresses_similarity_edges'
        assert config.cluster_collection == 'addresses_clusters'
        assert isinstance(config.blocking, BlockingConfig)
        assert isinstance(config.similarity, SimilarityConfig)
        assert isinstance(config.clustering, ClusteringConfig)
    
    def test_from_dict_simple(self):
        """Test creation from simple dictionary."""
        config_dict = {
            'entity_type': 'person',
            'collection_name': 'people',
            'edge_collection': 'person_sameAs'
        }
        
        config = ERPipelineConfig.from_dict(config_dict)
        
        assert config.entity_type == 'person'
        assert config.collection_name == 'people'
        assert config.edge_collection == 'person_sameAs'
    
    def test_from_dict_nested(self):
        """Test creation from nested dictionary (with 'entity_resolution' key)."""
        config_dict = {
            'entity_resolution': {
                'entity_type': 'company',
                'collection_name': 'companies',
                'blocking': {
                    'strategy': 'exact',
                    'max_block_size': 100
                },
                'similarity': {
                    'algorithm': 'jaro_winkler',
                    'threshold': 0.75,
                    'transformers': {
                        'phone': ['digits_only']
                    }
                },
                'active_learning': {
                    'enabled': True,
                    'refresh_every': 10,
                }
            }
        }
        
        config = ERPipelineConfig.from_dict(config_dict)
        
        assert config.entity_type == 'company'
        assert config.blocking.strategy == 'exact'
        assert config.similarity.algorithm == 'jaro_winkler'
        assert config.similarity.transformers['phone'] == ['digits_only']
        assert config.active_learning.enabled is True
        assert config.active_learning.refresh_every == 10
    
    def test_from_yaml(self):
        """Test loading from YAML file."""
        yaml_content = """
entity_resolution:
  entity_type: "address"
  collection_name: "addresses"
  edge_collection: "address_sameAs"
  blocking:
    strategy: "arangosearch"
    max_block_size: 100
  similarity:
    algorithm: "jaro_winkler"
    threshold: 0.75
    field_weights:
      street: 0.5
      city: 0.3
"""
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            f.write(yaml_content)
            temp_path = f.name
        
        try:
            config = ERPipelineConfig.from_yaml(temp_path)
            
            assert config.entity_type == 'address'
            assert config.collection_name == 'addresses'
            assert config.blocking.strategy == 'arangosearch'
            assert config.similarity.field_weights['street'] == 0.5
        finally:
            os.unlink(temp_path)
    
    def test_from_yaml_file_not_found(self):
        """Test error when YAML file doesn't exist."""
        with pytest.raises(FileNotFoundError):
            ERPipelineConfig.from_yaml('/nonexistent/path/config.yaml')
    
    def test_validate_valid_config(self):
        """Test validation of valid configuration."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses',
            blocking=BlockingConfig(max_block_size=100, min_block_size=2),
            similarity=SimilarityConfig(threshold=0.75),
            clustering=ClusteringConfig(min_cluster_size=2)
        )
        
        errors = config.validate()
        assert len(errors) == 0
    
    def test_validate_invalid_blocking(self):
        """Test validation catches invalid blocking config."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses',
            blocking=BlockingConfig(max_block_size=10, min_block_size=20)  # Invalid
        )
        
        errors = config.validate()
        assert len(errors) > 0
        assert any('max_block_size' in e for e in errors)
    
    def test_validate_invalid_threshold(self):
        """Test validation catches invalid similarity threshold."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses',
            similarity=SimilarityConfig(threshold=1.5)  # Invalid (> 1.0)
        )
        
        errors = config.validate()
        assert len(errors) > 0
        assert any('threshold' in e for e in errors)

    def test_validate_invalid_transformers(self):
        """Test validation catches invalid transformer container types."""
        config = ERPipelineConfig(
            entity_type='company',
            collection_name='companies',
            similarity=SimilarityConfig(transformers={'phone': 123}),
        )

        errors = config.validate()
        assert any('similarity.transformers' in e for e in errors)
    
    def test_validate_invalid_algorithm(self):
        """Test validation catches invalid algorithm."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses',
            similarity=SimilarityConfig(algorithm='invalid_algorithm')
        )
        
        errors = config.validate()
        assert len(errors) > 0
        assert any('algorithm' in e for e in errors)

    def test_validate_accepts_vector_and_lsh_blocking(self):
        vector_cfg = ERPipelineConfig(
            entity_type='company',
            collection_name='companies',
            blocking=BlockingConfig(strategy='vector'),
        )
        assert vector_cfg.validate() == []

        lsh_cfg = ERPipelineConfig(
            entity_type='company',
            collection_name='companies',
            blocking=BlockingConfig(strategy='lsh'),
        )
        assert lsh_cfg.validate() == []
    
    def test_to_dict(self):
        """Test conversion to dictionary."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses'
        )
        
        config_dict = config.to_dict()
        
        assert 'entity_resolution' in config_dict
        assert config_dict['entity_resolution']['entity_type'] == 'address'
        assert config_dict['entity_resolution']['collection_name'] == 'addresses'

    def test_to_dict_includes_active_learning(self):
        config = ERPipelineConfig(
            entity_type='company',
            collection_name='companies',
            active_learning=ActiveLearningConfig(enabled=True, refresh_every=5),
        )
        config_dict = config.to_dict()
        assert config_dict['entity_resolution']['active_learning']['enabled'] is True
        assert config_dict['entity_resolution']['active_learning']['refresh_every'] == 5
    
    def test_to_yaml(self):
        """Test conversion to YAML."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses'
        )
        
        yaml_str = config.to_yaml()
        
        assert 'entity_resolution' in yaml_str
        assert 'address' in yaml_str
        assert 'addresses' in yaml_str
    
    def test_to_yaml_file_output(self):
        """Test writing YAML to file."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses'
        )
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            temp_path = f.name
        
        try:
            yaml_str = config.to_yaml(output_path=temp_path)
            
            assert Path(temp_path).exists()
            assert 'entity_resolution' in yaml_str
            
            # Verify we can read it back
            loaded_config = ERPipelineConfig.from_yaml(temp_path)
            assert loaded_config.entity_type == 'address'
        finally:
            if Path(temp_path).exists():
                os.unlink(temp_path)
    
    def test_repr(self):
        """Test string representation."""
        config = ERPipelineConfig(
            entity_type='address',
            collection_name='addresses'
        )
        
        repr_str = repr(config)
        assert 'ERPipelineConfig' in repr_str
        assert 'address' in repr_str


if __name__ == '__main__':
    pytest.main([__file__, '-v'])

