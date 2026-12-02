"""
Base blocking strategy class.

All blocking strategies inherit from this abstract base class to ensure
consistent API and behavior.
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, Callable
from arango.database import StandardDatabase
import time
from datetime import datetime

from ..utils.aql_builders import build_aql_filter_conditions, validate_field_filters
from ..utils.validation import validate_collection_name, validate_field_name


class BlockingStrategy(ABC):
    """
    Abstract base class for all blocking strategies.
    
    A blocking strategy generates candidate pairs of documents that are likely
    to represent the same entity. Different strategies use different criteria
    to identify candidates (e.g., exact field matches, fuzzy matching, etc.).
    
    All blocking strategies should:
    - Accept database and collection as configuration
    - Provide configurable filters
    - Return standardized candidate pair format
    - Track statistics about the blocking process
    """
    
    def __init__(
        self,
        db: StandardDatabase,
        collection: str,
        filters: Optional[Dict[str, Dict[str, Any]]] = None
    ):
        """
        Initialize base blocking strategy.
        
        Args:
            db: ArangoDB database connection
            collection: Source collection name to generate candidates from
            filters: Optional filters to apply to documents before blocking.
                Format: {
                    "field_name": {
                        "not_null": True,
                        "not_equal": ["value1", "value2"],
                        "min_length": 5,
                        "max_length": 100,
                        "equals": "value",
                        "contains": "substring",
                        "regex": "pattern",
                        "in": ["a", "b"]
                    }
                }
                Filters restrict *both* documents of every candidate pair.
                An unknown operator raises here, at construction, rather than
                being skipped when the query is built.
        """
        self.db = db
        self.collection = validate_collection_name(collection)
        self.filters = validate_field_filters(filters) or {}
        
        # Statistics tracking
        self._stats = {
            'total_pairs': 0,
            'execution_time_seconds': 0.0,
            'strategy_name': self.__class__.__name__,
            'timestamp': None
        }
    
    @abstractmethod
    def generate_candidates(self) -> List[Dict[str, Any]]:
        """
        Generate candidate pairs using this blocking strategy.
        
        This method must be implemented by all concrete blocking strategies.
        
        Returns:
            List of candidate pairs with metadata. Each pair should include:
            {
                "doc1_key": str,  # Key of first document
                "doc2_key": str,  # Key of second document
                # Additional strategy-specific metadata
            }
        
        Raises:
            NotImplementedError: If subclass doesn't implement this method
        """
        raise NotImplementedError("Subclasses must implement generate_candidates()")
    
    def get_statistics(self) -> Dict[str, Any]:
        """
        Get statistics about the most recent blocking operation.
        
        Returns:
            Dictionary containing:
            - total_pairs: Number of candidate pairs generated
            - execution_time_seconds: Time taken to generate pairs
            - strategy_name: Name of the blocking strategy used
            - timestamp: When the blocking was performed
            - Additional strategy-specific statistics
        """
        return self._stats.copy()
    
    def _build_filter_conditions(
        self,
        field_filters: Dict[str, Any],
        field_ref_fn: Optional[Callable[[str], str]] = None,
    ) -> tuple[list[str], dict[str, Any]]:
        """
        Build AQL filter conditions from filter specification.

        This is the single, canonical filter builder shared by all blocking
        strategies. Subclasses customize only the AQL field reference (e.g. a
        ``node.`` prefix, or a computed-field alias) via ``field_ref_fn``.

        Args:
            field_filters: Filter specifications for fields.
            field_ref_fn: Optional callable mapping a field name to its AQL
                reference. Defaults to ``d.<field>``.

        Returns:
            A 2-tuple of:
            - List of AQL filter condition strings (may reference ``@var`` placeholders)
            - Dict of bind variables to merge into the caller's ``bind_vars``

        Security note (C2):
            All string values are placed into bind variables rather than
            being interpolated directly into the query string, which prevents
            AQL injection attacks.
        """
        return build_aql_filter_conditions(
            field_filters, var_name="d", field_ref_fn=field_ref_fn, bind_var_prefix="filter",
        )

    def _estimate_blocks_processed(self, pairs: List[Dict[str, Any]]) -> int:
        """
        Estimate the number of blocks processed from generated pairs.

        Groups pairs by their ``blocking_keys`` signature. Shared by blocking
        strategies that record ``blocking_keys`` on each pair.
        """
        if not pairs:
            return 0
        block_signatures = set()
        for pair in pairs:
            if 'blocking_keys' in pair:
                keys = tuple(sorted(pair['blocking_keys'].items()))
                block_signatures.add(keys)
        return len(block_signatures)

    
    def _update_statistics(self, pairs: List[Dict[str, Any]], execution_time: float):
        """
        Update internal statistics after candidate generation.
        
        Args:
            pairs: List of generated candidate pairs
            execution_time: Time taken to generate pairs (seconds)
        """
        self._stats.update({
            'total_pairs': len(pairs),
            'execution_time_seconds': round(execution_time, 2),
            'timestamp': datetime.now().isoformat()
        })
    
    def _normalize_pairs(
        self,
        pairs: List[Dict[str, Any]],
        key1_field: str = 'doc1_key',
        key2_field: str = 'doc2_key'
    ) -> List[Dict[str, Any]]:
        """
        Normalize candidate pairs to ensure doc1_key < doc2_key.

        This prevents duplicate pairs like (A, B) and (B, A), and drops
        self-pairs (A, A).

        A self-pair is never a meaningful candidate: a record compared with
        itself scores 1.0, which then creates a self-loop edge and inflates
        cluster quality metrics. Strategies can produce them legitimately —
        ``graph_traversal_blocking`` does so whenever two parallel edges connect
        the same entity to the same intermediate node (a company listed twice
        against one phone number), which is ordinary dirty data.

        Args:
            pairs: List of candidate pairs
            key1_field: Field name for first document key
            key2_field: Field name for second document key

        Returns:
            Normalized pairs where doc1_key < doc2_key, self-pairs removed
        """
        normalized = []
        seen = set()
        
        for pair in pairs:
            key1 = pair.get(key1_field)
            key2 = pair.get(key2_field)
            
            if not key1 or not key2:
                continue

            # A record is not a candidate match for itself.
            if key1 == key2:
                continue

            # Ensure key1 < key2 for consistency
            if key1 > key2:
                key1, key2 = key2, key1
            
            # Skip duplicates
            pair_tuple = (key1, key2)
            if pair_tuple in seen:
                continue
            seen.add(pair_tuple)
            
            # Create normalized pair
            normalized_pair = pair.copy()
            normalized_pair[key1_field] = key1
            normalized_pair[key2_field] = key2
            normalized.append(normalized_pair)
        
        return normalized
    
    def __repr__(self) -> str:
        """String representation of the strategy."""
        return f"{self.__class__.__name__}(collection='{self.collection}')"

