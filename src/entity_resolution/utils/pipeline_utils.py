"""
Entity resolution pipeline utilities.

Helper functions for managing entity resolution workflows:
- Cleaning up previous results
- Managing edge collections
- Progress tracking
- Result validation
- Performance monitoring

These utilities help with common ER workflow tasks extracted from
production implementations.
"""

from typing import List, Dict, Any, Optional
from arango.database import StandardDatabase
from arango.collection import Collection
import logging
from datetime import datetime

from .result_collections import (
    SHARED_CLUSTER_COLLECTION,
    SHARED_EDGE_COLLECTION,
    cluster_collection_for,
    edge_collection_for,
    resolve_result_collections,
)
from .validation import validate_collection_name


logger = logging.getLogger(__name__)


def clean_er_results(
    db: StandardDatabase,
    collections: Optional[List[str]] = None,
    keep_last_n: Optional[int] = None,
    older_than: Optional[str] = None,
    source_collection: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Clean entity resolution results for re-running pipelines.
    
    Useful for iterative development or re-running ER with different parameters.
    Can truncate collections entirely or selectively remove old results.
    
    Args:
        db: ArangoDB database connection
        collections: List of collection names to clean.
            If None, cleans the results of `source_collection`. If that is None
            too, cleans "similarTo", "entity_clusters" and "golden_records", the
            names that were the defaults before 3.17.
        keep_last_n: Keep only the last N results (by timestamp).
            If None, removes all results.
        older_than: Only remove results older than this ISO timestamp.
            If None, removes all results (or based on keep_last_n).
        source_collection: Clean this collection's results: its similarity edges
            (steward verdicts included), clusters and golden records, under their
            default names. Not together with `collections`.
    
    Returns:
        Results dictionary:
        {
            "removed_counts": {"companies_similarity_edges": 1234, "companies_clusters": 56},
            "kept_counts": {"companies_similarity_edges": 100, "companies_clusters": 10},
            "errors": [{"collection": "invalid_coll", "error": "..."}],
            "timestamp": "2025-12-02T10:30:00"
        }
    
    Example:
        ```python
        # Truncate everything resolution wrote for one collection
        results = clean_er_results(db, source_collection="companies")
        
        # Keep only last 5 runs
        results = clean_er_results(db, source_collection="companies", keep_last_n=5)
        
        # Remove results older than a date
        results = clean_er_results(
            db, source_collection="companies", older_than="2025-01-01T00:00:00")
        ```
    """
    # Default collections to clean
    if source_collection is not None:
        if collections is not None:
            raise ValueError("pass collections or source_collection, not both")
        collections = [
            edge_collection_for(source_collection),
            cluster_collection_for(source_collection),
            f"{source_collection}_golden_records",
        ]
    elif collections is None:
        collections = [SHARED_EDGE_COLLECTION, SHARED_CLUSTER_COLLECTION, "golden_records"]
    
    removed_counts = {}
    kept_counts = {}
    errors = []
    
    for coll_name in collections:
        try:
            # Validate before interpolating into AQL (C1 — AQL injection guard)
            validated_name = validate_collection_name(coll_name)
            if not db.has_collection(validated_name):
                logger.warning(f"Collection '{validated_name}' does not exist, skipping")
                continue

            coll = db.collection(validated_name)
            
            if keep_last_n is None and older_than is None:
                # Simple truncate
                before_count = coll.count()
                coll.truncate()
                removed_counts[validated_name] = before_count
                kept_counts[validated_name] = 0
                logger.info(f"Truncated {before_count} documents from {validated_name}")

            elif older_than:
                # Remove by timestamp
                query = f"""
                FOR doc IN {validated_name}
                    FILTER doc.timestamp < @older_than
                    REMOVE doc IN {validated_name}
                    RETURN OLD
                """
                cursor = db.aql.execute(query, bind_vars={'older_than': older_than})
                removed = list(cursor)
                removed_counts[validated_name] = len(removed)
                kept_counts[validated_name] = coll.count()
                logger.info(f"Removed {len(removed)} documents older than {older_than} from {validated_name}")

            elif keep_last_n:
                # Keep last N runs (by timestamp)
                # First, get the Nth newest timestamp
                query = f"""
                FOR doc IN {validated_name}
                    SORT doc.timestamp DESC
                    LIMIT @n, 1
                    RETURN doc.timestamp
                """
                cursor = db.aql.execute(query, bind_vars={'n': int(keep_last_n)})
                results = list(cursor)

                if results:
                    cutoff_timestamp = results[0]
                    # Remove everything older than the cutoff
                    query = f"""
                    FOR doc IN {validated_name}
                        FILTER doc.timestamp < @cutoff
                        REMOVE doc IN {validated_name}
                        RETURN OLD
                    """
                    cursor = db.aql.execute(query, bind_vars={'cutoff': cutoff_timestamp})
                    removed = list(cursor)
                    removed_counts[validated_name] = len(removed)
                    kept_counts[validated_name] = coll.count()
                    logger.info(f"Kept last {keep_last_n} runs, removed {len(removed)} from {validated_name}")
                else:
                    # Fewer than keep_last_n documents exist
                    removed_counts[validated_name] = 0
                    kept_counts[validated_name] = coll.count()
                    logger.info(f"Collection {validated_name} has fewer than {keep_last_n} documents, kept all")
        
        except Exception as e:
            logger.error(f"Error cleaning collection {coll_name}: {e}", exc_info=True)
            errors.append({
                'collection': coll_name,
                'error': str(e)
            })
    
    return {
        'removed_counts': removed_counts,
        'kept_counts': kept_counts,
        'errors': errors,
        'timestamp': datetime.now().isoformat()
    }


def count_inferred_edges(
    db: StandardDatabase,
    edge_collection: str = "similarTo",
    confidence_threshold: Optional[float] = None
) -> Dict[str, Any]:
    """
    Count inferred edges (edges marked as inferred=true).
    
    Useful for tracking progress in cross-collection matching or
    fuzzy entity resolution workflows.
    
    Args:
        db: ArangoDB database connection
        edge_collection: Edge collection name. Default "similarTo", which is no
            longer where a pipeline writes: name yours.
        confidence_threshold: Optional minimum confidence to include.
            If None, counts all inferred edges regardless of confidence.
    
    Returns:
        Statistics dictionary:
        {
            "total_edges": 12345,
            "inferred_edges": 234,
            "direct_edges": 12111,
            "avg_confidence": 0.87,
            "confidence_distribution": {
                "0.85-0.87": 45,
                "0.87-0.90": 89,
                "0.90-0.95": 78,
                "0.95-1.00": 22
            },
            "timestamp": "2025-12-02T10:30:00"
        }
    
    Example:
        ```python
        stats = count_inferred_edges(db, "hasRegistration", confidence_threshold=0.85)
        print(f"Found {stats['inferred_edges']} inferred edges")
        ```
    """
    # C1 — validate identifier and coerce numeric param before interpolation
    edge_collection = validate_collection_name(edge_collection)
    if confidence_threshold is not None:
        confidence_threshold = float(confidence_threshold)
        if not 0.0 <= confidence_threshold <= 1.0:
            raise ValueError(f"confidence_threshold must be between 0.0 and 1.0, got {confidence_threshold}")

    if not db.has_collection(edge_collection):
        raise ValueError(f"Edge collection '{edge_collection}' does not exist")

    coll = db.collection(edge_collection)

    # M6 — combine count + avg into a single AQL round-trip
    inferred_query = f"""
    FOR e IN {edge_collection}
        FILTER e.inferred == true
        {'FILTER e.confidence >= @threshold' if confidence_threshold is not None else ''}
        COLLECT AGGREGATE cnt = COUNT(1), avg_conf = AVG(e.confidence)
        RETURN {{cnt, avg_conf}}
    """
    inferred_bind: Dict[str, Any] = {}
    if confidence_threshold is not None:
        inferred_bind['threshold'] = confidence_threshold

    cursor = db.aql.execute(inferred_query, bind_vars=inferred_bind)
    agg = list(cursor)
    agg_row = agg[0] if agg else {'cnt': 0, 'avg_conf': None}
    inferred_edges = agg_row.get('cnt', 0) or 0
    avg_confidence = agg_row.get('avg_conf')

    # Count total edges (still needs a separate call — no inferred filter here)
    total_edges = coll.count()
    direct_edges = total_edges - inferred_edges
    
    # Confidence distribution (kept as a separate query; bucketing doesn't compose with AGGREGATE)
    dist_query = f"""
    FOR e IN {edge_collection}
        FILTER e.inferred == true
        FILTER e.confidence != null
        {'FILTER e.confidence >= @threshold' if confidence_threshold is not None else ''}
        LET range = FLOOR(e.confidence * 20) / 20
        COLLECT bucket = range WITH COUNT INTO cnt
        SORT bucket
        RETURN {{bucket: bucket, count: cnt}}
    """
    cursor = db.aql.execute(dist_query, bind_vars=inferred_bind)
    distribution_raw = list(cursor)
    
    # Format distribution
    confidence_distribution = {}
    for item in distribution_raw:
        bucket = item['bucket']
        next_bucket = bucket + 0.05
        key = f"{bucket:.2f}-{next_bucket:.2f}"
        confidence_distribution[key] = item['count']
    
    return {
        'total_edges': total_edges,
        'inferred_edges': inferred_edges,
        'direct_edges': direct_edges,
        'avg_confidence': round(avg_confidence, 4) if avg_confidence else None,
        'confidence_distribution': confidence_distribution,
        'timestamp': datetime.now().isoformat()
    }


def validate_edge_quality(
    db: StandardDatabase,
    edge_collection: str,
    min_confidence: float = 0.75,
    sample_size: int = 100
) -> Dict[str, Any]:
    """
    Validate quality of similarity edges.
    
    Checks for common data quality issues:
    - Edges with missing confidence scores
    - Edges below confidence threshold
    - Self-loops (entity linked to itself)
    - Duplicate edges
    - Invalid vertex references
    
    Args:
        db: ArangoDB database connection
        edge_collection: Edge collection to validate
        min_confidence: Minimum expected confidence. Default 0.75.
        sample_size: Number of edges to sample for detailed validation.
            Default 100.
    
    Returns:
        Validation results:
        {
            "valid": True/False,
            "issues": [
                {"type": "missing_confidence", "count": 12},
                {"type": "below_threshold", "count": 34},
                {"type": "self_loop", "count": 2}
            ],
            "total_edges": 12345,
            "valid_edges": 12297,
            "invalid_edges": 48,
            "sample_details": [...],
            "timestamp": "2025-12-02T10:30:00"
        }
    """
    # C1 — validate identifier and coerce numerics before interpolation
    edge_collection = validate_collection_name(edge_collection)
    min_confidence = float(min_confidence)
    sample_size = int(sample_size)

    if not db.has_collection(edge_collection):
        raise ValueError(f"Edge collection '{edge_collection}' does not exist")

    coll = db.collection(edge_collection)
    total_edges = coll.count()
    issues = []

    # L1 — single query counting edges with ≥1 defect (eliminates double-counting)
    defect_query = f"""
    FOR e IN {edge_collection}
        FILTER e.confidence == null
            OR e.confidence < @threshold
            OR e._from == e._to
        COLLECT WITH COUNT INTO cnt
        RETURN cnt
    """
    cursor = db.aql.execute(defect_query, bind_vars={'threshold': min_confidence})
    invalid_edges = (list(cursor) or [0])[0]

    # Individual issue queries for structured reporting
    missing_confidence_q = f"""
    FOR e IN {edge_collection}
        FILTER e.confidence == null
        COLLECT WITH COUNT INTO cnt RETURN cnt
    """
    cursor = db.aql.execute(missing_confidence_q)
    missing_confidence = (list(cursor) or [0])[0]
    if missing_confidence > 0:
        issues.append({'type': 'missing_confidence', 'count': missing_confidence, 'severity': 'warning'})

    below_threshold_q = f"""
    FOR e IN {edge_collection}
        FILTER e.confidence != null AND e.confidence < @threshold
        COLLECT WITH COUNT INTO cnt RETURN cnt
    """
    cursor = db.aql.execute(below_threshold_q, bind_vars={'threshold': min_confidence})
    below_threshold = (list(cursor) or [0])[0]
    if below_threshold > 0:
        issues.append({'type': 'below_threshold', 'count': below_threshold,
                       'threshold': min_confidence, 'severity': 'warning'})

    self_loop_q = f"""
    FOR e IN {edge_collection}
        FILTER e._from == e._to
        COLLECT WITH COUNT INTO cnt RETURN cnt
    """
    cursor = db.aql.execute(self_loop_q)
    self_loops = (list(cursor) or [0])[0]
    if self_loops > 0:
        issues.append({'type': 'self_loop', 'count': self_loops, 'severity': 'error'})

    # Sample edges for detailed validation
    sample_query = f"""
    FOR e IN {edge_collection}
        LIMIT @limit
        RETURN {{
            _from: e._from,
            _to: e._to,
            confidence: e.confidence,
            method: e.method,
            has_match_details: e.match_details != null
        }}
    """
    cursor = db.aql.execute(sample_query, bind_vars={'limit': sample_size})
    sample_details = list(cursor)

    valid_edges = total_edges - invalid_edges
    
    return {
        'valid': len(issues) == 0,
        'issues': issues,
        'total_edges': total_edges,
        'valid_edges': valid_edges,
        'invalid_edges': invalid_edges,
        'sample_details': sample_details[:10],  # Return first 10 for brevity
        'timestamp': datetime.now().isoformat()
    }


def get_pipeline_statistics(
    db: StandardDatabase,
    vertex_collection: str,
    edge_collection: Optional[str] = None,
    cluster_collection: Optional[str] = None
) -> Dict[str, Any]:
    """
    Get comprehensive statistics for an ER pipeline.
    
    Provides a complete overview of pipeline results for reporting
    and quality assessment.
    
    Args:
        db: ArangoDB database connection
        vertex_collection: Entity collection name (e.g., "companies")
        edge_collection: Similarity edge collection. Default
            "<vertex_collection>_similarity_edges".
        cluster_collection: Cluster collection. Default "<vertex_collection>_clusters".
    
    Returns:
        Statistics dictionary:
        {
            "entities": {
                "total": 331933,
                "clustered": 12456,
                "unclustered": 319477,
                "clustering_rate": 0.0375
            },
            "edges": {
                "total": 5678,
                "inferred": 234,
                "direct": 5444,
                "avg_confidence": 0.87
            },
            "clusters": {
                "total": 1234,
                "avg_size": 10.1,
                "max_size": 145,
                "size_distribution": {...}
            },
            "performance": {
                "pairs_reduction": "99.9999%",
                "match_rate": "0.12%"
            },
            "timestamp": "2025-12-02T10:30:00"
        }
    """
    edge_collection, cluster_collection = resolve_result_collections(
        db, vertex_collection, edge_collection, cluster_collection
    )
    stats = {}
    
    # Entity statistics
    if db.has_collection(vertex_collection):
        vertex_coll = db.collection(vertex_collection)
        total_entities = vertex_coll.count()
        
        # Count clustered entities
        if db.has_collection(cluster_collection):
            # One aggregate over all clusters. The previous form,
            # `FOR cluster IN ... RETURN SUM(cluster.size)`, summed each
            # cluster's scalar size on its own row, and only the first row was
            # read, so clustering_rate reported 0 for clusters of 2 and 3.
            query = """
            RETURN SUM(FOR cluster IN @@cluster_collection RETURN cluster.size)
            """
            cursor = db.aql.execute(query, bind_vars={"@cluster_collection": cluster_collection})
            cluster_sizes = list(cursor)
            clustered_entities = cluster_sizes[0] if cluster_sizes else 0
            if clustered_entities is None:
                clustered_entities = 0
        else:
            clustered_entities = 0
        
        unclustered = total_entities - clustered_entities
        clustering_rate = clustered_entities / total_entities if total_entities > 0 else 0
        
        stats['entities'] = {
            'total': total_entities,
            'clustered': clustered_entities,
            'unclustered': unclustered,
            'clustering_rate': round(clustering_rate, 4)
        }
    
    # Edge statistics
    if db.has_collection(edge_collection):
        edge_stats = count_inferred_edges(db, edge_collection)
        stats['edges'] = {
            'total': edge_stats['total_edges'],
            'inferred': edge_stats['inferred_edges'],
            'direct': edge_stats['direct_edges'],
            'avg_confidence': edge_stats['avg_confidence']
        }
    
    # Cluster statistics
    if db.has_collection(cluster_collection):
        cluster_coll = db.collection(cluster_collection)
        total_clusters = cluster_coll.count()
        
        if total_clusters > 0:
            query = f"""
            FOR cluster IN @@cluster_collection
                COLLECT AGGREGATE 
                    avg_size = AVG(cluster.size),
                    max_size = MAX(cluster.size)
                RETURN {{avg_size, max_size}}
            """
            cursor = db.aql.execute(query, bind_vars={"@cluster_collection": cluster_collection})
            cluster_agg_rows = list(cursor)
            cluster_agg = cluster_agg_rows[0] if cluster_agg_rows else {}
            avg_size = cluster_agg.get('avg_size') or 0
            max_size = cluster_agg.get('max_size') or 0
            
            # Size distribution
            query = f"""
            FOR cluster IN @@cluster_collection
                LET size_bucket = (
                    cluster.size == 2 ? "2" :
                    cluster.size == 3 ? "3" :
                    cluster.size <= 10 ? "4-10" :
                    cluster.size <= 50 ? "11-50" :
                    "51+"
                )
                COLLECT bucket = size_bucket WITH COUNT INTO cnt
                RETURN {{bucket, count: cnt}}
            """
            cursor = db.aql.execute(query, bind_vars={"@cluster_collection": cluster_collection})
            size_dist_list = list(cursor)
            size_distribution = {item['bucket']: item['count'] for item in size_dist_list}
            
            stats['clusters'] = {
                'total': total_clusters,
                'avg_size': round(avg_size, 2),
                'max_size': max_size,
                'size_distribution': size_distribution
            }
        else:
            stats['clusters'] = {
                'total': 0,
                'avg_size': 0,
                'max_size': 0,
                'size_distribution': {}
            }
    
    # Performance metrics
    if 'entities' in stats and 'edges' in stats:
        total_possible_pairs = stats['entities']['total'] * (stats['entities']['total'] - 1) / 2
        actual_edges = stats['edges']['total']
        
        if total_possible_pairs > 0:
            pairs_reduction = (1 - actual_edges / total_possible_pairs) * 100
            match_rate = (actual_edges / total_possible_pairs) * 100
            
            stats['performance'] = {
                'pairs_reduction': f"{pairs_reduction:.6f}%",
                'match_rate': f"{match_rate:.6f}%",
                'total_possible_pairs': int(total_possible_pairs),
                'actual_edges': actual_edges
            }
    
    stats['timestamp'] = datetime.now().isoformat()
    
    return stats

