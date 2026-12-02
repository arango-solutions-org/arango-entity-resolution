"""
Entity Resolution Pipeline Configuration

Provides configuration classes for defining ER pipelines via YAML/JSON.
Supports validation, defaults, and environment variable overrides.
"""

from typing import Dict, List, Any, Optional, Union
from pathlib import Path
import copy
import yaml
import json

from ..utils.aql_builders import validate_field_filters
from ..utils.scope import validate_scope
from .edges_config import EdgesConfig
from ..utils.constants import DEFAULT_SIMILARITY_THRESHOLD, DEFAULT_BATCH_SIZE


class BlockingConfig:
    """Blocking configuration."""

    #: Strategies ConfigurableERPipeline can run from ``blocking.strategy``.
    #: Other strategy classes exist in ``entity_resolution.strategies`` but are
    #: library-only; tests/test_docs_conformance.py holds the README to this set.
    VALID_STRATEGIES = ("exact", "arangosearch", "bm25", "vector", "lsh", "graph_embedding")
    #: How candidate pairs from several strategies are combined.
    VALID_MERGE_MODES = ("union", "intersection")
    #: Settings one entry of ``strategies`` may override.
    _ENTRY_SETTINGS = (
        "strategy", "max_block_size", "min_block_size", "fields", "search_field",
        "blocking_field", "embedding_field", "similarity_threshold", "limit_per_entity",
        "num_hash_tables", "num_hyperplanes", "random_seed", "allow_unsafe_expressions",
        "edge_collection", "create_vector_index", "node2vec_params", "filters",
    )
    
    def __init__(
        self,
        strategy: str = "exact",
        max_block_size: int = 100,
        min_block_size: int = 2,
        fields: Optional[List[Dict[str, Any]]] = None,
        search_field: Optional[str] = None,
        blocking_field: Optional[str] = None,
        embedding_field: Optional[str] = None,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        limit_per_entity: int = 20,
        num_hash_tables: int = 10,
        num_hyperplanes: int = 8,
        random_seed: Optional[int] = 42,
        allow_unsafe_expressions: bool = False,
        edge_collection: Optional[str] = None,
        create_vector_index: bool = False,
        node2vec_params: Optional[Dict[str, Any]] = None,
        filters: Optional[Dict[str, Dict[str, Any]]] = None,
        strategies: Optional[List[Dict[str, Any]]] = None,
        merge_mode: str = "union",
    ):
        """
        Initialize blocking configuration.

        Args:
            strategy: Blocking strategy.
                - ``"bm25"`` — ArangoSearch BM25 (recommended)
                - ``"arangosearch"`` — deprecated alias for ``"bm25"``
                - ``"exact"`` — COLLECT-based exact field matching
            max_block_size: Maximum documents per block
            min_block_size: Minimum documents per block
            fields: List of field configurations for blocking
            search_field: Field to run BM25 search against (bm25 strategy only).
                Defaults to the first entry in ``fields`` when not provided.
            blocking_field: Hard-filter field used as a pre-partition in BM25 blocking
                (e.g. ``"state"``).  Defaults to the second entry in ``fields`` when
                not provided.  Set to ``None`` to disable the pre-partition filter.
            embedding_field: Embedding vector field for vector/LSH blocking.
            similarity_threshold: Vector blocking minimum cosine similarity.
            limit_per_entity: Vector blocking max candidates per entity.
            num_hash_tables: LSH number of hash tables.
            num_hyperplanes: LSH number of hyperplanes per table.
            random_seed: LSH seed for deterministic hashing.
            allow_unsafe_expressions: When ``False`` (default), computed-field
                AQL expressions are validated to reject data-modification
                keywords, sub-queries, and comment/break-out sequences (these
                expressions are interpolated directly into generated AQL).
                Set ``True`` only for trusted configs that require advanced
                AQL that the validator would otherwise reject.
            strategies: Run several strategies and combine their pairs. Each
                entry is a mapping of settings that override this section's,
                and must name its ``strategy``; its ``filters`` add to the
                section's. When set, this section's own ``strategy`` is unused.
            merge_mode: ``union`` (pairs any strategy found, default) or
                ``intersection`` (pairs every strategy found).
        """
        self.strategy = strategy
        self.max_block_size = max_block_size
        self.min_block_size = min_block_size
        self.fields = fields or []
        self.search_field = search_field
        self.blocking_field = blocking_field
        self.embedding_field = embedding_field
        self.similarity_threshold = similarity_threshold
        self.limit_per_entity = limit_per_entity
        self.num_hash_tables = num_hash_tables
        self.num_hyperplanes = num_hyperplanes
        self.random_seed = random_seed
        self.allow_unsafe_expressions = allow_unsafe_expressions
        # graph_embedding (plan 3.4): the relationship graph node2vec learns over,
        # whether to build the vector index, and node2vec walk params.
        self.edge_collection = edge_collection
        self.create_vector_index = create_vector_index
        self.node2vec_params = node2vec_params or {}
        #: {field: {operator: value}} applied to both records of every candidate
        #: pair, by every strategy (see utils.aql_builders.FILTER_OPERATORS).
        self.filters = filters or {}
        #: The entries as written, kept for to_dict and validation.
        self.strategy_entries: List[Any] = list(strategies or [])
        self.merge_mode = merge_mode

    @property
    def strategies(self) -> List["BlockingConfig"]:
        """One complete BlockingConfig per entry: this section, overridden."""
        return [self.with_overrides(e) for e in self.strategy_entries if isinstance(e, dict)]

    def with_overrides(self, entry: Dict[str, Any]) -> "BlockingConfig":
        """This section with one entry's settings applied.

        Settings are read one by one rather than copied wholesale, so a key the
        entry misspells is left unread and reported. Filters merge: an entry
        adds conditions, and replaces an operator it repeats for a field.
        """
        child = copy.copy(self)
        child.strategy_entries = []
        child.filters = {field: dict(spec) for field, spec in self.filters.items()}
        for key in self._ENTRY_SETTINGS:
            if key not in entry:
                continue
            if key == "filters":
                for field, spec in (entry[key] or {}).items():
                    if isinstance(spec, dict) and isinstance(child.filters.get(field), dict):
                        child.filters[field].update(spec)
                    else:
                        child.filters[field] = spec
            else:
                setattr(child, key, entry[key])
        return child
    
    def parse_fields(self) -> tuple[list[str], dict[str, str]]:
        """
        Parse ``self.fields`` into (field_names, computed_fields).

        This is the **canonical** implementation shared by both
        ``ERPipelineConfig._get_blocking_field_names`` and
        ``ConfigurableERPipeline._get_blocking_fields``.  Keeping the
        logic here (on the config object that owns the data) means there
        is only one place to update if the field schema changes (H3).

        Supported item formats:
        - ``str``  → plain field name, no computed expression.
        - ``dict`` → must have ``"name"`` or ``"field"`` key; optional
          ``"expression"``/``"aql"`` key for AQL computed-field expressions.

        Returns:
            A 2-tuple of:
            - ``field_names``: de-duplicated, order-preserving list of field names.
            - ``computed_fields``: mapping of ``{field_name: aql_expression}``
              for fields that carry an expression.
        """
        field_names: list[str] = []
        computed_fields: dict[str, str] = {}

        for item in (self.fields or []):
            if isinstance(item, str):
                name = item.strip()
            elif isinstance(item, dict):
                name = (item.get("name") or item.get("field") or "").strip()
                expr = item.get("expression") or item.get("aql")
                if name and isinstance(expr, str) and expr.strip():
                    if getattr(self, "allow_unsafe_expressions", False):
                        computed_fields[name] = expr.strip()
                    else:
                        # Validate config-supplied AQL expressions before they
                        # are interpolated into generated queries (AQL injection
                        # prevention).
                        from ..utils.validation import (
                            validate_computed_field_expression,
                        )
                        computed_fields[name] = validate_computed_field_expression(expr)
            else:
                continue
            if name:
                field_names.append(name)

        # De-dup while preserving order
        seen: set[str] = set()
        deduped: list[str] = []
        for name in field_names:
            if name not in seen:
                seen.add(name)
                deduped.append(name)

        return deduped, computed_fields

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'BlockingConfig':
        """Create from dictionary."""
        return cls(
            strategy=config_dict.get('strategy', 'exact'),
            max_block_size=config_dict.get('max_block_size', 100),
            min_block_size=config_dict.get('min_block_size', 2),
            fields=config_dict.get('fields', []),
            search_field=config_dict.get('search_field'),
            blocking_field=config_dict.get('blocking_field'),
            embedding_field=config_dict.get('embedding_field'),
            similarity_threshold=config_dict.get('similarity_threshold', DEFAULT_SIMILARITY_THRESHOLD),
            limit_per_entity=config_dict.get('limit_per_entity', 20),
            num_hash_tables=config_dict.get('num_hash_tables', 10),
            num_hyperplanes=config_dict.get('num_hyperplanes', 8),
            random_seed=config_dict.get('random_seed', 42),
            allow_unsafe_expressions=config_dict.get('allow_unsafe_expressions', False),
            edge_collection=config_dict.get('edge_collection'),
            create_vector_index=config_dict.get('create_vector_index', False),
            node2vec_params=config_dict.get('node2vec_params'),
            filters=config_dict.get('filters'),
            strategies=config_dict.get('strategies'),
            merge_mode=config_dict.get('merge_mode', 'union'),
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result: Dict[str, Any] = {
            'strategy': self.strategy,
            'max_block_size': self.max_block_size,
            'min_block_size': self.min_block_size,
            'fields': self.fields,
        }
        if self.search_field is not None:
            result['search_field'] = self.search_field
        if self.blocking_field is not None:
            result['blocking_field'] = self.blocking_field
        if self.embedding_field is not None:
            result['embedding_field'] = self.embedding_field
        result['similarity_threshold'] = self.similarity_threshold
        result['limit_per_entity'] = self.limit_per_entity
        result['num_hash_tables'] = self.num_hash_tables
        result['num_hyperplanes'] = self.num_hyperplanes
        if self.random_seed is not None:
            result['random_seed'] = self.random_seed
        if self.edge_collection is not None:
            result['edge_collection'] = self.edge_collection
        if self.create_vector_index:
            result['create_vector_index'] = self.create_vector_index
        if self.node2vec_params:
            result['node2vec_params'] = self.node2vec_params
        if self.filters:
            result['filters'] = self.filters
        if self.strategy_entries:
            result['strategies'] = [dict(e) for e in self.strategy_entries]
            result['merge_mode'] = self.merge_mode
        return result



# GraphContextConfig lives in its own module; imported here so existing
# imports from er_config keep working.
from .graph_context_config import GRAPH_CONTEXT_FEATURES, GraphContextConfig  # noqa: E402,F401


#: Names used when comparison levels are given as bare thresholds. Beyond this
#: many bands the shorthand stops being readable and explicit names are required.
_SHORTHAND_LEVEL_NAMES = ("exact", "close", "near", "weak")
#: Name of the final catch-all level appended by the shorthand form.
_FALLBACK_LEVEL_NAME = "else"


def normalize_comparison_levels(
    configured: Optional[Dict[str, Any]],
) -> Dict[str, List[Dict[str, Any]]]:
    """Validate comparison-level structure and return it in canonical form.

    Accepts either explicit levels (``{"name": ..., "min_similarity": ...}``) or
    the bare-threshold shorthand (``[0.95, 0.7]``), and always returns the
    explicit form with a trailing fallback level whose ``min_similarity`` is
    ``None``.

    Only structure is validated here. The m/u probabilities are learned by EM and
    filled in by
    :meth:`~entity_resolution.learning.em_estimator.CategoricalEMResult.to_comparison_levels`,
    so a config cannot assert probabilities that contradict the data.

    Raises ValueError with the offending field named, since a level table is
    hand-written and a silent reinterpretation would change what every learned
    weight means.
    """
    if not configured:
        return {}

    normalized: Dict[str, List[Dict[str, Any]]] = {}
    for field, raw in configured.items():
        if not isinstance(raw, (list, tuple)) or not raw:
            raise ValueError(
                f"similarity.comparison_levels[{field!r}] must be a non-empty list"
            )

        levels: List[Dict[str, Any]] = []
        if all(isinstance(entry, (int, float)) and not isinstance(entry, bool)
               for entry in raw):
            # Shorthand: thresholds only. One name per band, plus the fallback.
            if len(raw) > len(_SHORTHAND_LEVEL_NAMES):
                raise ValueError(
                    f"similarity.comparison_levels[{field!r}] shorthand supports at "
                    f"most {len(_SHORTHAND_LEVEL_NAMES)} thresholds; name the levels "
                    "explicitly for more"
                )
            for index, threshold in enumerate(raw):
                levels.append({
                    "name": _SHORTHAND_LEVEL_NAMES[index],
                    "min_similarity": float(threshold),
                })
            levels.append({"name": _FALLBACK_LEVEL_NAME, "min_similarity": None})
        else:
            for index, entry in enumerate(raw):
                if not isinstance(entry, dict):
                    raise ValueError(
                        f"similarity.comparison_levels[{field!r}][{index}] must be a "
                        "mapping with 'name' and optional 'min_similarity', or the "
                        "list must contain only numeric thresholds"
                    )
                name = str(entry.get("name") or "").strip()
                if not name:
                    raise ValueError(
                        f"similarity.comparison_levels[{field!r}][{index}] needs a name"
                    )
                threshold = entry.get("min_similarity")
                levels.append({
                    "name": name,
                    "min_similarity": None if threshold is None else float(threshold),
                })
            if levels[-1]["min_similarity"] is not None:
                # Appending silently would change the model's meaning without the
                # author knowing, so require the fallback to be written.
                raise ValueError(
                    f"similarity.comparison_levels[{field!r}] must end with a "
                    "fallback level that has no min_similarity"
                )

        if len(levels) < 2:
            raise ValueError(
                f"similarity.comparison_levels[{field!r}] needs at least one "
                "threshold plus the fallback; a single level carries no "
                "discriminating information"
            )

        names = [level["name"] for level in levels]
        if len(set(names)) != len(names):
            raise ValueError(
                f"similarity.comparison_levels[{field!r}] has duplicate level names"
            )

        previous = float("inf")
        for level in levels[:-1]:
            threshold = level["min_similarity"]
            if threshold is None:
                raise ValueError(
                    f"similarity.comparison_levels[{field!r}]: only the final level "
                    "may omit min_similarity"
                )
            if not 0.0 <= threshold <= 1.0:
                raise ValueError(
                    f"similarity.comparison_levels[{field!r}] thresholds must be "
                    f"in [0, 1], got {threshold}"
                )
            if threshold >= previous:
                raise ValueError(
                    f"similarity.comparison_levels[{field!r}] thresholds must "
                    "descend, most selective first"
                )
            previous = threshold

        normalized[field] = levels
    return normalized


class SimilarityConfig:
    """Similarity configuration."""
    
    def __init__(
        self,
        algorithm: str = "jaro_winkler",
        threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        batch_size: int = DEFAULT_BATCH_SIZE,
        field_weights: Optional[Dict[str, float]] = None,
        transformers: Optional[Dict[str, Any]] = None,
        scoring_method: str = "weighted_heuristic",
        match_prior: Optional[float] = None,
        agreement_thresholds: Optional[Dict[str, float]] = None,
        graph_context: Optional["GraphContextConfig"] = None,
        auto_threshold: bool = False,
        auto_threshold_min_valley_depth: float = 0.15,
        comparison_levels: Optional[Dict[str, Any]] = None,
        field_algorithms: Optional[Dict[str, str]] = None,
        field_policies: Optional[Dict[str, str]] = None,
        normalization: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize similarity configuration.

        Args:
            algorithm: Similarity algorithm ("jaro_winkler", "levenshtein", "jaccard")
            threshold: Minimum similarity threshold (0.0-1.0). Default DEFAULT_SIMILARITY_THRESHOLD (0.75).
            batch_size: Batch size for similarity computation. Default DEFAULT_BATCH_SIZE (5000).
            field_weights: Dictionary of field names to weights
            transformers: Optional per-field transformer registry applied before
                similarity scoring.
            scoring_method: "weighted_heuristic" (default, weighted 0-1 average) or
                "fellegi_sunter" (calibrated posterior from EM-learned m/u in
                er_model_params). FS requires that estimation has been run.
            match_prior: Optional prior P(match) for the FS posterior; defaults to
                the learned lambda when None.
            agreement_thresholds: Optional per-field similarity thresholds for the
                FS agree/disagree decision (falls back to the model's stored
                thresholds, then 0.85).
            auto_threshold: Infer the decision threshold from the observed score
                distribution instead of using ``threshold``. Benchmarking showed a
                fixed default is unsafe — the best threshold ranged from 0.34 to
                0.77 across four public datasets, and the 0.8 default reached a
                tenth of the achievable F1 on noisy product data. When the scores
                are not meaningfully bimodal the inferred value is rejected and
                ``threshold`` is used unchanged, with a warning, so enabling this
                can only replace the constant when there is evidence for doing so.
                Default False to keep existing runs byte-identical.
            auto_threshold_min_valley_depth: Evidence required before an inferred
                threshold is trusted (see
                :func:`entity_resolution.learning.threshold_selection.select_threshold_unsupervised`).
            comparison_levels: Optional per-field comparison LEVELS for the
                Fellegi-Sunter path, replacing the single agree/disagree cutoff
                with an ordered set of bands. Only the structure is configured
                here — the per-level m/u probabilities are learned by EM, so a
                level table cannot be hand-tuned into disagreeing with the data.

                Two accepted forms, both ordered most-selective first::

                    comparison_levels:
                      title:                       # explicit
                        - {name: exact, min_similarity: 0.95}
                        - {name: close, min_similarity: 0.70}
                        - {name: else}             # fallback, no threshold
                      body: [0.95, 0.70]           # shorthand, same result

                The shorthand names the levels ``exact``/``close``/... and
                appends the fallback automatically. A single binary cutoff
                measurably underperforms on text: FS scored F1 0.117 against
                weighted similarity's 0.541 on Abt-Buy because word-based
                Jaccard over long descriptions almost never cleared one
                threshold. Fields left unconfigured keep the binary model.
        """
        if scoring_method not in ("weighted_heuristic", "fellegi_sunter"):
            raise ValueError(
                f"scoring_method must be 'weighted_heuristic' or 'fellegi_sunter', got {scoring_method!r}"
            )
        self.algorithm = algorithm
        self.threshold = threshold
        self.batch_size = batch_size
        self.field_weights = field_weights or {}
        self.transformers = transformers or {}
        #: Per-field override of ``algorithm``, e.g. ``{"title": "jaccard"}``:
        #: a token measure for multi-word phrases, edit distance for names.
        self.field_algorithms = dict(field_algorithms or {})
        #: Per-field policy, e.g. ``{"uri": "match_only"}``: an exact match
        #: counts, a mismatch is unobserved rather than a 0.
        self.field_policies = dict(field_policies or {})
        #: Overrides of the text normalisation applied before comparison
        #: (``unicode``, ``fold_accents``, ``case``, ``strip``, ...).
        self.normalization = dict(normalization or {})
        self.scoring_method = scoring_method
        self.match_prior = match_prior
        self.agreement_thresholds = agreement_thresholds or {}
        self.graph_context = graph_context
        self.auto_threshold = auto_threshold
        self.auto_threshold_min_valley_depth = auto_threshold_min_valley_depth
        self.comparison_levels = normalize_comparison_levels(comparison_levels)

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'SimilarityConfig':
        """Create from dictionary."""
        return cls(
            algorithm=config_dict.get('algorithm', 'jaro_winkler'),
            threshold=config_dict.get('threshold', DEFAULT_SIMILARITY_THRESHOLD),
            batch_size=config_dict.get('batch_size', DEFAULT_BATCH_SIZE),
            field_weights=config_dict.get('field_weights', {}),
            transformers=config_dict.get('transformers', {}),
            field_algorithms=config_dict.get('field_algorithms'),
            field_policies=config_dict.get('field_policies'),
            normalization=config_dict.get('normalization'),
            scoring_method=config_dict.get('scoring_method', 'weighted_heuristic'),
            match_prior=config_dict.get('match_prior'),
            agreement_thresholds=config_dict.get('agreement_thresholds', {}),
            auto_threshold=config_dict.get('auto_threshold', False),
            auto_threshold_min_valley_depth=config_dict.get(
                'auto_threshold_min_valley_depth', 0.15),
            comparison_levels=config_dict.get('comparison_levels'),
            graph_context=GraphContextConfig.from_dict(config_dict.get('graph_context')),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        out = {
            'algorithm': self.algorithm,
            'threshold': self.threshold,
            'auto_threshold': self.auto_threshold,
            'auto_threshold_min_valley_depth': self.auto_threshold_min_valley_depth,
            'batch_size': self.batch_size,
            'field_weights': self.field_weights,
            'transformers': self.transformers,
            'scoring_method': self.scoring_method,
            'match_prior': self.match_prior,
            'agreement_thresholds': self.agreement_thresholds,
        }
        if self.field_algorithms:
            out['field_algorithms'] = dict(self.field_algorithms)
        if self.field_policies:
            out['field_policies'] = dict(self.field_policies)
        if self.normalization:
            out['normalization'] = dict(self.normalization)
        # Round-tripped explicitly: a config flag dropped by to_dict is silently
        # lost on save/reload, and comparison levels change what a learned model
        # means, so losing them would make a persisted model unreproducible.
        if self.comparison_levels:
            out['comparison_levels'] = {
                field: [dict(level) for level in levels]
                for field, levels in self.comparison_levels.items()
            }
        if self.graph_context is not None:
            out['graph_context'] = self.graph_context.to_dict()
        return out


class GAEClusteringConfig:
    """Configuration for optional ArangoDB Graph Analytics Engine (GAE) clustering.

    GAE is an enterprise capability for very large graphs (>10M edges).
    This backend is optional and capability-gated; the system falls back
    to local backends when GAE is unavailable.

    ``deployment_mode`` values:

    - ``self_managed`` -- caller manages the graph lifecycle
    - ``auto`` -- service creates/deletes a temporary graph automatically
    """

    VALID_DEPLOYMENT_MODES = ("self_managed", "auto")

    def __init__(
        self,
        enabled: bool = False,
        deployment_mode: str = "self_managed",
        graph_name: Optional[str] = None,
        engine_size: str = "e16",
        auto_cleanup: bool = True,
        timeout_seconds: int = 3600,
    ):
        self.enabled = enabled
        self.deployment_mode = deployment_mode
        self.graph_name = graph_name
        self.engine_size = engine_size
        self.auto_cleanup = auto_cleanup
        self.timeout_seconds = timeout_seconds

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> "GAEClusteringConfig":
        return cls(
            enabled=config_dict.get("enabled", False),
            deployment_mode=config_dict.get("deployment_mode", "self_managed"),
            graph_name=config_dict.get("graph_name"),
            engine_size=config_dict.get("engine_size", "e16"),
            auto_cleanup=config_dict.get("auto_cleanup", True),
            timeout_seconds=config_dict.get("timeout_seconds", 3600),
        )

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "enabled": self.enabled,
            "deployment_mode": self.deployment_mode,
            "engine_size": self.engine_size,
            "auto_cleanup": self.auto_cleanup,
            "timeout_seconds": self.timeout_seconds,
        }
        if self.graph_name is not None:
            result["graph_name"] = self.graph_name
        return result

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.deployment_mode not in self.VALID_DEPLOYMENT_MODES:
            errors.append(
                f"deployment_mode must be one of {self.VALID_DEPLOYMENT_MODES}, "
                f"got: {self.deployment_mode!r}"
            )
        if self.timeout_seconds < 1:
            errors.append(
                f"timeout_seconds must be >= 1, got: {self.timeout_seconds}"
            )
        if self.enabled and self.deployment_mode == "self_managed" and not self.graph_name:
            errors.append(
                "graph_name is required when gae.enabled=True and "
                "deployment_mode='self_managed'"
            )
        return errors


class ClusteringConfig:
    """Clustering configuration.

    The ``backend`` field selects the WCC algorithm implementation:

    - ``python_dfs`` -- bulk edge fetch + iterative DFS
    - ``python_union_find`` -- bulk edge fetch + Union-Find
    - ``python_sparse`` -- scipy sparse matrix WCC (optional, large graphs)
    - ``aql_graph`` -- per-vertex server-side AQL traversal
    - ``gae_wcc`` -- ArangoDB Graph Analytics Engine (enterprise)
    - ``auto`` -- automatic selection based on edge count (default since 3.5.0)

    The legacy ``wcc_algorithm`` parameter is still accepted for backward
    compatibility but emits a ``DeprecationWarning``.
    """

    _WCC_ALGORITHM_TO_BACKEND = {
        "python_dfs": "python_dfs",
        "aql_graph": "aql_graph",
    }

    VALID_BACKENDS = (
        "python_dfs", "python_union_find", "python_sparse",
        "aql_graph", "gae_wcc", "auto",
    )

    def __init__(
        self,
        algorithm: str = "wcc",
        min_cluster_size: int = 2,
        store_results: bool = True,
        backend: str = "auto",
        wcc_algorithm: Optional[str] = None,
        auto_select_threshold_edges: int = 2_000_000,
        sparse_backend_enabled: bool = True,
        gae: Optional[GAEClusteringConfig] = None,
        repair: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize clustering configuration.

        Args:
            algorithm: Clustering algorithm ("wcc")
            min_cluster_size: Minimum entities per cluster
            store_results: Whether to store cluster results
            backend: Clustering backend. Default changed to ``auto`` in 3.5.0.
            wcc_algorithm: Deprecated -- use ``backend`` instead.
                If provided, maps to ``backend`` and emits a DeprecationWarning.
            auto_select_threshold_edges: Edge count above which ``auto`` backend
                prefers ``python_sparse`` or GAE. Default 2M.
            sparse_backend_enabled: Whether ``auto`` backend may select
                ``python_sparse``. Default True.
            gae: Optional GAE clustering configuration.
            repair: Optional cluster-repair settings (plan 1.3):
                ``{enabled: bool, min_coherence: float, auto_split: bool}``.
                Defaults to disabled. Consumed by ClusterRepairService.
        """
        import warnings

        self.algorithm = algorithm
        self.min_cluster_size = min_cluster_size
        self.store_results = store_results
        self.auto_select_threshold_edges = auto_select_threshold_edges
        self.sparse_backend_enabled = sparse_backend_enabled
        self.gae = gae
        self.repair = {
            "enabled": False,
            "min_coherence": 0.5,
            "auto_split": False,
            **(repair or {}),
        }

        if wcc_algorithm is not None:
            warnings.warn(
                "ClusteringConfig.wcc_algorithm is deprecated and will be removed "
                "in a future release. Use backend= instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            self.backend = self._WCC_ALGORITHM_TO_BACKEND.get(
                wcc_algorithm, wcc_algorithm
            )
        else:
            self.backend = backend

        # Keep wcc_algorithm in sync for any code that still reads it
        self.wcc_algorithm = self.backend

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'ClusteringConfig':
        """Create from dictionary."""
        gae_dict = config_dict.get("gae")
        gae = GAEClusteringConfig.from_dict(gae_dict) if gae_dict else None
        return cls(
            algorithm=config_dict.get('algorithm', 'wcc'),
            min_cluster_size=config_dict.get('min_cluster_size', 2),
            store_results=config_dict.get('store_results', True),
            backend=config_dict.get('backend', 'auto'),
            wcc_algorithm=config_dict.get('wcc_algorithm'),
            auto_select_threshold_edges=config_dict.get('auto_select_threshold_edges', 2_000_000),
            sparse_backend_enabled=config_dict.get('sparse_backend_enabled', True),
            gae=gae,
            repair=config_dict.get('repair'),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result = {
            'algorithm': self.algorithm,
            'min_cluster_size': self.min_cluster_size,
            'store_results': self.store_results,
            'backend': self.backend,
        }
        if self.auto_select_threshold_edges != 2_000_000:
            result['auto_select_threshold_edges'] = self.auto_select_threshold_edges
        if not self.sparse_backend_enabled:
            result['sparse_backend_enabled'] = self.sparse_backend_enabled
        if self.gae is not None:
            result['gae'] = self.gae.to_dict()
        if self.repair.get("enabled"):
            result['repair'] = self.repair
        return result

    def validate(self) -> List[str]:
        """Validate clustering configuration."""
        errors: List[str] = []
        if self.backend not in self.VALID_BACKENDS:
            errors.append(
                f"backend must be one of {self.VALID_BACKENDS}, got: {self.backend!r}"
            )
        if self.min_cluster_size < 1:
            errors.append(
                f"min_cluster_size must be >= 1, got: {self.min_cluster_size}"
            )
        if self.auto_select_threshold_edges < 1:
            errors.append(
                f"auto_select_threshold_edges must be >= 1, got: {self.auto_select_threshold_edges}"
            )
        if self.gae is not None:
            errors.extend(self.gae.validate())
        return errors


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


class LLMProviderConfig:
    """Structured LLM provider configuration.

    Translates provider/model settings into a litellm model string.
    litellm already supports Ollama natively via ``ollama/model_name``
    with ``base_url`` pointing at the local server.

    Example (Ollama)::

        LLMProviderConfig(provider='ollama', model='llama3.1:8b')
        # to_litellm_model_string() -> 'ollama/llama3.1:8b'

    Example (OpenRouter)::

        LLMProviderConfig(provider='openrouter', model='google/gemini-2.0-flash')
        # to_litellm_model_string() -> 'openrouter/google/gemini-2.0-flash'
    """

    PROVIDER_BASE_URLS = {
        "ollama": "http://localhost:11434",
    }

    VALID_PROVIDERS = ("openrouter", "openai", "anthropic", "ollama")

    def __init__(
        self,
        provider: str = "openrouter",
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key_env: Optional[str] = None,
        timeout_seconds: int = 60,
        healthcheck_on_start: bool = False,
        fallback_provider: Optional[str] = None,
    ):
        self.provider = provider
        self.model = model
        self.base_url = base_url or self.PROVIDER_BASE_URLS.get(provider)
        self.api_key_env = api_key_env
        self.timeout_seconds = timeout_seconds
        self.healthcheck_on_start = healthcheck_on_start
        self.fallback_provider = fallback_provider

        if fallback_provider is not None:
            import warnings

            # Parsed and validated so existing configs still load, but nothing
            # reads it: a failed call is not retried against another provider.
            warnings.warn(
                f"LLMProviderConfig.fallback_provider={fallback_provider!r} has no "
                "effect: provider fallback is not implemented, so a failed LLM "
                "call is not retried against another provider.",
                UserWarning,
                stacklevel=2,
            )

    def to_litellm_model_string(self) -> Optional[str]:
        """Return the litellm model string, or ``None`` if model is unset."""
        if not self.model:
            return None
        if self.provider in self.VALID_PROVIDERS:
            return f"{self.provider}/{self.model}"
        return self.model

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'LLMProviderConfig':
        return cls(
            provider=config_dict.get("provider", "openrouter"),
            model=config_dict.get("model"),
            base_url=config_dict.get("base_url"),
            api_key_env=config_dict.get("api_key_env"),
            timeout_seconds=config_dict.get("timeout_seconds", 60),
            healthcheck_on_start=config_dict.get("healthcheck_on_start", False),
            fallback_provider=config_dict.get("fallback_provider"),
        )

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "provider": self.provider,
            "timeout_seconds": self.timeout_seconds,
            "healthcheck_on_start": self.healthcheck_on_start,
        }
        if self.model is not None:
            result["model"] = self.model
        if self.base_url is not None:
            result["base_url"] = self.base_url
        if self.api_key_env is not None:
            result["api_key_env"] = self.api_key_env
        if self.fallback_provider is not None:
            result["fallback_provider"] = self.fallback_provider
        return result

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.provider not in self.VALID_PROVIDERS:
            errors.append(
                f"provider must be one of {self.VALID_PROVIDERS}, got: {self.provider!r}"
            )
        if self.timeout_seconds < 1:
            errors.append(
                f"timeout_seconds must be >= 1, got: {self.timeout_seconds}"
            )
        if self.fallback_provider is not None and self.fallback_provider not in self.VALID_PROVIDERS:
            errors.append(
                f"fallback_provider must be one of {self.VALID_PROVIDERS}, "
                f"got: {self.fallback_provider!r}"
            )
        return errors


class ActiveLearningConfig:
    """Opt-in active learning / LLM verification configuration.

    The ``llm`` field accepts a structured :class:`LLMProviderConfig`.
    When set, ``effective_model_string()`` prefers it over the bare
    ``model`` string for backward compatibility.
    """

    def __init__(
        self,
        enabled: bool = False,
        feedback_collection: Optional[str] = None,
        refresh_every: int = 100,
        model: Optional[str] = None,
        low_threshold: Optional[float] = None,
        high_threshold: Optional[float] = None,
        optimizer_target_precision: float = 0.95,
        optimizer_min_samples: int = 20,
        llm: Optional[LLMProviderConfig] = None,
        mask_fields: Optional[List[str]] = None,
    ):
        self.enabled = enabled
        self.feedback_collection = feedback_collection
        self.refresh_every = refresh_every
        self.model = model
        # Unset means the verifier's default band, which has no evidence behind
        # it (PRD REQ-L05); band_is_default lets the pipeline say so.
        from ..learning.review_band import DEFAULT_REVIEW_BAND

        self.band_is_default = low_threshold is None and high_threshold is None
        self.low_threshold = DEFAULT_REVIEW_BAND[0] if low_threshold is None else low_threshold
        self.high_threshold = DEFAULT_REVIEW_BAND[1] if high_threshold is None else high_threshold
        self.optimizer_target_precision = optimizer_target_precision
        self.optimizer_min_samples = optimizer_min_samples
        self.llm = llm
        #: Fields whose values are hashed before a record is sent to the LLM.
        #: Identifier-like fields only: the model then sees equality, not the
        #: value, which costs verdict quality on anything fuzzy.
        self.mask_fields = list(mask_fields or [])

    def effective_model_string(self) -> Optional[str]:
        """Return the litellm model string, preferring ``llm`` over bare ``model``."""
        if self.llm is not None:
            return self.llm.to_litellm_model_string()
        return self.model

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'ActiveLearningConfig':
        """Create from dictionary."""
        llm_dict = config_dict.get("llm")
        llm = LLMProviderConfig.from_dict(llm_dict) if llm_dict else None
        return cls(
            enabled=config_dict.get('enabled', False),
            feedback_collection=config_dict.get('feedback_collection'),
            refresh_every=config_dict.get('refresh_every', 100),
            model=config_dict.get('model'),
            low_threshold=config_dict.get('low_threshold'),
            high_threshold=config_dict.get('high_threshold'),
            optimizer_target_precision=config_dict.get('optimizer_target_precision', 0.95),
            optimizer_min_samples=config_dict.get('optimizer_min_samples', 20),
            llm=llm,
            mask_fields=config_dict.get('mask_fields'),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result: Dict[str, Any] = {
            'enabled': self.enabled,
            'refresh_every': self.refresh_every,
            'optimizer_target_precision': self.optimizer_target_precision,
            'optimizer_min_samples': self.optimizer_min_samples,
        }
        if self.feedback_collection is not None:
            result['feedback_collection'] = self.feedback_collection
        if self.model is not None:
            result['model'] = self.model
        if self.llm is not None:
            result['llm'] = self.llm.to_dict()
        if self.mask_fields:
            result['mask_fields'] = list(self.mask_fields)
        # Only a chosen band round-trips; writing the default back out would
        # turn "nobody chose this" into an explicit setting.
        if not self.band_is_default:
            result['low_threshold'] = self.low_threshold
            result['high_threshold'] = self.high_threshold
        return result

    def validate(self) -> List[str]:
        """Validate active learning configuration."""
        errors = []
        if self.refresh_every < 1:
            errors.append(f"refresh_every must be >= 1, got: {self.refresh_every}")
        if not all(isinstance(f, str) and f for f in self.mask_fields):
            errors.append(f"mask_fields must be a list of field names, got: {self.mask_fields!r}")
        if not 0.0 <= self.low_threshold <= 1.0:
            errors.append(f"low_threshold must be between 0.0 and 1.0, got: {self.low_threshold}")
        if not 0.0 <= self.high_threshold <= 1.0:
            errors.append(f"high_threshold must be between 0.0 and 1.0, got: {self.high_threshold}")
        if self.low_threshold >= self.high_threshold:
            errors.append(
                f"low_threshold ({self.low_threshold}) must be < high_threshold ({self.high_threshold})"
            )
        if not 0.0 < self.optimizer_target_precision <= 1.0:
            errors.append(
                "optimizer_target_precision must be > 0.0 and <= 1.0, "
                f"got: {self.optimizer_target_precision}"
            )
        if self.optimizer_min_samples < 1:
            errors.append(
                f"optimizer_min_samples must be >= 1, got: {self.optimizer_min_samples}"
            )
        if self.llm is not None:
            errors.extend(self.llm.validate())
        return errors


class CanonicalETLConfig:
    """Configuration for ETL-time canonical deduplication."""

    def __init__(
        self,
        locale: str = "en_US",
        signature_fields: Optional[List[str]] = None,
        shard_key_field: str = "postal",
        shard_key_length: int = 3,
        hub_threshold: int = 50,
        provenance: bool = True,
        max_variants: int = 20,
        field_mapping: Optional[Dict[str, str]] = None,
        hub_markers: Optional[Dict[str, str]] = None,
    ):
        self.locale = locale
        self.signature_fields = signature_fields or ["street", "city", "state", "postal"]
        self.shard_key_field = shard_key_field
        self.shard_key_length = shard_key_length
        self.hub_threshold = hub_threshold
        self.provenance = provenance
        self.max_variants = max_variants
        self.field_mapping = field_mapping or {}
        self.hub_markers = hub_markers or {}

    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'CanonicalETLConfig':
        """Create from dictionary."""
        return cls(
            locale=config_dict.get('locale', 'en_US'),
            signature_fields=config_dict.get('signature_fields'),
            shard_key_field=config_dict.get('shard_key_field', 'postal'),
            shard_key_length=config_dict.get('shard_key_length', 3),
            hub_threshold=config_dict.get('hub_threshold', 50),
            provenance=config_dict.get('provenance', True),
            max_variants=config_dict.get('max_variants', 20),
            field_mapping=config_dict.get('field_mapping', {}),
            hub_markers=config_dict.get('hub_markers', {}),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            'locale': self.locale,
            'signature_fields': self.signature_fields,
            'shard_key_field': self.shard_key_field,
            'shard_key_length': self.shard_key_length,
            'hub_threshold': self.hub_threshold,
            'provenance': self.provenance,
            'max_variants': self.max_variants,
            'field_mapping': self.field_mapping,
            'hub_markers': self.hub_markers,
        }

    def validate(self) -> List[str]:
        """Validate configuration."""
        errors = []
        if not self.signature_fields:
            errors.append("etl.canonical.signature_fields must not be empty")
        if self.shard_key_length < 1:
            errors.append(f"etl.canonical.shard_key_length must be >= 1, got: {self.shard_key_length}")
        if self.hub_threshold < 1:
            errors.append(f"etl.canonical.hub_threshold must be >= 1, got: {self.hub_threshold}")
        if self.max_variants < 1:
            errors.append(f"etl.canonical.max_variants must be >= 1, got: {self.max_variants}")
        return errors


class CollectiveConfig:
    """Collective / iterative resolution stage (plan 3.2).

    When enabled, after an initial clustering pass the pipeline treats merged
    entities as sharing each other's relationships, re-scores candidate pairs
    whose graph-context features changed, re-clusters, and repeats to a fixpoint
    (or ``max_rounds``). Only meaningful when ``similarity.graph_context`` is set.
    """

    def __init__(self, enabled: bool = False, max_rounds: int = 5):
        self.enabled = bool(enabled)
        self.max_rounds = int(max_rounds)

    @classmethod
    def from_dict(cls, config_dict: Optional[Dict[str, Any]]) -> "CollectiveConfig":
        d = config_dict or {}
        return cls(enabled=d.get("enabled", False), max_rounds=d.get("max_rounds", 5))

    def to_dict(self) -> Dict[str, Any]:
        return {"enabled": self.enabled, "max_rounds": self.max_rounds}

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.max_rounds < 1 or self.max_rounds > 20:
            errors.append("collective.max_rounds must be between 1 and 20")
        return errors



#: Keys and accepted values of ``similarity.normalization``.
_NORMALIZATION_OPTIONS = {
    "unicode": ("NFC", "NFKC", "NFD", "NFKD", None),
    "fold_accents": (True, False),
    "case": ("upper", "lower", "casefold", None),
    "strip": (True, False),
    "remove_extra_whitespace": (True, False),
    "remove_punctuation": (True, False),
}


def _normalization_errors(normalization: Dict[str, Any]) -> List[str]:
    errors = []
    for key, value in normalization.items():
        if key not in _NORMALIZATION_OPTIONS:
            errors.append(
                f"similarity.normalization has unknown key {key!r}; "
                f"valid: {sorted(_NORMALIZATION_OPTIONS)}"
            )
        elif value not in _NORMALIZATION_OPTIONS[key]:
            errors.append(
                f"similarity.normalization.{key} must be one of "
                f"{_NORMALIZATION_OPTIONS[key]}, got: {value!r}"
            )
    return errors


class _ReadTracker(dict):
    """A config section that records which keys its parser read.

    ``get``, ``[]`` and ``in`` mark a key read, and every name asked for is
    remembered, present or not, so a misspelling can be matched to it.
    Iterating the whole mapping marks every key read: a parser that consumes
    all keys has no unknown ones, and this never warns falsely. Values are
    returned unwrapped, so no tracker ends up inside a config object.
    """

    def __init__(self, data: Any, prefix: str = ""):
        super().__init__(data if isinstance(data, dict) else {})
        self.prefix = prefix
        self.read: set = set()
        self.asked: set = set()
        self.whole = False

    def _mark(self, key: Any) -> None:
        self.asked.add(key)
        if dict.__contains__(self, key):
            self.read.add(key)

    def get(self, key: Any, default: Any = None) -> Any:
        self._mark(key)
        return dict.get(self, key, default)

    def __getitem__(self, key: Any) -> Any:
        self._mark(key)
        return dict.__getitem__(self, key)

    def __contains__(self, key: Any) -> bool:
        self._mark(key)
        return dict.__contains__(self, key)

    def _all(self):
        self.whole = True

    def __iter__(self):
        self._all()
        return dict.__iter__(self)

    def keys(self):
        self._all()
        return dict.keys(self)

    def items(self):
        self._all()
        return dict.items(self)

    def values(self):
        self._all()
        return dict.values(self)

    def unread(self) -> List[str]:
        if self.whole:
            return []
        return sorted(str(k) for k in dict.keys(self) if k not in self.read)


def _warn_unread_keys(sections: List["_ReadTracker"]) -> None:
    import difflib
    import warnings

    messages = []
    for sec in sections:
        for key in sec.unread():
            hint = difflib.get_close_matches(key, [str(a) for a in sec.asked], n=1)
            messages.append(f"{sec.prefix}{key}" + (f" (did you mean {sec.prefix}{hint[0]}?)" if hint else ""))
    if messages:
        warnings.warn(
            "Config keys that nothing reads were ignored, so their defaults apply: " + "; ".join(messages),
            UserWarning,
            stacklevel=3,
        )

class ERPipelineConfig:
    """
    Complete ER pipeline configuration.
    
    Supports loading from YAML/JSON files and provides validation.
    
    Example YAML:
        ```yaml
        entity_resolution:
          entity_type: "address"
          collection_name: "addresses"
          edge_collection: "address_sameAs"
          cluster_collection: "address_clusters"
          
          blocking:
            strategy: "arangosearch"
            max_block_size: 100
            min_block_size: 2
          
          similarity:
            algorithm: "jaro_winkler"
            threshold: 0.75  # Use DEFAULT_SIMILARITY_THRESHOLD in code
            field_weights:
              street: 0.5
              city: 0.3
              state: 0.1
              postal_code: 0.1
          
          clustering:
            algorithm: "wcc"
            min_cluster_size: 2
            wcc_algorithm: "python_dfs"
        ```
    """
    
    def __init__(
        self,
        entity_type: str,
        collection_name: str,
        edge_collection: str = "similarTo",
        cluster_collection: str = "entity_clusters",
        blocking: Optional[BlockingConfig] = None,
        similarity: Optional[SimilarityConfig] = None,
        clustering: Optional[ClusteringConfig] = None,
        embedding: Optional[EmbeddingConfig] = None,
        active_learning: Optional[ActiveLearningConfig] = None,
        canonical_etl: Optional[CanonicalETLConfig] = None,
        collective: Optional[CollectiveConfig] = None,
        edges: Optional[EdgesConfig] = None,
        scope: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize ER pipeline configuration.
        
        Args:
            entity_type: Type of entity ("address", "person", "company", etc.)
            collection_name: Source collection name
            edge_collection: Edge collection name
            cluster_collection: Cluster collection name
            blocking: Blocking configuration
            similarity: Similarity configuration
            clustering: Clustering configuration
            embedding: Embedding configuration (optional)
            active_learning: Active learning configuration (optional)
            canonical_etl: Canonical ETL configuration (optional)
            edges: What each similarity edge carries besides its score (optional)
            scope: ``{field: value}`` naming one slice of a shared collection.
                Blocking reads only records in it (both sides of every pair),
                every edge the run writes carries it, and clustering reads only
                edges whose two records are in it and replaces only its clusters.
        """
        self.entity_type = entity_type
        self.collection_name = collection_name
        self.edge_collection = edge_collection
        self.cluster_collection = cluster_collection

        self.blocking = blocking or BlockingConfig()
        self.similarity = similarity or SimilarityConfig()
        self.clustering = clustering or ClusteringConfig()
        self.embedding = embedding
        self.active_learning = active_learning or ActiveLearningConfig()
        self.canonical_etl = canonical_etl
        self.collective = collective or CollectiveConfig()
        self.edges = edges or EdgesConfig()
        # Kept raw: a malformed scope is reported by validate() rather than
        # failing construction, like every other section.
        self.scope = dict(scope) if isinstance(scope, dict) else scope

    def effective_scope(self) -> Optional[Dict[str, Any]]:
        """The validated scope, or ``None`` for a whole-collection run."""
        return validate_scope(self.scope)

    def effective_blocking_filters(self, blocking: Optional[BlockingConfig] = None) -> Optional[Dict[str, Any]]:
        """A blocking configuration's filters with the scope added as equalities.

        ``blocking`` defaults to the ``blocking`` section; pass one entry of
        ``blocking.strategies`` to get the filters that strategy runs with.

        A scope that only clustering knew about would still let blocking pair a
        record in scope with one outside it, and write an edge stamped with a
        scope one of its records is not in.
        """
        filters = {
            field: dict(spec)
            for field, spec in ((blocking or self.blocking).filters or {}).items()
        }
        for field, value in (self.effective_scope() or {}).items():
            spec = filters.setdefault(field, {})
            if "equals" in spec and spec["equals"] != value:
                raise ValueError(
                    f"blocking.filters[{field!r}].equals is {spec['equals']!r} but scope "
                    f"sets {field} to {value!r}"
                )
            spec["equals"] = value
        return filters or None
    
    @classmethod
    def from_yaml(cls, config_path: Union[str, Path]) -> 'ERPipelineConfig':
        """
        Load configuration from YAML file.
        
        Args:
            config_path: Path to YAML configuration file
        
        Returns:
            ERPipelineConfig instance
        
        Raises:
            FileNotFoundError: If config file doesn't exist
            ValueError: If configuration is invalid
        """
        config_path = Path(config_path)
        
        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")
        
        with open(config_path, 'r') as f:
            config_dict = yaml.safe_load(f)
        
        return cls.from_dict(config_dict)
    
    @classmethod
    def from_json(cls, config_path: Union[str, Path]) -> 'ERPipelineConfig':
        """
        Load configuration from JSON file.
        
        Args:
            config_path: Path to JSON configuration file
        
        Returns:
            ERPipelineConfig instance
        
        Raises:
            FileNotFoundError: If config file doesn't exist
            ValueError: If configuration is invalid
        """
        config_path = Path(config_path)
        
        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")
        
        with open(config_path, 'r') as f:
            config_dict = json.load(f)
        
        return cls.from_dict(config_dict)
    
    @classmethod
    def from_dict(cls, config_dict: Dict[str, Any]) -> 'ERPipelineConfig':
        """
        Load configuration from dictionary.
        
        Args:
            config_dict: Configuration dictionary (may have 'entity_resolution' key)
        
        Returns:
            ERPipelineConfig instance
        """
        # Handle nested 'entity_resolution' key
        if 'entity_resolution' in config_dict:
            config_dict = config_dict['entity_resolution']

        # Every section parser reads its keys with .get(), so a misspelt key was
        # dropped without a word and the default ran instead: the README's main
        # example once resolved the wrong collection this way. Each section is
        # read through a tracker, and keys nobody read are reported.
        root = _ReadTracker(config_dict)
        sections: List[_ReadTracker] = []

        def section(name: str, parent: _ReadTracker = root, prefix: str = "") -> "_ReadTracker":
            tracked = _ReadTracker(parent.get(name) or {}, f"{prefix}{name}.")
            sections.append(tracked)
            return tracked

        # Extract sub-configurations. Each blocking.strategies entry is a
        # section of its own, so a key it misspells is reported too.
        blocking_section = section('blocking')
        raw_entries = dict.get(blocking_section, 'strategies')
        if isinstance(raw_entries, list):
            entries = [
                _ReadTracker(e, f"blocking.strategies[{i}].") if isinstance(e, dict) else e
                for i, e in enumerate(raw_entries)
            ]
            sections.extend(e for e in entries if isinstance(e, _ReadTracker))
            dict.__setitem__(blocking_section, 'strategies', entries)
        blocking_config = BlockingConfig.from_dict(blocking_section)
        for entry in blocking_config.strategy_entries:
            if isinstance(entry, dict):
                blocking_config.with_overrides(entry)  # reads (marks) its settings
        # Plain copies through the base-class view: dict(e) and even
        # dict.copy(e) call the tracker's keys(), which marks every key read.
        blocking_config.strategy_entries = [
            {k: dict.__getitem__(e, k) for k in dict.keys(e)} if isinstance(e, dict) else e
            for e in blocking_config.strategy_entries
        ]
        similarity_config = SimilarityConfig.from_dict(section('similarity'))
        clustering_config = ClusteringConfig.from_dict(section('clustering'))
        embedding_config = None
        if 'embedding' in root:
            embedding_config = EmbeddingConfig.from_dict(section('embedding'))
        active_learning_config = None
        if 'active_learning' in root:
            active_learning_config = ActiveLearningConfig.from_dict(section('active_learning'))

        collective_config = None
        if 'collective' in root:
            collective_config = CollectiveConfig.from_dict(section('collective'))
        edges_config = EdgesConfig.from_dict(section('edges'))
        canonical_etl_config = None
        etl_section = section('etl')
        if 'canonical' in etl_section:
            canonical_etl_config = CanonicalETLConfig.from_dict(section('canonical', etl_section, "etl."))

        entity_type = root.get('entity_type', 'entity')
        collection_name = root.get('collection_name', 'entities')
        edge_collection = root.get('edge_collection', 'similarTo')
        cluster_collection = root.get('cluster_collection', 'entity_clusters')
        # Its keys are record fields, not settings, so they are not checked.
        scope = root.get('scope')
        _warn_unread_keys([root, *sections])

        return cls(
            entity_type=entity_type,
            collection_name=collection_name,
            edge_collection=edge_collection,
            cluster_collection=cluster_collection,
            blocking=blocking_config,
            similarity=similarity_config,
            clustering=clustering_config,
            embedding=embedding_config,
            active_learning=active_learning_config,
            collective=collective_config,
            canonical_etl=canonical_etl_config,
            edges=edges_config,
            scope=scope,
        )

    def _get_blocking_field_names(self) -> List[str]:
        """
        Extract normalised blocking field names from config.

        Delegates to ``BlockingConfig.parse_fields()`` (H3 — single canonical
        implementation; no local duplication).
        """
        names, _ = self.blocking.parse_fields()
        return names
    
    def validate(self) -> List[str]:
        """
        Validate configuration.
        
        Returns:
            List of validation errors (empty if valid)
        """
        errors = []
        
        # Validate blocking: the section itself, or each strategy it runs.
        try:
            self.effective_scope()
        except ValueError as exc:
            errors.append(f"scope: {exc}")
            scope_ok = False
        else:
            scope_ok = True
        if self.blocking.strategy_entries:
            if self.blocking.merge_mode not in BlockingConfig.VALID_MERGE_MODES:
                errors.append(
                    f"blocking.merge_mode must be one of {BlockingConfig.VALID_MERGE_MODES}, "
                    f"got: {self.blocking.merge_mode!r}"
                )
            for i, entry in enumerate(self.blocking.strategy_entries):
                prefix = f"blocking.strategies[{i}]"
                if not isinstance(entry, dict) or not entry.get("strategy"):
                    errors.append(f"{prefix} must be a mapping that names its strategy")
                    continue
                if "strategies" in entry:
                    errors.append(f"{prefix}: strategies cannot be nested")
                errors.extend(self._blocking_errors(self.blocking.with_overrides(entry), prefix, scope_ok))
        else:
            errors.extend(self._blocking_errors(self.blocking, "blocking", scope_ok))
        errors.extend(self.edges.validate())
        if isinstance(self.scope, dict):
            for field, value in self.scope.items():
                if field in self.edges.metadata and self.edges.metadata[field] != value:
                    errors.append(
                        f"edges.metadata[{field!r}] is {self.edges.metadata[field]!r} but "
                        f"scope sets it to {value!r}"
                    )
        if self.scope and self.entity_type == 'address':
            errors.append("scope: address resolution runs its own blocking and ignores a scope")
        
        # Validate similarity
        if not 0.0 <= self.similarity.threshold <= 1.0:
            errors.append(
                f"similarity.threshold must be between 0.0 and 1.0, "
                f"got: {self.similarity.threshold}"
            )
        
        from ..similarity.weighted_field_similarity import WeightedFieldSimilarity as _WFS
        field_algorithms = tuple(_WFS.ALGORITHMS)
        text_algorithms = tuple(a for a in field_algorithms if a not in _WFS.VECTOR_ALGORITHMS)
        for field_name, algo in self.similarity.field_algorithms.items():
            if algo not in field_algorithms:
                errors.append(
                    f"similarity.field_algorithms[{field_name!r}] must be one of "
                    f"{field_algorithms}, got: {algo}"
                )
        if self.similarity.algorithm not in text_algorithms:
            errors.append(
                f"similarity.algorithm must be one of {text_algorithms}, "
                f"got: {self.similarity.algorithm}"
            )
        for field_name, policy in self.similarity.field_policies.items():
            if policy not in _WFS.FIELD_POLICIES:
                errors.append(
                    f"similarity.field_policies[{field_name!r}] must be one of "
                    f"{sorted(_WFS.FIELD_POLICIES)}, got: {policy!r}"
                )
        errors.extend(_normalization_errors(self.similarity.normalization))
        
        if self.similarity.field_weights:
            if not all(w >= 0 for w in self.similarity.field_weights.values()):
                errors.append("similarity.field_weights must be non-negative")
        graph_context = getattr(self.similarity, "graph_context", None)
        if graph_context is not None:
            errors.extend(graph_context.validate())
            if graph_context.enabled:
                produced = set(graph_context.feature_field_names())
                for field in self.similarity.field_weights:
                    if field.startswith("graph_") and field not in produced:
                        errors.append(
                            f"similarity.field_weights[{field!r}] names a graph feature the "
                            f"graph context does not produce; it produces {sorted(produced)}"
                        )
        if not isinstance(self.similarity.transformers, dict):
            errors.append("similarity.transformers must be a dictionary")
        else:
            for field, spec in self.similarity.transformers.items():
                if not isinstance(field, str) or not field:
                    errors.append("similarity.transformers keys must be non-empty strings")
                    continue
                if not isinstance(spec, (str, dict, list)):
                    errors.append(
                        f"similarity.transformers['{field}'] must be a string, dict, or list"
                    )
        
        # Validate clustering
        if self.clustering.algorithm not in ('wcc',):
            errors.append(
                f"clustering.algorithm must be 'wcc', got: {self.clustering.algorithm}"
            )
        
        if self.clustering.backend not in ClusteringConfig.VALID_BACKENDS:
            errors.append(
                f"clustering.backend must be one of {ClusteringConfig.VALID_BACKENDS}, "
                f"got: {self.clustering.backend}"
            )
        
        if self.clustering.min_cluster_size < 1:
            errors.append(
                f"clustering.min_cluster_size must be >= 1, "
                f"got: {self.clustering.min_cluster_size}"
            )
        
        # Validate embedding configuration if present
        if self.embedding:
            embedding_errors = self.embedding.validate()
            errors.extend([f"embedding.{e}" for e in embedding_errors])
        if self.active_learning:
            active_learning_errors = self.active_learning.validate()
            errors.extend([f"active_learning.{e}" for e in active_learning_errors])

        if getattr(self, "collective", None):
            errors.extend(self.collective.validate())
        if self.canonical_etl:
            etl_errors = self.canonical_etl.validate()
            errors.extend([f"etl.canonical.{e}" for e in etl_errors])
        
        return errors
    
    def _blocking_errors(self, blocking: BlockingConfig, prefix: str, scope_ok: bool) -> List[str]:
        """Errors in one blocking configuration: the section, or one entry."""
        errors: List[str] = []
        try:
            validate_field_filters(blocking.filters)
        except ValueError as exc:
            errors.append(f"{prefix}.filters: {exc}")
        else:
            if scope_ok:
                try:
                    self.effective_blocking_filters(blocking)
                except ValueError as exc:
                    errors.append(f"scope: {exc}")
        if blocking.max_block_size < blocking.min_block_size:
            errors.append(
                f"{prefix}.max_block_size ({blocking.max_block_size}) must be >= "
                f"{prefix}.min_block_size ({blocking.min_block_size})"
            )
        if blocking.strategy not in BlockingConfig.VALID_STRATEGIES:
            errors.append(
                f"{prefix}.strategy must be 'exact', 'arangosearch', 'bm25', 'vector', 'lsh', "
                f"or 'graph_embedding', got: {blocking.strategy}"
            )
        if blocking.strategy == 'graph_embedding' and not blocking.edge_collection:
            errors.append(f"{prefix}.edge_collection is required for the 'graph_embedding' strategy")
        # For exact blocking, fields must be provided so a composite key can be
        # built. Address ER is handled by AddressERService and may ignore the
        # generic blocking config.
        if self.entity_type != 'address' and blocking.strategy == 'exact':
            if not blocking.parse_fields()[0]:
                errors.append(f"{prefix}.fields must be provided when the strategy is 'exact'")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        result = {
            'entity_resolution': {
                'entity_type': self.entity_type,
                'collection_name': self.collection_name,
                'edge_collection': self.edge_collection,
                'cluster_collection': self.cluster_collection,
                'blocking': self.blocking.to_dict(),
                'similarity': self.similarity.to_dict(),
                'clustering': self.clustering.to_dict()
            }
        }
        
        if self.embedding:
            result['entity_resolution']['embedding'] = self.embedding.to_dict()
        if self.active_learning:
            result['entity_resolution']['active_learning'] = self.active_learning.to_dict()
        if getattr(self, "collective", None) and self.collective.enabled:
            result['entity_resolution']['collective'] = self.collective.to_dict()
        if self.canonical_etl:
            result['entity_resolution'].setdefault('etl', {})['canonical'] = self.canonical_etl.to_dict()
        if self.edges.to_dict():
            result['entity_resolution']['edges'] = self.edges.to_dict()
        if self.scope:
            result['entity_resolution']['scope'] = dict(self.scope)
        
        return result
    
    def to_yaml(self, output_path: Optional[Union[str, Path]] = None) -> str:
        """
        Convert to YAML string or write to file.
        
        Args:
            output_path: Optional path to write YAML file
        
        Returns:
            YAML string
        """
        yaml_str = yaml.dump(self.to_dict(), default_flow_style=False, sort_keys=False)
        
        if output_path:
            output_path = Path(output_path)
            with open(output_path, 'w') as f:
                f.write(yaml_str)
        
        return yaml_str
    
    def __repr__(self) -> str:
        """String representation."""
        return (f"ERPipelineConfig("
                f"entity_type='{self.entity_type}', "
                f"collection='{self.collection_name}')")

