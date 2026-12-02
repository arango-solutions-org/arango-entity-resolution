"""Build one blocking strategy from a ``BlockingConfig``.

The pipeline and ``MultiStrategyOrchestrator.from_config`` both construct
strategies from configuration. They used to do it separately, and the
orchestrator could build only two of the five strategies the pipeline runs.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, Optional

from .bm25_blocking import BM25BlockingStrategy
from .collect_blocking import CollectBlockingStrategy
from .graph_embedding_blocking import GraphEmbeddingBlockingStrategy
from .lsh_blocking import LSHBlockingStrategy
from .vector_blocking import VectorBlockingStrategy

if TYPE_CHECKING:
    from ..config.er_config import BlockingConfig

logger = logging.getLogger(__name__)

#: ``strategy`` names this module builds; ``arangosearch`` is the deprecated
#: alias of ``bm25``.
BUILDABLE_STRATEGIES = ("exact", "bm25", "arangosearch", "vector", "lsh", "graph_embedding")


def bm25_fields(blocking: "BlockingConfig") -> tuple:
    """The field BM25 searches and the field it matches on, from config.

    ``blocking.fields`` means "block on these together" under ``exact``. BM25
    searches ONE field and may match on one more, so the list does not map onto
    it, and the mapping used to be silent and wrong
    (arango-solutions-org/arango-entity-resolution#3): ``fields[1]`` became an
    equality pre-filter, and a computed field's expression was discarded. The
    second field is now taken only from an explicit ``blocking_field``, and a
    computed field is an error, since the view indexes stored attributes.
    """
    generic_fields, computed_fields = blocking.parse_fields()
    search_field = blocking.search_field or (generic_fields[0] if generic_fields else None)
    if not search_field:
        raise ValueError(
            "BM25 blocking strategy requires a search_field. "
            "Set blocking.search_field in your config, or provide at least "
            "one entry in blocking.fields."
        )
    blocking_field = blocking.blocking_field
    for role, name in (("search_field", search_field), ("blocking_field", blocking_field)):
        if name and name in computed_fields:
            raise ValueError(
                f"BM25 blocking cannot use computed field {name!r} as its {role}: "
                "the ArangoSearch view indexes stored document attributes, and the "
                f"expression {computed_fields[name]!r} exists only in generated "
                "blocking queries. Store the value as an attribute, or name a "
                f"stored attribute in blocking.{role}."
            )
    if not blocking.search_field:
        logger.warning(
            "BM25 blocking: blocking.search_field is not set; searching %r, "
            "the first entry of blocking.fields.", search_field,
        )
    ignored = [f for f in generic_fields if f not in (search_field, blocking_field)]
    if ignored:
        logger.warning(
            "BM25 blocking ignores blocking.fields entries %s: it searches one "
            "field and matches on at most one. Set blocking.blocking_field to "
            "restrict candidates to records with an equal value in a field.",
            ignored,
        )
    return search_field, blocking_field


def build_blocking_strategy(
    db: Any,
    collection: str,
    blocking: "BlockingConfig",
    *,
    filters: Optional[Dict[str, Any]] = None,
    default_embedding_field: Optional[str] = None,
    search_view: Optional[str] = None,
):
    """Construct the strategy ``blocking.strategy`` names.

    ``filters`` are passed as given, so the caller decides what they are (the
    pipeline adds its scope). ``default_embedding_field`` is used by vector and
    LSH when ``blocking.embedding_field`` is unset. ``search_view`` defaults to
    ``<collection>_search`` for BM25.
    """
    strategy = blocking.strategy
    if strategy == "exact":
        fields, computed = blocking.parse_fields()
        return CollectBlockingStrategy(
            db=db,
            collection=collection,
            filters=filters,
            blocking_fields=fields,
            max_block_size=blocking.max_block_size,
            min_block_size=blocking.min_block_size,
            computed_fields=computed or None,
            allow_unsafe_expressions=blocking.allow_unsafe_expressions,
        )
    if strategy in ("bm25", "arangosearch"):
        search_field, blocking_field = bm25_fields(blocking)
        return BM25BlockingStrategy(
            db=db,
            collection=collection,
            filters=filters,
            search_view=search_view or f"{collection}_search",
            search_field=search_field,
            blocking_field=blocking_field,
        )
    embedding_field = blocking.embedding_field or default_embedding_field
    if strategy == "vector":
        return VectorBlockingStrategy(
            db=db,
            collection=collection,
            filters=filters,
            embedding_field=embedding_field or "embedding_vector",
            similarity_threshold=blocking.similarity_threshold,
            limit_per_entity=blocking.limit_per_entity,
            blocking_field=blocking.blocking_field,
        )
    if strategy == "lsh":
        return LSHBlockingStrategy(
            db=db,
            collection=collection,
            filters=filters,
            embedding_field=embedding_field or "embedding_vector",
            num_hash_tables=blocking.num_hash_tables,
            num_hyperplanes=blocking.num_hyperplanes,
            random_seed=blocking.random_seed,
            blocking_field=blocking.blocking_field,
        )
    if strategy == "graph_embedding":
        return GraphEmbeddingBlockingStrategy(
            db=db,
            collection=collection,
            filters=filters,
            edge_collection=blocking.edge_collection,
            embedding_field=blocking.embedding_field or "node_embedding",
            similarity_threshold=blocking.similarity_threshold,
            limit_per_entity=blocking.limit_per_entity,
            blocking_field=blocking.blocking_field,
            node2vec_params=blocking.node2vec_params,
            create_vector_index=blocking.create_vector_index,
        )
    raise ValueError(
        f"Unknown blocking strategy {strategy!r}; valid: {', '.join(BUILDABLE_STRATEGIES)}"
    )
