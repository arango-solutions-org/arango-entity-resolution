"""
Weakly Connected Components (WCC) clustering service.

This service finds connected components in the similarity graph using
AQL graph traversal. Provides production-grade clustering with validation
and comprehensive statistics.
"""

from typing import List, Dict, Any, Mapping, Optional
from arango.database import StandardDatabase
from arango.collection import EdgeCollection, StandardCollection
import time
from datetime import datetime
import logging

from ..utils.graph_utils import format_vertex_id, extract_key_from_vertex_id
from ..utils.scope import (
    active_edges_query,
    cluster_key_for,
    own_id_prefixes,
    record_in_scope_conditions,
    validate_scope,
)
from ..utils.validation import validate_collection_name
from ..utils.result_collections import resolve_result_collections


class WCCClusteringService:
    """
    Weakly Connected Components clustering using AQL graph traversal.
    
    Finds connected components in the similarity graph using server-side
    AQL graph traversal. This is efficient, works on all modern ArangoDB
    installations (3.11+), and handles graphs with millions of edges.
    
    Key features:
    - Server-side processing (no need to fetch edges to Python)
    - AQL graph traversal for efficiency
    - Configurable minimum cluster size
    - Cluster storage with metadata
    - Validation and statistics
    - Works with any edge collection
    
    Future enhancement: GAE (Graph Analytics Engine) support for
    extremely large graphs (millions of edges).
    
    Example:
        ```python
        service = WCCClusteringService(
            db=db,
            edge_collection="companies_similarity_edges",
            cluster_collection="companies_clusters",
            vertex_collection="companies"
        )
        
        clusters = service.cluster(store_results=True)
        
        # Get statistics
        stats = service.get_statistics()
        print(f"Found {stats['total_clusters']} clusters")
        ```
    """
    
    def __init__(
        self,
        db: StandardDatabase,
        edge_collection: Optional[str] = None,
        cluster_collection: Optional[str] = None,
        vertex_collection: Optional[str] = None,
        min_cluster_size: int = 2,
        graph_name: Optional[str] = None,
        backend: str = "auto",
        use_bulk_fetch: Optional[bool] = None,
        auto_select_threshold_edges: int = 2_000_000,
        sparse_backend_enabled: bool = True,
        gae_config=None,
        scope: Optional[Mapping[str, Any]] = None,
    ):
        """
        Initialize WCC clustering service.
        
        Args:
            db: ArangoDB database connection
            edge_collection: Edge collection containing similarity edges. Default
                "<vertex_collection>_similarity_edges", or "similarTo" without a
                vertex_collection.
            cluster_collection: Collection to store cluster results. Default
                "<vertex_collection>_clusters", or "entity_clusters" without a
                vertex_collection.
            vertex_collection: Vertex collection name (for _from/_to parsing).
                If None, will auto-detect from edges.
            min_cluster_size: Minimum entities per cluster to store. Default 2.
            graph_name: Named graph to use (optional). If None, will use
                anonymous graph traversal.
            backend: Clustering backend to use.  Default ``auto`` (since 3.5.0).
            use_bulk_fetch: Deprecated -- use ``backend`` instead.
                ``True`` maps to ``python_dfs``, ``False`` to ``aql_graph``.
            auto_select_threshold_edges: Edge count above which ``auto`` prefers
                ``python_sparse`` or GAE. Default 2M.
            sparse_backend_enabled: Whether ``auto`` may select ``python_sparse``.
            gae_config: Optional GAEClusteringConfig for GAE backend.
            scope: Optional ``{field: value}``. Only edges whose two records
                carry these values are clustered; storing replaces only this
                scope's clusters, which get stable keys (the scope's values plus
                a hash of the members) and carry the scope. Needs
                ``vertex_collection``.
        """
        import warnings

        if vertex_collection:
            validate_collection_name(vertex_collection)
        edge_collection, cluster_collection = resolve_result_collections(
            db, vertex_collection, edge_collection, cluster_collection
        )
        self.db = db
        self.edge_collection_name = validate_collection_name(edge_collection)
        self.cluster_collection_name = validate_collection_name(cluster_collection)
        self.vertex_collection = validate_collection_name(vertex_collection) if vertex_collection else None
        self.min_cluster_size = min_cluster_size
        self.graph_name = graph_name
        self.auto_select_threshold_edges = auto_select_threshold_edges
        self.sparse_backend_enabled = sparse_backend_enabled
        self.gae_config = gae_config
        self.scope = validate_scope(scope)
        if self.scope and not vertex_collection:
            raise ValueError("a scoped clustering run needs vertex_collection")

        if use_bulk_fetch is not None:
            warnings.warn(
                "WCCClusteringService.use_bulk_fetch is deprecated and will be "
                "removed in a future release. Use backend= instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            self.backend = "python_dfs" if use_bulk_fetch else "aql_graph"
        else:
            self.backend = backend

        # Keep use_bulk_fetch in sync for any code that still reads it
        self.use_bulk_fetch = self.backend != "aql_graph"
        
        # Initialize logger
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
        
        # Get collections
        self.edge_collection: EdgeCollection = db.collection(self.edge_collection_name)
        
        # Create cluster collection if it doesn't exist
        if not db.has_collection(self.cluster_collection_name):
            self.cluster_collection: StandardCollection = db.create_collection(self.cluster_collection_name)
        else:
            self.cluster_collection = db.collection(self.cluster_collection_name)
        
        # Statistics tracking
        self._stats = {
            'total_clusters': 0,
            'total_entities_clustered': 0,
            'avg_cluster_size': 0.0,
            'max_cluster_size': 0,
            'min_cluster_size': 0,
            'cluster_size_distribution': {},
            'backend_used': self.backend,
            'execution_time_seconds': 0.0,
            'timestamp': None
        }
    
    def cluster(
        self,
        store_results: bool = True,
        truncate_existing: bool = True
    ) -> List[List[str]]:
        """
        Run WCC clustering on similarity edges using AQL graph traversal.
        
        Args:
            store_results: Store clusters in cluster_collection. Default True.
            truncate_existing: Clear existing clusters before storing. Default True.
        
        Returns:
            List of clusters, each cluster is a list of document keys:
            [
                ["doc1", "doc2", "doc3"],  # Cluster 1
                ["doc4", "doc5"],          # Cluster 2
                ...
            ]
        
        Performance: Server-side processing, efficient for graphs up to
        millions of edges.
        """
        start_time = time.time()
        
        backend_impl = self._get_backend()
        self.logger.info("Using clustering backend: %s", backend_impl.backend_name())
        clusters = backend_impl.cluster()
        
        # Filter by minimum cluster size
        filtered_clusters = [
            cluster for cluster in clusters
            if len(cluster) >= self.min_cluster_size
        ]
        
        # Store results if requested
        if store_results:
            if truncate_existing:
                self._remove_existing_clusters()
            self._store_clusters(filtered_clusters)
        
        execution_time = time.time() - start_time
        self._stats['backend_used'] = backend_impl.backend_name()
        if hasattr(backend_impl, 'gae_job_id') and backend_impl.gae_job_id:
            self._stats['gae_job_id'] = backend_impl.gae_job_id
            self._stats['gae_runtime_seconds'] = backend_impl.gae_runtime_seconds
        self._update_statistics(filtered_clusters, execution_time)
        
        return filtered_clusters
    
    def get_cluster_by_member(self, member_key: str) -> Optional[Dict[str, Any]]:
        """
        Find cluster containing a specific member.
        
        Args:
            member_key: Document key to search for
        
        Returns:
            Cluster record or None if not found
        
        Example:
            ```python
            cluster = service.get_cluster_by_member("company_123")
            if cluster:
                print(f"Company 123 is in cluster {cluster['cluster_id']}")
                print(f"Cluster has {cluster['size']} members")
            ```
        """
        # Format member key properly
        member_id = self._format_vertex_id(member_key)
        
        query = """
        FOR cluster IN @@cluster_collection
            FILTER @member_id IN cluster.members
            RETURN cluster
        """
        
        cursor = self.db.aql.execute(query, bind_vars={
            '@cluster_collection': self.cluster_collection_name,
            'member_id': member_id,
        })
        results = list(cursor)
        
        return results[0] if results else None
    
    def get_statistics(self) -> Dict[str, Any]:
        """
        Get clustering statistics.
        
        Returns:
            Statistics dictionary:
            {
                "total_clusters": 234,
                "total_entities_clustered": 1523,
                "avg_cluster_size": 6.5,
                "max_cluster_size": 45,
                "min_cluster_size": 2,
                "cluster_size_distribution": {
                    "2": 120,
                    "3": 56,
                    "4-10": 45,
                    "11-50": 13
                },
                "algorithm_used": "aql_graph_traversal",
                "execution_time_seconds": 3.4,
                "timestamp": "2025-11-12T14:30:22"
            }
        """
        return self._stats.copy()
    
    def validate_clusters(self, max_cluster_size: Optional[int] = None) -> Dict[str, Any]:
        """
        Validate cluster quality and consistency.

        Checks:
        - No overlapping clusters (each entity in at most one cluster)
        - All edges respected (connected entities in same cluster)
        - Minimum size requirement met
        - Oversized clusters flagged (runaway transitive closure)

        Args:
            max_cluster_size: Flag clusters larger than this. Defaults to
                ``config.er.max_cluster_size`` (100) when available, else 100.

        On the oversized check: weakly connected components take the transitive
        closure, so a single spurious edge bridging two otherwise-separate groups
        collapses both into one cluster. That is entity resolution's signature
        failure mode — expensive to reverse and easy to miss, because the run
        reports success and the cluster count merely looks lower.

        Oversized clusters are FLAGGED, never dropped. The legacy
        ``ClusteringService`` discarded them (``len(members) <= max_cluster_size``),
        which silently removes those records from the output entirely; surfacing
        the problem is right, deleting the evidence is not. Use
        ``ClusterRepairService`` to analyse coherence and propose splits.

        Returns:
            Validation results:
            {
                "valid": True,
                "issues": [],
                "checks_performed": [
                    "no_overlapping_clusters",
                    "all_edges_respected",
                    "min_size_requirement"
                ],
                "entities_checked": 1523,
                "edges_checked": 845
            }
        """
        issues = []
        checks_performed = []
        
        # Check 1: No overlapping clusters
        checks_performed.append("no_overlapping_clusters")
        entity_to_cluster = {}
        
        cluster_docs = [c for c in self.cluster_collection if self._is_own_cluster(c)]
        for cluster_doc in cluster_docs:
            cluster_id = cluster_doc.get('cluster_id')
            members = cluster_doc.get('member_keys', [])
            
            for member in members:
                if member in entity_to_cluster:
                    issues.append({
                        'type': 'overlapping_clusters',
                        'entity': member,
                        'clusters': [entity_to_cluster[member], cluster_id]
                    })
                else:
                    entity_to_cluster[member] = cluster_id
        
        # Check 2: Minimum size requirement
        checks_performed.append("min_size_requirement")
        for cluster_doc in cluster_docs:
            size = cluster_doc.get('size', 0)
            if size < self.min_cluster_size:
                issues.append({
                    'type': 'below_min_size',
                    'cluster_id': cluster_doc.get('cluster_id'),
                    'size': size,
                    'min_required': self.min_cluster_size
                })
        
        # Check 3: Oversized clusters (runaway transitive closure)
        checks_performed.append("max_size_requirement")
        size_limit = max_cluster_size
        if size_limit is None:
            size_limit = getattr(
                getattr(getattr(self, "config", None), "er", None),
                "max_cluster_size",
                None,
            ) or 100
        for cluster_doc in cluster_docs:
            size = cluster_doc.get('size', 0)
            if size > size_limit:
                issues.append({
                    'type': 'above_max_size',
                    'cluster_id': cluster_doc.get('cluster_id'),
                    'size': size,
                    'max_allowed': size_limit,
                    'hint': (
                        'A single spurious edge can chain separate groups into one '
                        'component. Run cluster repair to check coherence and '
                        'propose a split.'
                    ),
                })

        # Check 4: Sample edge validation (check some edges are respected)
        checks_performed.append("sample_edges_validated")
        # Only edges clustering follows can be disrespected: one a reviewer
        # rejected, or another collection's, is meant to cross clusters.
        edge_bind: Dict[str, Any] = {}
        edges_sample = list(self.db.aql.execute(
            active_edges_query(
                self.edge_collection_name, self.vertex_collection, self.scope, edge_bind,
                tail="LIMIT 100 RETURN {_from: e._from, _to: e._to}",
            ),
            bind_vars=edge_bind,
        ))
        edges_checked = 0
        
        for edge in edges_sample:
            from_key = self._extract_key_from_vertex_id(edge.get('_from', ''))
            to_key = self._extract_key_from_vertex_id(edge.get('_to', ''))
            
            from_cluster = entity_to_cluster.get(from_key)
            to_cluster = entity_to_cluster.get(to_key)
            
            if from_cluster != to_cluster:
                issues.append({
                    'type': 'edge_not_respected',
                    'from': from_key,
                    'to': to_key,
                    'from_cluster': from_cluster,
                    'to_cluster': to_cluster
                })
            
            edges_checked += 1
        
        return {
            'valid': len(issues) == 0,
            'issues': issues,
            'checks_performed': checks_performed,
            'entities_checked': len(entity_to_cluster),
            'edges_checked': edges_checked
        }
    
    def _is_own_cluster(self, cluster_doc: Dict[str, Any]) -> bool:
        """Whether a stored cluster holds this service's records, not another collection's."""
        members = cluster_doc.get("members") or []
        if not self.vertex_collection or not members:
            return True
        return str(members[0]).startswith(tuple(own_id_prefixes(self.vertex_collection)))

    def _get_backend(self):
        """Instantiate the selected clustering backend."""
        from .clustering_backends.python_dfs import PythonDFSBackend
        from .clustering_backends.python_union_find import PythonUnionFindBackend
        from .clustering_backends.aql_graph import AQLGraphBackend

        if self.backend == "auto":
            return self._auto_select_backend()
        if self.backend == "python_union_find":
            return PythonUnionFindBackend(
                self.db, self.edge_collection_name, self.vertex_collection, scope=self.scope
            )
        if self.backend in ("python_dfs", "bulk_python_dfs"):
            return PythonDFSBackend(
                self.db, self.edge_collection_name, self.vertex_collection, scope=self.scope
            )
        if self.backend == "python_sparse":
            from .clustering_backends.python_sparse import PythonSparseBackend
            return PythonSparseBackend(
                self.db, self.edge_collection_name, self.vertex_collection, scope=self.scope
            )
        if self.backend == "gae_wcc":
            from .clustering_backends.gae_wcc import GAEWCCBackend
            return GAEWCCBackend(
                self.db, self.edge_collection_name, self.vertex_collection,
                self.gae_config, scope=self.scope,
            )
        if self.backend == "aql_graph":
            return AQLGraphBackend(
                self.db,
                self.edge_collection_name,
                self.vertex_collection,
                self.graph_name,
                scope=self.scope,
            )
        raise ValueError(f"Unknown clustering backend: {self.backend!r}")

    def _auto_select_backend(self):
        """Pick the best backend based on edge count, GAE, and availability."""
        from .clustering_backends.python_union_find import PythonUnionFindBackend

        edge_count = self.edge_collection.count()
        self.logger.info(
            "Auto-selecting backend (edge_count=%s, threshold=%s, sparse_enabled=%s)",
            f"{edge_count:,}",
            f"{self.auto_select_threshold_edges:,}",
            self.sparse_backend_enabled,
        )

        # Try GAE first when enabled and above threshold
        if self.gae_config and self.gae_config.enabled and edge_count > self.auto_select_threshold_edges:
            try:
                from .clustering_backends.gae_wcc import GAEWCCBackend
                gae = GAEWCCBackend(
                    self.db, self.edge_collection_name,
                    self.vertex_collection, self.gae_config, scope=self.scope,
                )
                if gae.is_available():
                    self.logger.info("Auto-selected gae_wcc (GAE available, edge_count > threshold)")
                    return gae
                self.logger.info("GAE enabled but not available; trying local backends")
            except Exception as exc:
                self.logger.warning("GAE probe failed: %s; trying local backends", exc)

        # Try python_sparse for large graphs
        if self.sparse_backend_enabled and edge_count > self.auto_select_threshold_edges:
            try:
                from .clustering_backends.python_sparse import PythonSparseBackend
                self.logger.info("Auto-selected python_sparse (edge_count > threshold)")
                return PythonSparseBackend(
                    self.db, self.edge_collection_name, self.vertex_collection,
                    scope=self.scope,
                )
            except ImportError:
                self.logger.info("scipy not available; falling back to python_union_find")

        self.logger.info("Auto-selected python_union_find")
        return PythonUnionFindBackend(
            self.db, self.edge_collection_name, self.vertex_collection, scope=self.scope
        )

    def _remove_existing_clusters(self) -> None:
        """Clear the clusters this run replaces: this collection's, or one scope's.

        The cluster collection may be shared (through 3.16 the pipeline's default
        was one name for every collection). Truncating it deleted the clusters of every other
        collection resolved in the same database. Clusters are recognised by
        their first member; ones with no members, or with the ``vertices/``
        placeholder written when no collection was given, belong to nobody else
        and go too.

        A scoped run removes the clusters stamped with its scope, and unstamped
        ones whose first member is a record in it, which is what a steward's
        re-cluster or an unscoped earlier run leaves behind. Other scopes'
        clusters are untouched; truncating them is what made a shared cluster
        collection unusable.
        """
        if not self.scope:
            if not self.vertex_collection:
                self.cluster_collection.truncate()
                return
            self.db.aql.execute(
                "FOR c IN @@clusters LET first = FIRST(c.members || []) "
                "FILTER first == null OR STARTS_WITH(first, @own_prefixes) "
                "REMOVE c IN @@clusters",
                bind_vars={
                    "@clusters": self.cluster_collection_name,
                    "own_prefixes": own_id_prefixes(self.vertex_collection),
                },
            )
            return
        bind_vars: Dict[str, Any] = {
            "@clusters": self.cluster_collection_name, "scope": self.scope,
        }
        first = " AND ".join(record_in_scope_conditions("m", self.scope, bind_vars))
        self.db.aql.execute(
            "FOR c IN @@clusters "
            "FILTER c.scope == @scope OR (c.scope == null AND "
            "  (LET m = DOCUMENT(FIRST(c.members || [])) RETURN m != null AND " + first + ")[0]) "
            "REMOVE c IN @@clusters",
            bind_vars=bind_vars,
        )

    def _store_clusters(self, clusters: List[List[str]]):
        """
        Store clusters in the cluster collection.

        Unscoped clusters keep their positional keys (``cluster_000000``...),
        prefixed with the vertex collection when other collections' clusters are
        stored beside them, whose positional keys would collide with these.
        Scoped clusters are keyed by :func:`cluster_key_for`, so the same
        members in the same scope always land on the same document, and carry
        ``scope``.
        
        Args:
            clusters: List of clusters to store
        """
        cluster_docs = []
        quality_by_members = self._compute_cluster_quality(clusters)
        shared = bool(self.vertex_collection) and self._holds_other_collections_clusters()
        key_prefix = f"{self.vertex_collection}_cluster" if shared else "cluster"
        
        for i, cluster_members in enumerate(clusters):
            if self.scope:
                key = cluster_key_for(cluster_members, self.scope)
                cluster_doc = {'_key': key, 'cluster_id': key, 'scope': dict(self.scope)}
            else:
                cluster_doc = {'_key': f'{key_prefix}_{i:06d}', 'cluster_id': i}
            cluster_doc.update({
                'size': len(cluster_members),
                'members': [self._format_vertex_id(k) for k in cluster_members],
                'member_keys': cluster_members,
                'timestamp': datetime.now().isoformat(),
                'method': 'aql_graph_traversal'
            })
            cluster_doc.update(quality_by_members.get(tuple(sorted(cluster_members)), {}))
            cluster_docs.append(cluster_doc)
        
        if cluster_docs:
            # Insert in batches. A scoped key may already hold a steward
            # re-cluster of the same members, so scoped writes replace it.
            write_options = {'overwrite_mode': 'replace'} if self.scope else {}
            batch_size = 1000
            for i in range(0, len(cluster_docs), batch_size):
                batch = cluster_docs[i:i + batch_size]
                self.cluster_collection.insert_many(batch, **write_options)

    def _holds_other_collections_clusters(self) -> bool:
        """Whether the cluster collection has clusters of another collection."""
        cursor = self.db.aql.execute(
            "FOR c IN @@clusters LET first = FIRST(c.members || []) "
            "FILTER first != null AND NOT STARTS_WITH(first, @vertex_prefix) "
            "LIMIT 1 RETURN 1",
            bind_vars={
                "@clusters": self.cluster_collection_name,
                "vertex_prefix": f"{self.vertex_collection}/",
            },
        )
        return bool(list(cursor))

    def _compute_cluster_quality(self, clusters: List[List[str]]) -> Dict[tuple[str, ...], Dict[str, Any]]:
        """Compute quality metrics for stored clusters from existing edge similarities."""
        if not clusters:
            return {}

        membership: Dict[str, tuple[str, ...]] = {}
        for cluster_members in clusters:
            cluster_key = tuple(sorted(cluster_members))
            for member in cluster_members:
                membership[member] = cluster_key

        # Suppressed edges are excluded from quality metrics so coherence
        # reflects the post-feedback graph; a scope reads only its own edges.
        bind_vars: Dict[str, Any] = {}
        edges_query = active_edges_query(
            self.edge_collection_name, self.vertex_collection, self.scope, bind_vars,
            tail="RETURN {from: e._from, to: e._to, similarity: e.similarity}",
        )

        try:
            cursor = self.db.aql.execute(edges_query, bind_vars=bind_vars)
            edges = list(cursor)
        except Exception as exc:
            self.logger.warning("Failed to compute cluster quality metadata: %s", exc)
            return {}

        aggregates: Dict[tuple[str, ...], Dict[str, Any]] = {}
        for cluster_members in clusters:
            cluster_key = tuple(sorted(cluster_members))
            aggregates[cluster_key] = {
                'edge_count': 0,
                'similarity_sum': 0.0,
                'min_similarity': None,
                'max_similarity': None,
            }

        seen_pairs: set[tuple[tuple[str, ...], str, str]] = set()
        for edge in edges:
            from_key = self._extract_key_from_vertex_id(edge.get('from', ''))
            to_key = self._extract_key_from_vertex_id(edge.get('to', ''))
            if not from_key or not to_key:
                continue

            cluster_key = membership.get(from_key)
            if not cluster_key or cluster_key != membership.get(to_key):
                continue

            pair_key = tuple(sorted((from_key, to_key)))
            dedupe_key = (cluster_key, pair_key[0], pair_key[1])
            if dedupe_key in seen_pairs:
                continue
            seen_pairs.add(dedupe_key)

            similarity = edge.get('similarity')
            if similarity is None:
                similarity = 0.0
            similarity = float(similarity)

            agg = aggregates[cluster_key]
            agg['edge_count'] += 1
            agg['similarity_sum'] += similarity
            agg['min_similarity'] = similarity if agg['min_similarity'] is None else min(agg['min_similarity'], similarity)
            agg['max_similarity'] = similarity if agg['max_similarity'] is None else max(agg['max_similarity'], similarity)

        quality: Dict[tuple[str, ...], Dict[str, Any]] = {}
        for cluster_members in clusters:
            cluster_key = tuple(sorted(cluster_members))
            agg = aggregates[cluster_key]
            cluster_size = len(cluster_members)
            possible_edges = cluster_size * (cluster_size - 1) / 2 if cluster_size > 1 else 0
            density = round(agg['edge_count'] / possible_edges, 4) if possible_edges else 0.0
            average_similarity = (
                round(agg['similarity_sum'] / agg['edge_count'], 4)
                if agg['edge_count'] > 0 else None
            )
            min_similarity = round(agg['min_similarity'], 4) if agg['min_similarity'] is not None else None
            max_similarity = round(agg['max_similarity'], 4) if agg['max_similarity'] is not None else None
            quality_score = round(self._calculate_quality_score(density, average_similarity), 4)

            quality[cluster_key] = {
                'edge_count': agg['edge_count'],
                'average_similarity': average_similarity,
                'min_similarity': min_similarity,
                'max_similarity': max_similarity,
                'density': density,
                'quality_score': quality_score,
            }

        return quality

    @staticmethod
    def _calculate_quality_score(density: float, average_similarity: Optional[float]) -> float:
        """Simple composite score for downstream trust/review decisions."""
        similarity = average_similarity if average_similarity is not None else 0.0
        return min(1.0, (density * 0.4) + (similarity * 0.6))
    
    def _update_statistics(self, clusters: List[List[str]], execution_time: float):
        """Update internal statistics."""
        if not clusters:
            self._stats.update({
                'total_clusters': 0,
                'total_entities_clustered': 0,
                'execution_time_seconds': round(execution_time, 2),
                'timestamp': datetime.now().isoformat()
            })
            return
        
        sizes = [len(c) for c in clusters]
        total_entities = sum(sizes)
        
        # Calculate size distribution
        distribution = {
            '2': len([s for s in sizes if s == 2]),
            '3': len([s for s in sizes if s == 3]),
            '4-10': len([s for s in sizes if 4 <= s <= 10]),
            '11-50': len([s for s in sizes if 11 <= s <= 50]),
            '51+': len([s for s in sizes if s > 50])
        }
        
        self._stats.update({
            'total_clusters': len(clusters),
            'total_entities_clustered': total_entities,
            'avg_cluster_size': round(total_entities / len(clusters), 2),
            'max_cluster_size': max(sizes),
            'min_cluster_size': min(sizes),
            'cluster_size_distribution': distribution,
            'execution_time_seconds': round(execution_time, 2),
            'timestamp': datetime.now().isoformat()
        })
    
    def _format_vertex_id(self, key: str) -> str:
        """
        Format a document key as a vertex ID.
        
        Note:
            This method now delegates to the shared graph_utils.format_vertex_id()
            for consistency across the codebase.
        """
        return format_vertex_id(key, self.vertex_collection)
    
    def _extract_key_from_vertex_id(self, vertex_id: str) -> Optional[str]:
        """
        Extract document key from vertex ID.
        
        Note:
            This method now delegates to the shared graph_utils.extract_key_from_vertex_id()
            for consistency across the codebase.
        """
        return extract_key_from_vertex_id(vertex_id)
    
    def __repr__(self) -> str:
        """String representation."""
        return (f"WCCClusteringService("
                f"edge_collection='{self.edge_collection_name}', "
                f"min_cluster_size={self.min_cluster_size})")

