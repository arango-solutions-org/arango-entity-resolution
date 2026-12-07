"""
Cross-collection entity matching service.

This service matches entities between two different collections using configurable
blocking strategies, similarity computation, and confidence scoring. Perfect for:
- Linking registrations to parent companies
- Matching customers across systems
- Deduplicating entities from different sources

Key features:
- Match entities between any two collections
- Configurable blocking strategies (state, city, ZIP, custom fields)
- BM25 text search on chosen fields, plus exact blocking fields
- Levenshtein scoring in AQL, or any WeightedFieldSimilarity algorithms
- The top k matches per source record, with per-field scores
- Batches by source key, so every source record is visited once
- Edges keyed by pair: a re-run updates them and keeps human verdicts
- Inferred edge tracking
"""

from typing import List, Dict, Any, Iterable, Optional, Callable, cast
from arango.database import StandardDatabase
from arango.collection import EdgeCollection
import hashlib
import time
import warnings
from datetime import datetime
import logging

from ..utils.aql_builders import build_aql_filter_conditions, declared_bind_vars, validate_field_filters
from ..utils.validation import validate_collection_name, validate_view_name, validate_field_name


class CrossCollectionMatchingService:
    """
    Match entities between two different collections.
    
    This service enables entity resolution across collection boundaries,
    such as matching registrations to companies, customers to accounts,
    or products across catalogs.
    
    Features:
    - Flexible blocking strategies (state, city, ZIP, custom AQL)
    - Hybrid scoring (BM25 for speed, Levenshtein for accuracy)
    - Configurable field weights and similarity thresholds
    - Batch processing with resume capability
    - Detailed match metadata (confidence, per-field scores)
    - Inferred edge marking for tracking provenance
    
    Example:
        ```python
        service = CrossCollectionMatchingService(
            db=db,
            source_collection="registrations",
            target_collection="companies",
            edge_collection="hasCompany",
            search_view="companies_search"
        )
        
        # Configure matching
        service.configure_matching(
            source_fields={
                "name": "company_name",
                "address": "address_line1",
                "city": "city"
            },
            target_fields={
                "name": "legal_name",
                "address": "street_address",
                "city": "location_city"
            },
            field_weights={
                "name": 0.6,
                "address": 0.3,
                "city": 0.1
            },
            blocking_fields=["state"]
        )
        
        # Run matching
        results = service.match_entities(
            threshold=0.85,
            batch_size=100,
            limit=None  # Process all
        )
        
        print(f"Created {results['edges_created']} matches")
        ```
    """
    
    def __init__(
        self,
        db: StandardDatabase,
        source_collection: str,
        target_collection: str,
        edge_collection: str,
        search_view: Optional[str] = None,
        auto_create_edge_collection: bool = True
    ):
        """
        Initialize cross-collection matching service.
        
        Args:
            db: ArangoDB database connection
            source_collection: Source collection name (e.g., "registrations")
            target_collection: Target collection name (e.g., "companies")
            edge_collection: Edge collection to store matches (e.g., "hasCompany")
            search_view: Optional ArangoSearch view for BM25 fuzzy matching.
                If None, will use only Levenshtein distance (slower but accurate).
            auto_create_edge_collection: Create edge collection if it doesn't exist.
                Default True.
        """
        self.db = db
        self.source_collection_name = validate_collection_name(source_collection)
        self.target_collection_name = validate_collection_name(target_collection)
        self.edge_collection_name = validate_collection_name(edge_collection)
        self.search_view = validate_view_name(search_view) if search_view is not None else None
        
        # Initialize logger
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
        
        # Get collections
        self.source_collection = db.collection(self.source_collection_name)
        self.target_collection = db.collection(self.target_collection_name)
        
        # Get or create edge collection
        if auto_create_edge_collection and not db.has_collection(self.edge_collection_name):
            self.edge_collection: EdgeCollection = db.create_collection(self.edge_collection_name, edge=True)
        else:
            self.edge_collection = db.collection(self.edge_collection_name)
        
        # Configuration
        self.source_fields: Dict[str, str] = {}
        self.target_fields: Dict[str, str] = {}
        self.field_weights: Dict[str, float] = {}
        self.blocking_fields: List[str] = []
        self.blocking_strategy: Optional[str] = None
        self.custom_filters: Dict[str, Any] = {}
        self.search_fields: List[str] = []
        self.search_analyzer = "text_en"
        self.field_algorithms: Optional[Dict[str, str]] = None
        self._scorer: Any = None
        
        # Statistics
        self._stats: Dict[str, Any] = {
            'edges_created': 0,
            'candidates_evaluated': 0,
            'batches_processed': 0,
            'source_records_processed': 0,
            'execution_time_seconds': 0.0,
            'timestamp': None
        }
    
    def configure_matching(
        self,
        source_fields: Dict[str, str],
        target_fields: Dict[str, str],
        field_weights: Dict[str, float],
        blocking_fields: Optional[List[str]] = None,
        blocking_strategy: Optional[str] = None,
        custom_filters: Optional[Dict[str, Any]] = None,
        *,
        search_fields: Optional[List[str]] = None,
        search_analyzer: str = "text_en",
        field_algorithms: Optional[Dict[str, str]] = None,
        field_policies: Optional[Dict[str, str]] = None,
        handle_nulls: str = "skip",
    ):
        """
        Configure field mappings and matching strategy.

        Args:
            source_fields: Mapping of logical field names to source collection fields.
                Example: {"name": "BR_Name", "address": "ADDRESS_LINE_1"}
            target_fields: Mapping of logical field names to target collection fields.
                Example: {"name": "COMPANY_NAME", "address": "ADDR_PRIMARY_STREET"}
            field_weights: Weights for each logical field in similarity computation.
                Example: {"name": 0.6, "address": 0.3, "city": 0.1}
                Weights will be normalized to sum to 1.0.
            blocking_fields: Logical fields a candidate must equal exactly.
                Example: ["state"] or ["city", "state"]
            blocking_strategy: Kept for compatibility; blocking is the exact
                equality on ``blocking_fields``.
            custom_filters: Optional custom filters for source/target records.
                Example: {
                    "source": {"state": {"not_null": True}},
                    "target": {"state": {"equals": "SD"}}
                }
            search_fields: Logical fields searched as text through the
                ``search_view`` (BM25): a target is a candidate when it shares
                a token of any of them with the source. The view must index
                the target fields with ``search_analyzer``.
            search_analyzer: Analyzer for ``search_fields``. Default "text_en".
            field_algorithms: Per logical field, a ``WeightedFieldSimilarity``
                algorithm ("jaro_winkler", "levenshtein", "jaccard", "exact",
                ...). When given, candidates are scored in Python with
                ``WeightedFieldSimilarity`` (the same scorer
                ``ConfigurableERPipeline`` uses) instead of the AQL Levenshtein
                score, and fields missing from ``field_algorithms`` use Jaro-Winkler.
            field_policies: ``WeightedFieldSimilarity`` field policies, e.g.
                ``{"uri": "match_only"}``. Needs ``field_algorithms``.
            handle_nulls: ``WeightedFieldSimilarity`` null handling ("skip",
                "zero"). Needs ``field_algorithms``.
        """
        self.source_fields = source_fields
        self.target_fields = target_fields
        self.field_weights = self._normalize_weights(field_weights)
        self.blocking_fields = blocking_fields or []
        self.blocking_strategy = blocking_strategy or "exact"
        self.custom_filters = custom_filters or {}
        self.search_fields = list(search_fields or [])
        self.search_analyzer = validate_field_name(search_analyzer, allow_nested=False)
        self.field_algorithms = dict(field_algorithms) if field_algorithms is not None else None

        # Validate any identifiers that will be interpolated into AQL.
        for logical_field, source_field in self.source_fields.items():
            validate_field_name(logical_field, allow_nested=False)
            validate_field_name(source_field, allow_nested=True)
        for logical_field, target_field in self.target_fields.items():
            validate_field_name(logical_field, allow_nested=False)
            validate_field_name(target_field, allow_nested=True)
        for logical_field in self.field_weights.keys():
            validate_field_name(logical_field, allow_nested=False)
        for logical_field in self.blocking_fields:
            validate_field_name(logical_field, allow_nested=False)
        for scope_filters in self.custom_filters.values():
            validate_field_filters(scope_filters)

        # Validate configuration
        if set(source_fields.keys()) != set(target_fields.keys()):
            raise ValueError("source_fields and target_fields must have same logical field names")

        if set(field_weights.keys()) != set(source_fields.keys()):
            raise ValueError("field_weights must cover all fields in source_fields")

        for logical_field in self.search_fields:
            if logical_field not in self.source_fields:
                raise ValueError(f"search_fields: {logical_field!r} is not a mapped logical field")

        if self.field_algorithms is not None:
            unknown = set(self.field_algorithms) - set(self.source_fields)
            if unknown:
                raise ValueError(f"field_algorithms: unmapped logical fields {sorted(unknown)}")
            from ..similarity.weighted_field_similarity import WeightedFieldSimilarity

            self._scorer = WeightedFieldSimilarity(
                field_weights=dict(self.field_weights),
                algorithm="jaro_winkler",
                handle_nulls=handle_nulls,
                field_algorithms=cast(Dict[str, Any], self.field_algorithms),
                field_policies=field_policies,
            )
        elif field_policies:
            raise ValueError("field_policies needs field_algorithms")
        else:
            self._scorer = None

        if self.source_collection_name == self.target_collection_name and not self._filters_disjoint():
            # Asked by arango-ontoextract (issue #7). Within one collection,
            # source and target filters that cannot both hold (an `equals` on
            # one field with different values: two ontologies, two tenants)
            # keep a record from being matched to itself. Without them it is.
            warnings.warn(
                f"CrossCollectionMatchingService with {self.source_collection_name!r} as both "
                "source and target matches records against themselves unless the source and "
                "target filters set the same field `equals` to different values. To "
                "deduplicate one collection, run ConfigurableERPipeline, with `scope` to "
                "resolve one slice of it.",
                UserWarning,
                stacklevel=2,
            )

    def _filters_disjoint(self) -> bool:
        """True when no record can pass both the source and the target filter."""
        source = self.custom_filters.get("source") or {}
        target = self.custom_filters.get("target") or {}
        for field_name, ops in source.items():
            other = target.get(field_name)
            if isinstance(ops, dict) and isinstance(other, dict):
                if "equals" in ops and "equals" in other and ops["equals"] != other["equals"]:
                    return True
        return False

    def match_entities(
        self,
        threshold: float = 0.85,
        batch_size: int = 100,
        limit: Optional[int] = None,
        offset: int = 0,
        use_bm25: bool = True,
        bm25_weight: float = 0.2,
        mark_as_inferred: bool = True,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        max_runtime_seconds: float = 300.0,
        deterministic_tiebreak: bool = True,
        *,
        top_k: int = 1,
        skip_matched: bool = True,
        candidate_limit: int = 100,
    ) -> Dict[str, Any]:
        """
        Match entities between source and target collections.

        Source records are taken in ``_key`` order, ``batch_size`` at a time,
        each batch starting after the last key of the one before, so every
        source record is visited exactly once (a batch with no match no longer
        ends the run, and matches written by one batch no longer shift the
        next). Each edge is keyed by its pair, so a re-run refreshes the score
        and keeps any verdict on it; a pair marked ``suppressed`` (a human "not
        a match") is never proposed again.

        Args:
            threshold: Minimum similarity score to create edge (0.0-1.0). Default 0.85.
            batch_size: Source records to process per batch. Default 100.
            limit: Maximum source records to process (for testing). None = all.
            offset: Number of source records (in ``_key`` order) to skip first.
            use_bm25: Use the search view when ``search_fields`` or
                ``blocking_fields`` give it something to search. Default True.
            bm25_weight: Reserved: the score is the field similarity alone.
            mark_as_inferred: Mark edges with "inferred: true" to distinguish from
                direct/explicit edges. Default True.
            progress_callback: Optional callback(current, total) for progress updates.
            max_runtime_seconds: Max runtime allowed per batch AQL query.
            deterministic_tiebreak: Break score ties by target ``_key``.
            top_k: Matches kept per source record (best first). Default 1.
            skip_matched: Skip source records this service already linked (an
                edge in ``edge_collection`` whose ``match_details.method`` is
                "cross_collection_matching"). Edges other code wrote to the same
                collection do not count. Default True.
            candidate_limit: With ``field_algorithms`` (Python scoring), the
                most candidates per source record fetched for scoring (best
                BM25 first when searching). Default 100.

        Returns:
            Results dictionary:
            {
                "edges_created": 1234,            # edges written (new or refreshed)
                "candidates_evaluated": 5678,     # matches at or above threshold
                "batches_processed": 57,
                "source_records_processed": 5700,
                "execution_time_seconds": 123.45,
                "timestamp": "2025-12-02T10:30:00",
                "scoring": "aql_levenshtein" | "weighted_field_similarity",
                "search": "bm25" | "none",
                "failed_batches": 0,
                "errors": []                      # one message per failed batch
            }
        """
        if not self.source_fields or not self.target_fields:
            raise ValueError("Must call configure_matching() before match_entities()")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        start_time = time.time()
        edges_created = 0
        candidates_evaluated = 0
        batches_processed = 0
        source_records_processed = 0
        errors: List[str] = []

        search = bool(use_bm25 and self.search_view and (self.search_fields or self.blocking_fields))

        total_query = self._build_count_query(skip_matched=skip_matched)
        cursor = self.db.aql.execute(
            total_query, bind_vars=declared_bind_vars(total_query, self._collection_bind_vars())
        )
        result = list(cursor)
        total_records = max(0, (result[0] if result else 0) - max(0, offset))

        self.logger.info(f"Starting cross-collection matching: {total_records:,} source records to process")

        after_key: Optional[str] = None
        skip = max(0, int(offset))

        while True:
            if limit and source_records_processed >= limit:
                self.logger.info(f"Reached limit of {limit} records")
                break
            size = batch_size if not limit else min(batch_size, limit - source_records_processed)

            keys_query = self._build_source_keys_query(after_key, skip_matched=skip_matched)
            keys_binds = self._collection_bind_vars()
            keys_binds.update({"after_key": after_key, "skip": skip, "batch_size": size})
            source_keys = [str(k) for k in self._rows(keys_query, keys_binds)]
            skip = 0
            if not source_keys:
                break
            after_key = source_keys[-1]
            source_records_processed += len(source_keys)
            batches_processed += 1

            try:
                matches = self._match_batch(
                    source_keys,
                    threshold=threshold,
                    top_k=top_k,
                    search=search,
                    candidate_limit=candidate_limit,
                    max_runtime_seconds=max_runtime_seconds,
                    deterministic_tiebreak=deterministic_tiebreak,
                )
                candidates_evaluated += len(matches)
                edges_created += self._create_edges_from_matches(
                    matches, mark_as_inferred=mark_as_inferred
                )
            except Exception as e:  # one failed batch must not end the run unseen
                message = f"batch after {source_keys[0]!r}..{source_keys[-1]!r}: {e}"
                errors.append(message)
                self.logger.error(f"Error processing {message}", exc_info=True)

            if progress_callback:
                progress_callback(source_records_processed, total_records)

            if batches_processed % 10 == 0:
                self.logger.info(
                    f"Batch {batches_processed}: processed {source_records_processed:,}/{total_records:,} "
                    f"records, created {edges_created:,} edges"
                )

        if progress_callback:
            progress_callback(source_records_processed, total_records)

        execution_time = time.time() - start_time
        self._stats.update({
            'edges_created': edges_created,
            'candidates_evaluated': candidates_evaluated,
            'batches_processed': batches_processed,
            'source_records_processed': source_records_processed,
            'execution_time_seconds': round(execution_time, 2),
            'timestamp': datetime.now().isoformat(),
            'scoring': 'weighted_field_similarity' if self._scorer is not None else 'aql_levenshtein',
            'search': 'bm25' if search else 'none',
            'failed_batches': len(errors),
            'errors': errors,
        })

        self.logger.info(
            f"Matching complete: {edges_created:,} edges written from {source_records_processed:,} "
            f"source records in {execution_time:.2f}s"
            + (f"; {len(errors)} batch(es) failed" if errors else "")
        )

        return self._stats.copy()

    def get_statistics(self) -> Dict[str, Any]:
        """
        Get matching statistics.

        Returns:
            Statistics dictionary with counts and timing
        """
        return self._stats.copy()

    def clear_inferred_edges(self, older_than: Optional[str] = None) -> int:
        """
        Clear inferred edges created by this service.

        Useful for re-running matching with different parameters.

        Args:
            older_than: Only clear edges written before this ISO timestamp
                (``created_at`` is refreshed each time a run writes the edge,
                so this removes pairs later runs no longer found).
                If None, clears all inferred edges.

        Returns:
            Number of edges removed
        """
        query_parts = ["FOR e IN @@edge_collection"]
        query_parts.append("    FILTER e.inferred == true")
        bind_vars: Dict[str, Any] = {"@edge_collection": self.edge_collection_name}

        if older_than:
            query_parts.append("    FILTER e.created_at < @older_than")
            bind_vars["older_than"] = older_than

        query_parts.append("    REMOVE e IN @@edge_collection")
        query_parts.append("    RETURN OLD")

        query = "\n".join(query_parts)

        cursor = self.db.aql.execute(
            query,
            bind_vars=declared_bind_vars(query, bind_vars),
        )
        removed = list(cursor)

        self.logger.info(f"Removed {len(removed)} inferred edges")

        return len(removed)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def _source_filter_lines(self) -> List[str]:
        lines: List[str] = []
        if 'source' in self.custom_filters:
            conditions, _ = self._build_filter_conditions('s', self.custom_filters['source'])
            lines.extend(f"    FILTER {c}" for c in conditions)
        return lines

    @staticmethod
    def _matched_by_this_service() -> str:
        """Edges this service wrote (others in the same collection do not count)."""
        return """    FILTER LENGTH(
        FOR e IN @@edge_collection
            FILTER e._to == s._id
            FILTER e.match_details.method == "cross_collection_matching"
            LIMIT 1
            RETURN 1
    ) == 0"""

    def _build_count_query(self, skip_matched: bool = True) -> str:
        """Build query to count source records to process."""
        query_parts = ["FOR s IN @@source_collection"]
        query_parts.extend(self._source_filter_lines())
        if skip_matched:
            query_parts.append(self._matched_by_this_service())
        query_parts.append("    COLLECT WITH COUNT INTO cnt")
        query_parts.append("    RETURN cnt")
        return "\n".join(query_parts)

    def _build_source_keys_query(self, after_key: Optional[str], skip_matched: bool = True) -> str:
        """The next batch of source keys, in ``_key`` order after ``after_key``."""
        query_parts = ["FOR s IN @@source_collection"]
        if after_key is not None:
            query_parts.append("    FILTER s._key > @after_key")
        query_parts.extend(self._source_filter_lines())
        if skip_matched:
            query_parts.append(self._matched_by_this_service())
        query_parts.append("    SORT s._key")
        query_parts.append("    LIMIT @skip, @batch_size")
        query_parts.append("    RETURN s._key")
        return "\n".join(query_parts)

    def _blocking_pairs(self) -> List[tuple]:
        return [
            (self.source_fields[f], self.target_fields[f])
            for f in self.blocking_fields
            if f in self.source_fields
        ]

    def _prefetch_targets(self, search: bool) -> bool:
        """Read the targets once, before the source loop, when nothing ties them to a source.

        With no search and no blocking field every source is compared with
        every target, so one read serves them all. It also keeps the target
        scan out of the per-source subquery: on ArangoDB 3.12.12 a correlated
        subquery that reads through an ``mdi-prefixed`` index returns rows
        only on its first iteration, so every source after the first silently
        got no candidates.
        """
        return not search and not self._blocking_pairs()

    def _prefetch_lines(self, search: bool) -> List[str]:
        if not self._prefetch_targets(search):
            return []
        lines = ["LET prefetched_targets = (", "    FOR t IN @@target_collection"]
        if 'target' in self.custom_filters:
            conditions_t, _ = self._build_filter_conditions('t', self.custom_filters['target'])
            lines.extend(f"        FILTER {c}" for c in conditions_t)
        lines.extend(["    RETURN t", ")"])
        return lines

    def _target_lines(self, search: bool) -> List[str]:
        """``FOR t ...`` with search, blocking and target filters, for one source ``s``."""
        lines: List[str] = []
        blocking = self._blocking_pairs()
        if self._prefetch_targets(search):
            # Target filters were applied when the targets were read.
            lines.append("        FOR t IN prefetched_targets")
        elif search:
            lines.append("        FOR t IN @@search_view")
            conditions: List[str] = []
            text = [
                f"ANALYZER(t.{self.target_fields[f]} IN TOKENS(s.{self.source_fields[f]} || \"\", "
                f"@search_analyzer), @search_analyzer)"
                for f in self.search_fields
            ]
            if text:
                conditions.append("(" + " OR ".join(text) + ")")
            conditions.extend(
                f'ANALYZER(t.{tf} == s.{sf}, "identity")' for sf, tf in blocking
            )
            lines.append("            SEARCH " + "\n                AND ".join(conditions))
        else:
            lines.append("        FOR t IN @@target_collection")
            lines.extend(f"            FILTER t.{tf} == s.{sf}" for sf, tf in blocking)
        if 'target' in self.custom_filters and not self._prefetch_targets(search):
            conditions_t, _ = self._build_filter_conditions('t', self.custom_filters['target'])
            lines.extend(f"            FILTER {c}" for c in conditions_t)
        if self.source_collection_name == self.target_collection_name:
            lines.append("            FILTER t._id != s._id")
        # A pair a human marked "not a match" is never proposed again.
        lines.append(
            "            LET pair_key = MD5(s._id < t._id ? CONCAT(s._id, \"->\", t._id)"
            " : CONCAT(t._id, \"->\", s._id))"
        )
        lines.append("            FILTER DOCUMENT(@@edge_collection, pair_key).suppressed != true")
        return lines

    def _build_matching_query(
        self,
        top_k: int,
        search: bool,
        deterministic_tiebreak: bool = True,
    ) -> str:
        """AQL scoring: the top ``top_k`` targets per source by Levenshtein score."""
        lines = self._prefetch_lines(search)
        lines += ["FOR s IN @@source_collection", "    FILTER s._key IN @source_keys"]
        lines.append("    LET candidates = (")
        lines.extend(self._target_lines(search))
        lines.append("            LET bm25_score = " + ("BM25(t)" if search else "null"))
        lines.extend(self._build_similarity_computation('s', 't', indent=12))
        lines.append("            FILTER lev_score >= @threshold")
        lines.append(
            "            SORT lev_score DESC" + (", t._key ASC" if deterministic_tiebreak else "")
        )
        lines.append("            LIMIT @top_k")
        lines.append("            RETURN {")
        lines.append("                target_key: t._key,")
        lines.append("                score: lev_score,")
        lines.append("                bm25_score: bm25_score,")
        lines.append("                field_scores: field_scores")
        lines.append("            }")
        lines.append("    )")
        lines.append("    FOR c IN candidates")
        lines.append("    RETURN {")
        lines.append("        source_key: s._key,")
        lines.append("        target_key: c.target_key,")
        lines.append("        confidence: c.score,")
        lines.append("        bm25_score: c.bm25_score,")
        lines.append("        field_scores: c.field_scores")
        lines.append("    }")
        return "\n".join(lines)

    def _build_candidates_query(self, search: bool, deterministic_tiebreak: bool = True) -> str:
        """Candidates with their field values, for scoring in Python."""
        source_values = ", ".join(
            f'"{f}": s.{self.source_fields[f]}' for f in self.field_weights
        )
        target_values = ", ".join(
            f'"{f}": t.{self.target_fields[f]}' for f in self.field_weights
        )
        lines = self._prefetch_lines(search)
        lines += ["FOR s IN @@source_collection", "    FILTER s._key IN @source_keys"]
        lines.append("    LET candidates = (")
        lines.extend(self._target_lines(search))
        if search:
            lines.append("            LET bm25_score = BM25(t)")
            lines.append(
                "            SORT bm25_score DESC" + (", t._key ASC" if deterministic_tiebreak else "")
            )
        else:
            lines.append("            LET bm25_score = null")
            if deterministic_tiebreak:
                lines.append("            SORT t._key ASC")
        lines.append("            LIMIT @candidate_limit")
        lines.append(f"            RETURN {{target_key: t._key, bm25_score: bm25_score, values: {{{target_values}}}}}")
        lines.append("    )")
        lines.append(f"    RETURN {{source_key: s._key, values: {{{source_values}}}, candidates: candidates}}")
        return "\n".join(lines)

    def _match_batch(
        self,
        source_keys: List[str],
        *,
        threshold: float,
        top_k: int,
        search: bool,
        candidate_limit: int,
        max_runtime_seconds: float,
        deterministic_tiebreak: bool,
    ) -> List[Dict[str, Any]]:
        """Matches at or above ``threshold`` for one batch of source records."""
        bind_vars = self._collection_bind_vars()
        bind_vars.update({
            "source_keys": source_keys,
            "threshold": threshold,
            "top_k": top_k,
            "candidate_limit": max(1, int(candidate_limit)),
            "search_analyzer": self.search_analyzer,
        })
        runtime = max(1.0, float(max_runtime_seconds))
        if self._scorer is None:
            query = self._build_matching_query(top_k, search, deterministic_tiebreak)
            return self._rows(query, bind_vars, max_runtime=runtime)

        query = self._build_candidates_query(search, deterministic_tiebreak)
        matches: List[Dict[str, Any]] = []
        for row in self._rows(query, bind_vars, max_runtime=runtime):
            scored = []
            for candidate in row["candidates"]:
                detail = self._scorer.compute_detailed(row["values"], candidate["values"])
                score = float(detail["overall_score"])
                if score >= threshold:
                    scored.append((score, candidate, detail["field_scores"]))
            scored.sort(key=lambda item: (-item[0], item[1]["target_key"]) if deterministic_tiebreak else -item[0])
            for score, candidate, field_scores in scored[:top_k]:
                matches.append({
                    "source_key": row["source_key"],
                    "target_key": candidate["target_key"],
                    "confidence": score,
                    "bm25_score": candidate.get("bm25_score"),
                    "field_scores": field_scores,
                })
        return matches

    def _build_similarity_computation(
        self,
        source_var: str,
        target_var: str,
        indent: int = 12
    ) -> List[str]:
        """Build AQL code for computing field-level similarities."""
        lines = []
        indent_str = " " * indent

        # Compute similarity for each field
        field_scores = []
        weighted_sum_parts = []

        for logical_field, weight in self.field_weights.items():
            source_field = self.source_fields[logical_field]
            target_field = self.target_fields[logical_field]

            field_var = f"{logical_field}_score"
            field_scores.append(field_var)

            lines.append(f"{indent_str}LET val_{logical_field}_s = UPPER(TRIM({source_var}.{source_field} || \"\"))")
            lines.append(f"{indent_str}LET val_{logical_field}_t = UPPER(TRIM({target_var}.{target_field} || \"\"))")
            lines.append(
                f"{indent_str}LET {logical_field}_lev = "
                f"LEVENSHTEIN_DISTANCE(val_{logical_field}_s, val_{logical_field}_t)"
            )
            lines.append(
                f"{indent_str}LET {logical_field}_max_len = "
                f"MAX([LENGTH(val_{logical_field}_s), LENGTH(val_{logical_field}_t)])"
            )
            lines.append(
                f"{indent_str}LET {field_var} = "
                f"{logical_field}_max_len > 0 ? (1.0 - {logical_field}_lev / {logical_field}_max_len) : 0"
            )

            weighted_sum_parts.append(f"({field_var} * {weight})")

        # Compute weighted average
        lines.append(f"{indent_str}LET lev_score = {' + '.join(weighted_sum_parts)}")

        # Build field_scores object
        field_scores_obj = ", ".join([f'"{f}": {f}_score' for f in self.field_weights.keys()])
        lines.append(f"{indent_str}LET field_scores = {{{field_scores_obj}}}")

        return lines

    def _build_filter_conditions(
        self, var_name: str, filters: Dict[str, Any]
    ) -> tuple[List[str], Dict[str, Any]]:
        """Build safe AQL filter conditions and their value bind variables."""
        return build_aql_filter_conditions(
            filters, var_name=var_name, bind_var_prefix=f"_filter_{var_name}")

    def _collection_bind_vars(self) -> Dict[str, Any]:
        """Build collection bind variables shared across queries."""
        bv: Dict[str, Any] = {
            "@source_collection": self.source_collection_name,
            "@edge_collection": self.edge_collection_name,
        }
        if self.target_collection_name:
            bv["@target_collection"] = self.target_collection_name
        if self.search_view:
            bv["@search_view"] = self.search_view
        for var_name, scope in (("s", "source"), ("t", "target")):
            filters = self.custom_filters.get(scope)
            if filters:
                _, filter_binds = self._build_filter_conditions(var_name, filters)
                bv.update(filter_binds)
        return bv

    def _rows(self, query: str, bind_vars: Dict[str, Any], max_runtime: Optional[float] = None) -> List[Any]:
        """Run ``query`` with only the bind variables it declares; return its rows."""
        kwargs: Dict[str, Any] = {}
        if max_runtime is not None:
            kwargs["max_runtime"] = max_runtime
        cursor = self.db.aql.execute(query, bind_vars=declared_bind_vars(query, bind_vars), **kwargs)
        return list(cast(Iterable[Any], cursor))

    @staticmethod
    def pair_key(id_a: str, id_b: str) -> str:
        """The edge key for a pair: ``md5("<smaller id>-><larger id>")``.

        The same order-independent key ``SimilarityEdgeService`` and
        ``FeedbackApplicationService`` use, so verdicts written by either
        land on the same edge.
        """
        a, b = (id_a, id_b) if id_a < id_b else (id_b, id_a)
        return hashlib.md5(f"{a}->{b}".encode("utf-8")).hexdigest()

    def _create_edges_from_matches(
        self,
        matches: List[Dict[str, Any]],
        mark_as_inferred: bool
    ) -> int:
        """Write one edge per match, keyed by pair; raise if the write fails.

        An existing edge for the pair is updated (score, details, time), so
        verdict fields on it (``confirmed``, ``suppressed``) are kept.
        """
        if not matches:
            return 0

        now = datetime.now().isoformat()
        edges = []
        for match in matches:
            from_id = f"{self.target_collection_name}/{match['target_key']}"
            to_id = f"{self.source_collection_name}/{match['source_key']}"
            confidence = round(float(match['confidence']), 4)
            edge = {
                '_key': self.pair_key(from_id, to_id),
                '_from': from_id,
                '_to': to_id,
                'confidence': confidence,
                'similarity': confidence,
                'match_details': {
                    'field_scores': match.get('field_scores', {}),
                    'method': 'cross_collection_matching',
                    'bm25_score': match.get('bm25_score')
                },
                'created_at': now,
            }
            if mark_as_inferred:
                edge['inferred'] = True
            edges.append(edge)

        results = self.edge_collection.insert_many(edges, overwrite_mode="update")
        # python-arango returns a failed document's error in the result list
        # instead of raising, so a failed write has to be looked for.
        failures = [r for r in cast(List[Any], results or []) if isinstance(r, Exception)]
        if failures:
            raise RuntimeError(
                f"{len(failures)} of {len(edges)} edge(s) not written: {failures[0]}"
            )
        return len(edges)

    def _normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        """Normalize weights to sum to 1.0."""
        total = sum(weights.values())
        if total == 0:
            raise ValueError("Field weights cannot all be zero")
        
        return {field: weight / total for field, weight in weights.items()}
    
    def __repr__(self) -> str:
        """String representation."""
        return (
            f"CrossCollectionMatchingService("
            f"source='{self.source_collection_name}', "
            f"target='{self.target_collection_name}', "
            f"edges='{self.edge_collection_name}')"
        )

