"""
Batch similarity computation service.

This service efficiently computes similarity scores for candidate pairs by:
1. Batch fetching all required documents (reduces queries from 100K+ to ~10-15)
2. Computing similarities in-memory using fast algorithms
3. Supporting multiple similarity algorithms (Jaro-Winkler, Levenshtein, etc.)
4. Providing progress tracking for long-running operations

Performance: ~100K+ pairs/second for Jaro-Winkler
"""

import logging
from typing import List, Dict, Any, Optional, Tuple, Callable, Union
from arango.database import StandardDatabase
import time
from datetime import datetime

logger = logging.getLogger(__name__)

from ..similarity.weighted_field_similarity import WeightedFieldSimilarity
from ..utils.validation import validate_collection_name, validate_field_name
from ..utils.constants import DEFAULT_SIMILARITY_THRESHOLD, DEFAULT_BATCH_SIZE


class BatchSimilarityService:
    """
    Batch similarity computation with optimized document fetching.
    
    Fetches all required documents in batches, then computes similarities
    in-memory. This dramatically reduces network overhead compared to
    per-pair queries.
    
    Supported algorithms:
    - jaro_winkler: Best for names and addresses (jellyfish)
    - levenshtein: Edit distance (rapidfuzz)
    - jaccard: Set-based similarity
    - custom: Provide your own callable
    
    Performance: ~100K+ pairs/second for Jaro-Winkler
    
    Example:
        ```python
        service = BatchSimilarityService(
            db=db,
            collection="companies",
            field_weights={
                "company_name": 0.4,
                "ceo_name": 0.3,
                "address": 0.2,
                "city": 0.1
            },
            similarity_algorithm="jaro_winkler"
        )
        
        matches = service.compute_similarities(
            candidate_pairs=[(\"123\", \"456\"), (\"789\", \"012\")],
            threshold=0.75
        )
        ```
    """
    
    def __init__(
        self,
        db: StandardDatabase,
        collection: str,
        field_weights: Dict[str, float],
        similarity_algorithm: Union[str, Callable[[str, str], float]] = "jaro_winkler",
        batch_size: int = DEFAULT_BATCH_SIZE,
        normalization_config: Optional[Dict[str, Any]] = None,
        field_transformers: Optional[Dict[str, Any]] = None,
        field_algorithms: Optional[Dict[str, str]] = None,
        field_policies: Optional[Dict[str, str]] = None,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        scoring_method: str = "weighted_heuristic",
        fs_scorer: Optional[Any] = None,
        graph_context: Optional[Any] = None,
    ):
        """
        Initialize batch similarity service.
        
        Args:
            db: ArangoDB database connection
            collection: Source collection name
            field_weights: Field names and their weights in similarity calculation.
                Example: {"name": 0.4, "address": 0.3, "city": 0.3}
                Weights should sum to 1.0 but will be normalized if not.
            similarity_algorithm: Algorithm name or callable:
                - "jaro_winkler" (default, requires jellyfish)
                - "levenshtein" (requires python-Levenshtein)
                - "jaccard" (built-in)
                - Custom callable: (str1, str2) -> float (0.0-1.0)
            batch_size: Documents to fetch per query. Default DEFAULT_BATCH_SIZE (5000).
            normalization_config: Field normalization options:
                {
                    "strip": True,           # Remove leading/trailing whitespace
                    "case": "upper",         # "upper", "lower", or None
                    "remove_punctuation": False,
                    "remove_extra_whitespace": True
                }
                Default: {"strip": True, "case": "upper", "remove_extra_whitespace": True}
            field_transformers: Optional per-field transformer chains applied before
                normalization_config.
            progress_callback: Optional callback(current, total) for progress updates
        
        Raises:
            ValueError: If configuration is invalid
            ImportError: If required algorithm library not available
        """
        self.db = db
        # Validate collection name to prevent AQL injection
        self.collection = validate_collection_name(collection)
        # Validate all field names to prevent AQL injection
        for field in field_weights.keys():
            validate_field_name(field)
        # Store original weights for reference, but use normalized for computation
        self.field_weights = self._normalize_weights(field_weights)
        self.batch_size = batch_size
        self.progress_callback = progress_callback
        self.field_transformers = field_transformers or {}
        
        # Defaults live in WeightedFieldSimilarity; only overrides are passed.
        self.normalization_config = dict(normalization_config or {})
        
        # Graph features named in field_weights (graph_<relation>,
        # graph_context, ...) are pair-level scores from the neighbour cache,
        # not document attributes; they used to reach the score only under
        # Fellegi-Sunter. They are weighted alongside the attributes.
        produced = set(graph_context.feature_field_names()) if graph_context is not None else set()
        self.graph_fields = [f for f in self.field_weights if f in produced]

        # Create WeightedFieldSimilarity instance for similarity computation
        # Note: We normalize weights here, so pass normalize=False to WeightedFieldSimilarity
        normalized_weights = {
            f: w for f, w in self._normalize_weights(field_weights).items()
            if f not in self.graph_fields
        }
        self.similarity_computer = WeightedFieldSimilarity(
            field_weights=normalized_weights,
            algorithm=similarity_algorithm,
            normalize=False,  # Already normalized above
            handle_nulls='skip',
            normalization_config=self.normalization_config,
            field_transformers=self.field_transformers,
            field_algorithms=field_algorithms,
            field_policies=field_policies,
        ) if normalized_weights else None
        self.algorithm_name = similarity_algorithm if isinstance(similarity_algorithm, str) else "custom"

        # Scoring method: "weighted_heuristic" (default, weighted 0-1 average) or
        # "fellegi_sunter" (calibrated posterior from learned m/u via fs_scorer).
        if scoring_method not in ("weighted_heuristic", "fellegi_sunter"):
            raise ValueError(
                f"scoring_method must be 'weighted_heuristic' or 'fellegi_sunter', got {scoring_method!r}"
            )
        if scoring_method == "fellegi_sunter" and fs_scorer is None:
            raise ValueError("scoring_method='fellegi_sunter' requires an fs_scorer")
        self.scoring_method = scoring_method
        self.fs_scorer = fs_scorer
        # Optional GraphContextSimilarity (plan 3.1): augments the detailed
        # comparison vector with batched relationship features.
        self.graph_context = graph_context

        # Statistics tracking
        self._stats = {
            'pairs_processed': 0,
            'pairs_above_threshold': 0,
            'documents_cached': 0,
            'batch_count': 0,
            'execution_time_seconds': 0.0,
            'pairs_per_second': 0,
            'timestamp': None
        }
    
    def compute_similarities(
        self,
        candidate_pairs: List[Tuple[str, str]],
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        return_all: bool = False,
        neighbor_cache: Optional[Dict[str, Any]] = None,
    ) -> List[Tuple[str, str, float]]:
        """
        Compute similarities for candidate pairs.
        
        Args:
            candidate_pairs: List of (doc1_key, doc2_key) tuples
            threshold: Minimum similarity to include in results (0.0-1.0). 
                Default DEFAULT_SIMILARITY_THRESHOLD (0.75).
            return_all: If True, return all pairs even below threshold
        
        Returns:
            List of (doc1_key, doc2_key, similarity_score) tuples
            Sorted by similarity score descending
        
        Performance: ~100K+ pairs/second for Jaro-Winkler
        """
        if not candidate_pairs:
            return []
        
        start_time = time.time()
        
        # Step 1: Extract all unique document keys
        all_keys = set()
        for doc1_key, doc2_key in candidate_pairs:
            all_keys.add(doc1_key)
            all_keys.add(doc2_key)
        
        # Step 2: Batch fetch ALL documents
        doc_cache = self.batch_fetch_documents(list(all_keys))

        # Step 2b: batched relationship-feature prefetch (plan 3.1). An override
        # (plan 3.2 collective resolution) lets callers supply a cluster-augmented
        # neighbour cache instead of refetching the base graph.
        # A failed fetch raises: swallowing it scored every pair without its
        # graph evidence, and the run reported success.
        if neighbor_cache is None and self.graph_context is not None:
            neighbor_cache = self.graph_context.batch_fetch_neighbor_sets(all_keys)
        
        # Step 3: Compute similarities in-memory
        matches = []
        processed = 0
        total = len(candidate_pairs)
        
        for doc1_key, doc2_key in candidate_pairs:
            processed += 1
            
            # Progress callback
            if self.progress_callback and processed % 10000 == 0:
                self.progress_callback(processed, total)
            
            doc1 = doc_cache.get(doc1_key)
            doc2 = doc_cache.get(doc2_key)
            
            if not doc1 or not doc2:
                continue

            # Compute the pair score under the configured method.
            score = self._score_pair(doc1, doc2, doc1_key, doc2_key, neighbor_cache)

            if return_all or score >= threshold:
                matches.append((doc1_key, doc2_key, score))
        
        # Final progress callback
        if self.progress_callback:
            self.progress_callback(total, total)
        
        # Sort by score descending
        matches.sort(key=lambda x: x[2], reverse=True)
        
        # Update statistics
        execution_time = time.time() - start_time
        self._update_statistics(len(candidate_pairs), len(matches), len(doc_cache), execution_time)
        
        return matches
    
    def compute_similarities_detailed(
        self,
        candidate_pairs: List[Tuple[str, str]],
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        preserve_missing: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Compute similarities with detailed per-field scores.
        
        Args:
            candidate_pairs: List of (doc1_key, doc2_key) tuples
            threshold: Minimum similarity to include in results (0.0-1.0). 
                Default DEFAULT_SIMILARITY_THRESHOLD (0.75).
            preserve_missing: Keep unobserved per-field similarities as ``None``.
                Training code must enable this so EM can distinguish missing
                evidence from an observed disagreement. Defaults to ``False``
                for backward compatibility with float-only consumers.
        
        Returns:
            List of detailed similarity results:
            [
                {
                    "doc1_key": "123",
                    "doc2_key": "456",
                    "overall_score": 0.87,
                    "field_scores": {
                        "company_name": 0.95,
                        "ceo_name": 0.82,
                        "address": 0.78,
                        "city": 0.92
                    },
                    "weighted_score": 0.87
                },
                ...
            ]
        """
        if not candidate_pairs:
            return []
        
        start_time = time.time()
        
        # Batch fetch documents
        all_keys = set()
        for doc1_key, doc2_key in candidate_pairs:
            all_keys.add(doc1_key)
            all_keys.add(doc2_key)
        
        doc_cache = self.batch_fetch_documents(list(all_keys))

        # Batched relationship-feature prefetch (plan 3.1): one neighbour-set
        # fetch per record for the whole candidate set, joined per pair below.
        neighbor_cache = None
        if self.graph_context is not None:
            neighbor_cache = self.graph_context.batch_fetch_neighbor_sets(all_keys)

        # Compute detailed similarities
        detailed_matches = []
        processed = 0
        total = len(candidate_pairs)
        
        for doc1_key, doc2_key in candidate_pairs:
            processed += 1
            
            if self.progress_callback and processed % 10000 == 0:
                self.progress_callback(processed, total)
            
            doc1 = doc_cache.get(doc1_key)
            doc2 = doc_cache.get(doc2_key)
            
            if not doc1 or not doc2:
                continue
            
            # The score is the configured method's: this path used to return
            # the weighted average even under Fellegi-Sunter, so a caller that
            # needed field scores got a different score from the same pair.
            field_scores, score = self._pair_scores(
                doc1, doc2, doc1_key, doc2_key, neighbor_cache,
                preserve_missing=preserve_missing,
            )
            
            if score >= threshold:
                detailed_matches.append({
                    'doc1_key': doc1_key,
                    'doc2_key': doc2_key,
                    'overall_score': score,
                    'field_scores': field_scores,
                    # Kept under its historical name; it is the configured
                    # method's score, named by scoring_method.
                    'weighted_score': score,
                    'scoring_method': self.scoring_method,
                })
        
        # Final progress callback
        if self.progress_callback:
            self.progress_callback(total, total)
        
        # Sort by weighted score descending
        detailed_matches.sort(key=lambda x: x['weighted_score'], reverse=True)
        
        # Update statistics
        execution_time = time.time() - start_time
        self._update_statistics(len(candidate_pairs), len(detailed_matches), len(doc_cache), execution_time)
        
        return detailed_matches
    
    def get_statistics(self) -> Dict[str, Any]:
        """
        Get computation statistics.
        
        Returns:
            Statistics dictionary with performance metrics
        """
        return self._stats.copy()
    
    def batch_fetch_documents(self, keys: List[str]) -> Dict[str, Dict[str, Any]]:
        """
        Fetch documents in batches for efficient retrieval.
        
        Args:
            keys: List of document keys to fetch
        
        Returns:
            Dictionary mapping document keys to document data
        """
        doc_cache = {}
        batch_count = 0
        
        # Fetch in batches
        for i in range(0, len(keys), self.batch_size):
            batch = keys[i:i + self.batch_size]
            batch_count += 1
            
            # Build query to fetch only needed fields (graph features are not
            # attributes)
            fields = [f for f in self.field_weights if f not in self.graph_fields]
            # The stored value itself: `doc.f || ""` turned 0 and false into
            # "", which compared as missing, and is null-safe anyway.
            fields_str = ', '.join([f'"{f}": doc.{f}' for f in fields])
            
            query = f"""
            FOR doc IN @@collection
                FILTER doc._key IN @keys
                RETURN {{
                    _key: doc._key,
                    {fields_str}
                }}
            """
            
            try:
                cursor = self.db.aql.execute(query, bind_vars={
                    '@collection': self.collection,
                    'keys': batch,
                })
                for doc in cursor:
                    doc_cache[doc['_key']] = doc
            except Exception as e:
                # Fallback to individual fetches for this batch
                for key in batch:
                    try:
                        doc = self.db.collection(self.collection).get(key)
                        if doc:
                            doc_cache[key] = doc
                    except Exception as e:
                        logger.warning("Failed to fetch document %s from %s: %s", key, self.collection, e)
        
        self._stats['batch_count'] = batch_count
        
        return doc_cache
    
    def _score_pair(
        self,
        doc1: Dict[str, Any],
        doc2: Dict[str, Any],
        key1: Optional[str] = None,
        key2: Optional[str] = None,
        neighbor_cache: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Score a pair under the configured method.

        ``weighted_heuristic`` returns the weighted 0-1 average; ``fellegi_sunter``
        returns the calibrated posterior from learned m/u over per-field scores.
        When a graph-context + neighbour cache are supplied, relationship features
        are merged into the FS comparison vector (plan 3.1).
        """
        if self.scoring_method == "fellegi_sunter" or self.graph_fields:
            return self._pair_scores(doc1, doc2, key1, key2, neighbor_cache)[1]
        return self._compute_weighted_similarity(doc1, doc2)

    def _pair_scores(
        self,
        doc1: Dict[str, Any],
        doc2: Dict[str, Any],
        key1: Optional[str],
        key2: Optional[str],
        neighbor_cache: Optional[Dict[str, Any]],
        preserve_missing: bool = True,
    ) -> Tuple[Dict[str, Any], float]:
        """Per-field scores and the pair score, under the configured method.

        The one place a pair is scored with its detail, so the detailed and the
        plain paths cannot disagree about a pair's score.
        """
        # Unobserved fields reach the FS scorer as None so they take the null
        # level instead of a disagreement penalty.
        field_scores, weighted = self._compute_detailed_similarity(
            doc1, doc2, preserve_missing=True
        )
        if neighbor_cache is not None and self.graph_context is not None and key1 and key2:
            field_scores.update(self.graph_context.pair_features(key1, key2, neighbor_cache))
        if self.scoring_method == "fellegi_sunter":
            score = self.fs_scorer.score(field_scores, self._exact_shared_values(doc1, doc2))
        elif self.graph_fields:
            score = self._weighted_over_observed(field_scores)
        else:
            score = weighted
        if not preserve_missing:
            field_scores = {k: (0.0 if v is None else v) for k, v in field_scores.items()}
        return field_scores, score

    def _weighted_over_observed(self, field_scores: Dict[str, Any]) -> float:
        """Weighted mean over the fields that were observed, graph ones included.

        The rule attribute fields have always followed: a field with no value
        (``None``) leaves the weighting rather than scoring 0. For a graph
        relation, ``None`` means neither record has a neighbour over it.
        """
        total = weight = 0.0
        for field, w in self.field_weights.items():
            score = field_scores.get(field)
            if score is None:
                continue
            total += w * score
            weight += w
        return round(total / weight, 4) if weight else 0.0

    def _exact_shared_values(
        self, doc1: Dict[str, Any], doc2: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Fields where both records hold the identical value.

        Feeds term-frequency adjustment: knowing two records agree is less
        informative than knowing *what* they agree on, since a shared rare value
        is far stronger evidence than a shared common one.

        Raw (un-normalised) values are compared deliberately — the persisted TF
        tables are keyed on the raw values COLLECTed from the source collection,
        so a normalised key would simply miss the lookup and silently fall back
        to the unadjusted weight.
        """
        shared: Dict[str, Any] = {}
        for field in self.field_weights:
            v1 = doc1.get(field)
            if v1 is None or v1 == "":
                continue
            if v1 == doc2.get(field):
                shared[field] = v1
        return shared

    def _compute_weighted_similarity(self, doc1: Dict[str, Any], doc2: Dict[str, Any]) -> float:
        """
        Compute weighted similarity between two documents.
        
        Uses WeightedFieldSimilarity internally for consistency and maintainability.
        
        Args:
            doc1: First document
            doc2: Second document
        
        Returns:
            Weighted similarity score (0.0-1.0)
        """
        return self.similarity_computer.compute(doc1, doc2)
    
    def _compute_detailed_similarity(
        self,
        doc1: Dict[str, Any],
        doc2: Dict[str, Any],
        preserve_missing: bool = False,
    ) -> Tuple[Dict[str, float], float]:
        """
        Compute detailed per-field similarities.

        Uses WeightedFieldSimilarity internally for consistency.

        Args:
            doc1: First document
            doc2: Second document
            preserve_missing: When True, fields that could not be compared stay
                ``None`` instead of being coerced to ``0.0``. Required by the
                Fellegi-Sunter path: ``0.0`` means "compared, completely
                different" and draws the full disagreement weight, whereas
                ``None`` is the null level that carries no evidence. Coercing
                here previously made sparse records look maximally
                contradictory, so they never merged. Defaults to False to keep
                the long-standing float-only contract for persisted edge
                metadata and other existing consumers.

        Returns:
            Tuple of (field_scores dict, weighted_score)
        """
        if self.similarity_computer is None:  # every weight is on graph features
            return {}, 0.0
        detailed = self.similarity_computer.compute_detailed(doc1, doc2)
        if preserve_missing:
            field_scores = dict(detailed['field_scores'])
        else:
            # Convert None values to 0.0 for backward compatibility
            field_scores = {
                k: (v if v is not None else 0.0)
                for k, v in detailed['field_scores'].items()
            }
        return field_scores, detailed['weighted_score']
    
    
    def _normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        """
        Normalize weights to sum to 1.0.
        
        Args:
            weights: Original weights
        
        Returns:
            Normalized weights
        """
        total = sum(weights.values())
        if total == 0:
            raise ValueError("Field weights cannot all be zero")
        
        return {field: weight / total for field, weight in weights.items()}
    
    def _update_statistics(
        self,
        pairs_processed: int,
        pairs_above_threshold: int,
        documents_cached: int,
        execution_time: float
    ):
        """Update internal statistics."""
        self._stats.update({
            'pairs_processed': pairs_processed,
            'pairs_above_threshold': pairs_above_threshold,
            'documents_cached': documents_cached,
            'execution_time_seconds': round(execution_time, 2),
            'pairs_per_second': int(pairs_processed / execution_time) if execution_time > 0 else 0,
            'timestamp': datetime.now().isoformat(),
            'algorithm': self.algorithm_name
        })
    
    def __repr__(self) -> str:
        """String representation."""
        fields_str = ', '.join(self.field_weights.keys())
        return (f"BatchSimilarityService("
                f"collection='{self.collection}', "
                f"algorithm='{self.algorithm_name}', "
                f"fields=[{fields_str}])")

