"""``clustering:`` in pipeline config: the WCC backend and its GAE settings."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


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
