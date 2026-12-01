"""Estimate and persist EM model parameters from real candidate pairs (plan 1.1).

Ties the pure EM core (:mod:`entity_resolution.learning.em_estimator`) to a live
database: samples candidate pairs from the similarity-edge collection, recomputes
per-field agreement with the configured comparators, runs Fellegi-Sunter EM,
computes per-field term-frequency tables, and persists the learned parameters to
``er_model_params`` (versioned + config-hashed for reproducibility) and the TF
tables to ``er_term_frequencies``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .em_estimator import EMEstimator, EMResult, assign_level
from ..utils.graph_utils import extract_key_from_vertex_id

logger = logging.getLogger(__name__)

_MODEL_COLLECTION = "er_model_params"
_TF_COLLECTION = "er_term_frequencies"
# Enough keys to represent a value distribution. Pairs are formed by re-pairing
# these, so a larger pair sample costs no extra key fetch.
_MAX_RANDOM_KEY_DRAW = 50_000


def categorical_u_from_comparisons(
    comparisons: Sequence[Dict[str, float]],
    comparison_levels: Dict[str, Any],
    field_names: Sequence[str],
) -> Dict[str, List[float]]:
    """Count a per-level ``u`` distribution from non-match comparisons.

    ``comparisons`` must come from pairs that are non-matches by construction —
    random record pairs. The counting itself is the whole method: ``u_f,l =
    P(field f falls in level l | non-match)`` is an observable frequency once the
    sample is right, so it needs no EM.

    Binning goes through :func:`~entity_resolution.learning.em_estimator.assign_level`,
    the same function training and scoring use, so these counts cannot land in
    different bins from the ones the model is trained against.

    Levels are counted only over pairs where the field was OBSERVED, matching the
    null-level convention: an absent field says nothing about chance agreement,
    and folding it in would inflate the fallback level. A field observed on no
    pair is omitted from the result rather than defaulted, so the estimator leaves
    it to joint EM instead of receiving an invented distribution.
    """
    fields = [f for f in field_names if f in comparison_levels]
    thresholds = {
        f: [lvl.get("min_similarity") for lvl in comparison_levels[f]] for f in fields
    }
    counts: Dict[str, List[int]] = {f: [0] * len(thresholds[f]) for f in fields}
    observed: Dict[str, int] = {f: 0 for f in fields}

    for comp in comparisons:
        for field in fields:
            index = assign_level(comp.get(field), thresholds[field])
            if index is None:
                continue  # unobserved: carries no information about u
            counts[field][index] += 1
            observed[field] += 1

    u_levels: Dict[str, List[float]] = {}
    for field in fields:
        n = observed[field]
        if n == 0:
            continue  # never observed — leave this field to joint EM
        n_levels = len(counts[field])
        # Laplace (Dirichlet(1) posterior mean) smoothing. A level the random
        # sample never produced would otherwise take probability 0 and make
        # log(m/u) infinite for any pair landing there; add-one keeps every level
        # positive and sums to exactly 1 without a second pass.
        u_levels[field] = [(c + 1.0) / (n + n_levels) for c in counts[field]]
    return u_levels


def binary_u_from_comparisons(
    comparisons: Sequence[Dict[str, float]],
    field_names: Sequence[str],
    agreement_thresholds: Dict[str, float],
    default_threshold: float,
) -> Dict[str, float]:
    """Count a per-field agreement rate ``u`` from non-match comparisons.

    The binary counterpart of :func:`categorical_u_from_comparisons`, with the
    same conventions: counted only where the field was observed, and a field
    observed on no pair is omitted so EM keeps its default.

    The rate is clamped to ``[1/(n+1), n/(n+1)]`` — the resolution of an
    ``n``-pair sample — on BOTH sides. Clamping only the lower side let a
    near-constant field (every record ``country="US"``) reach ``u = 1.0``. The
    scorer then clipped that to ``1 - 1e-6``, so a single disagreement on the
    field scored ``log((1-m)/1e-6)``: about +9 nats of *match* evidence at
    ``m = 0.99``, a magnitude set by an arbitrary epsilon rather than the data.
    """
    agree_counts: Dict[str, int] = {f: 0 for f in field_names}
    observed_counts: Dict[str, int] = {f: 0 for f in field_names}
    for comp in comparisons:
        for field in field_names:
            value = comp.get(field)
            if value is None:
                continue  # unobserved: carries no information about u
            observed_counts[field] += 1
            if value >= agreement_thresholds.get(field, default_threshold):
                agree_counts[field] += 1

    u_values: Dict[str, float] = {}
    for field in field_names:
        n = observed_counts[field]
        if n == 0:
            continue  # never observed — leave it to the EM default
        floor, ceiling = 1.0 / (n + 1), n / (n + 1)
        u_values[field] = min(max(agree_counts[field] / n, floor), ceiling)
    return u_values


def config_hash(
    field_names: Sequence[str],
    agreement_thresholds: Dict[str, float],
    algorithm: str,
    comparison_levels: Optional[Dict[str, Any]] = None,
) -> str:
    """Stable hash identifying an estimation configuration.

    Comparison levels are part of the identity, not decoration: per-level m/u are
    estimated against a specific set of bands, so a model trained with
    ``[0.95, 0.7]`` means something different from one trained with
    ``[0.9, 0.5]``. Omitting levels from the hash would let the loader hand back
    parameters learned under different bins — the same silent-mismatch class of
    bug as reusing a model trained at another agreement threshold.

    Only the structure is hashed (names and thresholds, in order); the learned
    probabilities are the output, not the identity.
    """
    payload: Dict[str, Any] = {
        "fields": sorted(field_names),
        "thresholds": {k: agreement_thresholds[k] for k in sorted(agreement_thresholds)},
        "algorithm": algorithm,
    }
    if comparison_levels:
        payload["comparison_levels"] = {
            field: [
                [str(level.get("name")), level.get("min_similarity")]
                for level in comparison_levels[field]
            ]
            for field in sorted(comparison_levels)
        }
    return hashlib.md5(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def _collapse_to_binary(level_probs: Sequence[float]) -> float:
    """Binary-equivalent probability from a per-level vector.

    "Agrees" in binary terms means the comparison reached any level above the
    fallback, so the equivalent scalar is the total probability mass outside the
    final level. Clamped away from 0 and 1 because the scorer takes
    ``log(m/u)`` and ``log((1-m)/(1-u))``.
    """
    if not level_probs:
        return 0.5
    agree_mass = float(sum(level_probs[:-1]))
    return min(max(agree_mass, 1e-6), 1 - 1e-6)


class ModelParameterEstimator:
    """Sample → compare → EM → persist, against a live ArangoDB."""

    def __init__(
        self,
        db: Any,
        similarity_service: Any,
        edge_collection: str,
        field_names: Sequence[str],
        *,
        agreement_thresholds: Optional[Dict[str, float]] = None,
        default_threshold: float = 0.85,
        algorithm: Optional[str] = None,
        model_collection: str = _MODEL_COLLECTION,
        tf_collection: str = _TF_COLLECTION,
        comparison_levels: Optional[Dict[str, Any]] = None,
        random_pair_seed: Optional[int] = None,
    ) -> None:
        self.db = db
        #: Seed for every sample this estimator draws: the random-pair key draw,
        #: the pairing of those keys, and the candidate-edge training sample.
        #: AQL ``RAND()`` cannot be seeded, so when this is set the database
        #: orders by a seeded hash of ``_key`` instead. Unset, sampling is
        #: random, and identical runs on a collection larger than the sample
        #: learn slightly different models (febrl3: lambda 0.1033 vs 0.1026).
        self.random_pair_seed = random_pair_seed
        # A BatchSimilarityService (or anything exposing compute_similarities_detailed).
        self.similarity_service = similarity_service
        self.edge_collection = edge_collection
        self.field_names = list(field_names)
        self.agreement_thresholds = dict(agreement_thresholds or {})
        self.default_threshold = default_threshold
        self.model_collection = model_collection
        self.tf_collection = tf_collection
        self.algorithm = algorithm or getattr(
            similarity_service, "algorithm_name", "unknown"
        )
        #: Per-field comparison levels (structure only). When present, estimation
        #: is categorical over those bands instead of binary agree/disagree.
        self.comparison_levels = {
            field: [dict(level) for level in levels]
            for field, levels in (comparison_levels or {}).items()
            if field in set(self.field_names)
        }
        #: How u was obtained on the most recent estimate() call — persisted as
        #: provenance, since it materially changes what the weights mean.
        self._last_u_estimation: str = "unknown"

    # ------------------------------------------------------------------
    # Sampling + estimation
    # ------------------------------------------------------------------

    def _sample_order(self, identity: str) -> str:
        """AQL sort expression for a sample: seeded hash order, or RAND().

        ``identity`` must be stable across runs. A record's ``_key`` is; an
        edge's is not — edges are regenerated by blocking with fresh keys — so
        edges are identified by their endpoints.
        """
        if self.random_pair_seed is None:
            return "RAND()"
        return f"SHA1(CONCAT(@sample_seed, '|', {identity}))"

    def _sample_order_bind_vars(self) -> Dict[str, Any]:
        if self.random_pair_seed is None:
            return {}
        return {"sample_seed": str(self.random_pair_seed)}

    def sample_random_pair_comparisons(
        self, sample_size: int, source_collection: str
    ) -> List[Dict[str, float]]:
        """Compare RANDOM record pairs — the population ``u`` is defined over.

        Draws ``2 * sample_size`` random records in a single pass and pairs them
        off. Two records drawn at random from a real collection are
        overwhelmingly likely to be different entities, so their agreement rate
        estimates ``u`` (the probability a field agrees *by chance*) directly.

        This is deliberately NOT the candidate-edge population: those pairs
        already passed a similarity gate, so measuring ``u`` there conflates
        "non-match" with "near-match".
        """
        from ..utils.validation import validate_collection_name

        validate_collection_name(source_collection)
        cursor = self.db.aql.execute(
            """
            FOR d IN @@col
                SORT {order}
                LIMIT @n
                RETURN d._key
            """.format(order=self._sample_order("d._key")),
            bind_vars={
                "@col": source_collection,
                "n": min(int(sample_size) * 2, _MAX_RANDOM_KEY_DRAW),
                **self._sample_order_bind_vars(),
            },
        )
        keys = [k for k in cursor if k]
        if len(keys) < 2:
            return []

        # Pairing the two halves off gives at most len(keys)/2 pairs, and the
        # draw itself is capped by the collection — so a 2,173-record collection
        # returned 1,086 pairs however large sample_size was, silently. That
        # matters because u for a selective level can be of order 1e-4: at ~1,000
        # observations the expected count is 0, the estimate falls back to its
        # smoothing floor, and a floor standing in for a measurement inflates
        # log(m/u) instead of merely being imprecise. Measured effect of exactly
        # that on DBLP-ACM: the best operating point ran to 0.99 and F1 at the
        # shipped 0.8 default fell from 0.910 to 0.672.
        #
        # Once the keys are drawn, more pairs cost nothing extra from the
        # database: re-pair them at random. Each key may appear in several pairs,
        # which is fine — u is a property of the value distribution, not of a
        # matching. When the collection is smaller than the draw, `keys` IS the
        # population, so the pairs are formed against the true distribution.
        rng = random.Random(self.random_pair_seed)
        # A collection of k records only has k*(k-1)/2 distinct pairs; asking for
        # more would spin without finding any. Take most of what exists rather
        # than all of it, so the loop below is not hunting the last few pairs.
        distinct_possible = len(keys) * (len(keys) - 1) // 2
        wanted = min(int(sample_size), int(distinct_possible * 0.9) or distinct_possible)
        pairs: List[Tuple[str, str]] = []
        seen: set = set()
        max_attempts = wanted * 4 + 100
        attempts = 0
        while len(pairs) < wanted and attempts < max_attempts:
            attempts += 1
            a, b = rng.sample(keys, 2)
            pair = (a, b) if a < b else (b, a)
            if pair in seen:
                continue
            seen.add(pair)
            pairs.append(pair)
        if not pairs:
            return []
        if len(pairs) < int(sample_size):
            logger.info(
                "Drew %d random pairs from '%s' (%d keys); %d requested. u for a "
                "selective level may fall below the resolution of this sample.",
                len(pairs), source_collection, len(keys), int(sample_size),
            )

        detailed = self.similarity_service.compute_similarities_detailed(
            pairs, threshold=0.0, preserve_missing=True
        )
        return [d.get("field_scores", {}) for d in detailed]

    def estimate_u_from_random_pairs(
        self, sample_size: int, source_collection: str
    ) -> Dict[str, float]:
        """Measure per-field ``u`` as the agreement rate among random pairs.

        ``u_f = P(field f agrees | the pair is NOT a match)``. Because random
        pairs are effectively all non-matches, this is a direct count rather
        than something EM has to infer — and it is only counted over pairs where
        the field was actually observed, matching the null-level convention used
        by the scorer and by :meth:`EMEstimator.build_gamma`.

        Returns an empty dict when no random pairs could be drawn, so callers
        can fall back to joint EM estimation.
        """
        comparisons = self.sample_random_pair_comparisons(sample_size, source_collection)
        if not comparisons:
            return {}

        return binary_u_from_comparisons(
            comparisons,
            self.field_names,
            self.agreement_thresholds,
            self.default_threshold,
        )

    def estimate_categorical_u_from_random_pairs(
        self, sample_size: int, source_collection: str
    ) -> Dict[str, List[float]]:
        """Measure per-LEVEL ``u`` as the level distribution among random pairs.

        The multi-level counterpart of :meth:`estimate_u_from_random_pairs`, and
        the same argument applies unchanged: ``u_f,l = P(field f falls in level l
        | the pair is NOT a match)`` is defined over random record pairs, so it
        can be COUNTED there rather than inferred by EM over candidate pairs that
        have all cleared a similarity gate.

        Nothing about the categorical case makes this harder than the binary one.
        A scalar agreement rate cannot be "spread" across levels — but no
        spreading is required, because the whole level distribution is directly
        observable: score random pairs, bin each field with the same
        :func:`~entity_resolution.learning.em_estimator.assign_level` the
        estimator and scorer use, and count. Binning through that shared function
        is what guarantees these counts land in the bins EM will train against.

        Levels are counted only over pairs where the field was OBSERVED, matching
        the null-level convention used everywhere else: an absent field says
        nothing about chance agreement, and folding it in would inflate the
        fallback level.

        Returns a per-field probability vector aligned with that field's
        configured levels, ready to pass as ``fixed_u``. A field that was never
        observed is OMITTED rather than defaulted, so
        :func:`~entity_resolution.learning.em_estimator.estimate_categorical_mu`
        leaves it to joint EM instead of receiving an invented distribution.
        Returns an empty dict when no random pairs could be drawn or no levels are
        configured, so callers can fall back wholesale.

        .. warning::
           This is NOT the default for the categorical path, and the reason is
           measured. ``u`` belongs to the population the model will actually
           score. This pipeline scores blocked candidates, where similarity above
           0.6 is common; among random pairs it is nearly impossible. Measured on
           DBLP-ACM with bands 0.9/0.6, random pairs put ``u[title]`` at 5e-4
           against joint EM's 1.5e-2 — a ~30x smaller denominator, so every
           agreeing field contributes ~3.4 extra nats and scores saturate. The
           consequence, at the shipped 0.8 threshold: F1 fell from 0.910 to 0.672,
           and 4,363 of 32,278 candidates scored above 0.8 with all remaining
           discrimination squeezed into 0.97-1.00, making peak F1 depend on
           whether a threshold sweep lands on the right grid point (observed
           flipping between 0.72 and 0.91 across runs with near-identical models).

           Use this when the model scores an unblocked population, or when
           blocking is loose enough that candidates approximate all pairs. See
           ``docs/BENCHMARKS.md`` for the full comparison.
        """
        if not self.comparison_levels:
            return {}
        comparisons = self.sample_random_pair_comparisons(sample_size, source_collection)
        if not comparisons:
            return {}
        return categorical_u_from_comparisons(
            comparisons, self.comparison_levels, self.field_names
        )

    def sample_comparisons(self, sample_size: int) -> List[Dict[str, float]]:
        """Sample non-suppressed candidate pairs and compute per-field scores.

        This is the right population for estimating ``m`` (agreement given a
        match): true matches are concentrated among the candidates that survived
        blocking. It is the WRONG population for ``u`` — see
        :meth:`estimate_u_from_random_pairs`.
        """
        cursor = self.db.aql.execute(
            """
            FOR e IN @@edges
                FILTER e.suppressed != true
                SORT {order}
                LIMIT @n
                RETURN [e._from, e._to]
            """.format(order=self._sample_order("e._from, '|', e._to")),
            bind_vars={
                "@edges": self.edge_collection,
                "n": int(sample_size),
                **self._sample_order_bind_vars(),
            },
        )
        pairs: List[Tuple[str, str]] = [
            (extract_key_from_vertex_id(a), extract_key_from_vertex_id(b)) for a, b in cursor
        ]
        if not pairs:
            return []
        detailed = self.similarity_service.compute_similarities_detailed(
            pairs, threshold=0.0, preserve_missing=True
        )
        return [d.get("field_scores", {}) for d in detailed]

    def estimate(
        self,
        sample_size: int = 100_000,
        *,
        max_iterations: int = 50,
        tol: float = 1e-5,
        source_collection: Optional[str] = None,
        u_sample_size: int = 10_000,
        categorical_u_source: str = "candidates",
    ) -> EMResult:
        """Estimate m/u/lambda.

        When ``source_collection`` is given, ``u`` is first measured from random
        record pairs drawn from it and then held fixed while EM estimates ``m``
        and ``lambda`` over the candidate pairs. This two-population split is the
        correct construction: candidate pairs are the right sample for ``m`` but
        a biased one for ``u``, because they all cleared a similarity threshold.

        Without ``source_collection`` the estimator falls back to joint EM over
        candidates alone, which is left available for backward compatibility but
        yields an inflated ``u`` and correspondingly compressed match weights.
        The choice is recorded on the persisted model as ``u_estimation``.

        The MULTI-LEVEL path takes the opposite default, via
        ``categorical_u_source``. Both are available and both are measured; which
        one is right depends on the population being scored, not on which is more
        principled in the abstract. ``estimate_categorical_u_from_random_pairs``
        carries the numbers.
        """
        comparisons = self.sample_comparisons(sample_size)
        if not comparisons:
            raise ValueError(
                f"no candidate pairs sampled from '{self.edge_collection}'; "
                "run blocking/edge creation first"
            )

        estimator = EMEstimator(
            field_names=self.field_names,
            agreement_thresholds=self.agreement_thresholds,
            default_threshold=self.default_threshold,
            max_iterations=max_iterations,
            tol=tol,
        )

        # The two paths measure u over different shapes (a scalar per field vs a
        # distribution per field), so each draws its own random-pair sample.
        # Branching before sampling avoids paying for the sample the other path
        # would need — random-pair sampling recomputes similarities, so it is the
        # expensive half of estimation, not a lookup.
        if self.comparison_levels:
            logger.info(
                "Estimating categorical m/u over configured comparison levels for %s",
                sorted(self.comparison_levels),
            )
            if categorical_u_source not in ("candidates", "random_pairs"):
                raise ValueError(
                    "categorical_u_source must be 'candidates' or 'random_pairs', "
                    f"got {categorical_u_source!r}"
                )
            u_levels: Dict[str, List[float]] = {}
            if source_collection and categorical_u_source == "random_pairs":
                u_levels = self.estimate_categorical_u_from_random_pairs(
                    u_sample_size, source_collection
                )
                if u_levels:
                    logger.info(
                        "Measured per-level u from %d random pairs over '%s': %s",
                        u_sample_size, source_collection,
                        {
                            f: [round(x, 4) for x in v]
                            for f, v in u_levels.items()
                        },
                    )
                else:
                    logger.warning(
                        "Could not measure per-level u from '%s'; falling back to "
                        "joint EM estimation of u (biased upward).",
                        source_collection,
                    )
            result = estimator.estimate_categorical(
                comparisons, self.comparison_levels, fixed_u=u_levels or None
            )
            self._last_u_estimation = (
                "random_pairs_categorical" if u_levels else "joint_em_categorical"
            )
            return result

        fixed_u: Dict[str, float] = {}
        if source_collection:
            fixed_u = self.estimate_u_from_random_pairs(
                u_sample_size, source_collection
            )
            if fixed_u:
                logger.info(
                    "Estimated u from %d random pairs over '%s': %s",
                    u_sample_size, source_collection,
                    {k: round(v, 4) for k, v in fixed_u.items()},
                )
            else:
                logger.warning(
                    "Could not draw random pairs from '%s'; falling back to "
                    "joint EM estimation of u (biased upward).",
                    source_collection,
                )

        result = estimator.estimate(comparisons, fixed_u=fixed_u or None)
        self._last_u_estimation = (
            "random_pairs" if fixed_u else "joint_em_candidates_only"
        )
        return result

    # ------------------------------------------------------------------
    # Term frequencies (Splink's second pillar)
    # ------------------------------------------------------------------

    def compute_term_frequencies(
        self,
        source_collection: str,
        fields: Sequence[str],
        *,
        top_n: int = 100,
    ) -> Dict[str, Any]:
        """Per-field value frequencies via one COLLECT per field.

        Stores the ``top_n`` most common values and the total non-null count per
        field, so the scorer can scale u-probability by relative value frequency
        (a common value agreeing is weaker evidence than a rare one).
        """
        from ..utils.validation import validate_collection_name, validate_field_name

        validate_collection_name(source_collection)
        tables: Dict[str, Any] = {}
        for field in fields:
            validate_field_name(field)
            cursor = self.db.aql.execute(
                f"""
                FOR d IN @@col
                    FILTER d.{field} != null
                    COLLECT value = d.{field} WITH COUNT INTO cnt
                    // The value tie-break is load-bearing: with SORT cnt alone,
                    // which of several equally frequent values made the top_n
                    // cut varied run to run, so identical runs TF-adjusted
                    // different values and scored differently.
                    SORT cnt DESC, value ASC
                    LIMIT @top_n
                    RETURN {{value: value, count: cnt}}
                """,
                bind_vars={"@col": source_collection, "top_n": int(top_n)},
            )
            rows = list(cursor)
            total_cursor = self.db.aql.execute(
                f"""
                FOR d IN @@col
                    FILTER d.{field} != null
                    COLLECT WITH COUNT INTO cnt
                    RETURN cnt
                """,
                bind_vars={"@col": source_collection},
            )
            total = next(iter(total_cursor), 0)
            tables[field] = {
                "total": total,
                "top_values": [
                    {"value": r["value"], "count": r["count"],
                     "relative_frequency": (r["count"] / total) if total else 0.0}
                    for r in rows
                ],
            }
        return tables

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _ensure(self, name: str) -> None:
        if not self.db.has_collection(name):
            self.db.create_collection(name)

    def _next_version(self, chash: str) -> int:
        self._ensure(self.model_collection)
        cursor = self.db.aql.execute(
            """
            FOR d IN @@col FILTER d.config_hash == @h
                COLLECT AGGREGATE mx = MAX(d.version) RETURN mx
            """,
            bind_vars={"@col": self.model_collection, "h": chash},
        )
        current = next(iter(cursor), None)
        return int(current) + 1 if current else 1

    def persist(self, result: EMResult, *, sample_size: int) -> Dict[str, Any]:
        """Persist an EM result to ``er_model_params`` (versioned, config-hashed)."""
        chash = self.configuration_hash()
        version = self._next_version(chash)
        doc = {
            "_key": f"{chash}_v{version}",
            "config_hash": chash,
            "version": version,
            "algorithm": self.algorithm,
            "fields": result.fields,
            "agreement_thresholds": self._effective_thresholds(),
            "m": result.m,
            "u": result.u,
            "lambda": result.lambda_,
            "converged": result.converged,
            "iterations": result.iterations,
            "n_pairs": result.n_pairs,
            "log_likelihood": result.log_likelihood,
            "sample_size": sample_size,
            # Provenance: "random_pairs" means u was measured on an unbiased
            # non-match sample; "joint_em_candidates_only" means it was inferred
            # from candidates alone and is inflated. Weights are not comparable
            # across the two, so consumers must be able to tell them apart.
            "u_estimation": self._last_u_estimation,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        # Multi-level models carry their learned per-level probabilities plus the
        # band structure they were estimated against. Both are needed to rebuild
        # the scorer: the probabilities are meaningless without the thresholds
        # that produced them.
        levels = getattr(result, "level_names", None)
        if levels:
            doc["model_type"] = "categorical"
            doc["comparison_levels"] = self._learned_comparison_levels(result)
            doc["level_observed_counts"] = dict(result.observed_counts)
            # A categorical result's m/u are per-level VECTORS, but the scorer's
            # base model is scalar per field (it drives fields without levels and
            # the term-frequency adjustment). Collapse to the binary equivalent —
            # P(reaches any level above the fallback) — so a categorical model
            # still loads through the same code path. Writing the vectors here
            # would make FellegiSunterScorer clip a list and fail at load.
            doc["m"] = {f: _collapse_to_binary(result.m[f]) for f in result.fields}
            doc["u"] = {f: _collapse_to_binary(result.u[f]) for f in result.fields}
            doc["m_levels"] = {f: list(result.m[f]) for f in result.fields}
            doc["u_levels"] = {f: list(result.u[f]) for f in result.fields}
        else:
            doc["model_type"] = "binary"
        # A degeneracy warning travels with the model, whichever path produced
        # it. A caller loading it months later has no other way to learn the fit
        # was unsound, and an unsound model is indistinguishable from a sound one
        # by inspection. This sat inside the categorical branch, so the binary
        # path persisted no warning even once it had one to persist.
        if getattr(result, "warning", None):
            doc["fit_warning"] = result.warning
        self.db.collection(self.model_collection).insert(doc, overwrite=True)
        return doc

    def _learned_comparison_levels(self, result: Any) -> Dict[str, Any]:
        """Merge learned m/u back into the configured band structure."""
        thresholds = {
            field: [level.get("min_similarity") for level in levels]
            for field, levels in self.comparison_levels.items()
        }
        return result.to_comparison_levels(
            {f: thresholds[f] for f in result.fields if f in thresholds}
        )

    def persist_term_frequencies(self, tables: Dict[str, Any]) -> int:
        """Persist TF tables, one doc per field (overwrite by field key)."""
        self._ensure(self.tf_collection)
        coll = self.db.collection(self.tf_collection)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        count = 0
        for field, table in tables.items():
            coll.insert(
                {"_key": field, "field": field, "updated_at": now, **table},
                overwrite=True,
            )
            count += 1
        return count

    def _effective_thresholds(self) -> Dict[str, float]:
        return {f: self.agreement_thresholds.get(f, self.default_threshold) for f in self.field_names}

    def configuration_hash(self) -> str:
        """Stable identity for the exact comparison model this estimator uses."""
        return config_hash(
            self.field_names,
            self._effective_thresholds(),
            self.algorithm,
            self.comparison_levels or None,
        )

    def list_model_configurations(self) -> List[Dict[str, Any]]:
        """Summarise the configurations models have been trained under.

        Used to explain a lookup miss: a model existing under a *different*
        configuration is a different situation from no model at all, and the
        two need different fixes.
        """
        if not self.db.has_collection(self.model_collection):
            return []
        cursor = self.db.aql.execute(
            """
            FOR d IN @@col
                COLLECT h = d.config_hash
                AGGREGATE latest = MAX(d.version), trained = MAX(d.created_at)
                RETURN { config_hash: h, version: latest, created_at: trained }
            """,
            bind_vars={"@col": self.model_collection},
        )
        return list(cursor)

    def load_term_frequencies(self) -> Dict[str, Dict[Any, float]]:
        """Load persisted TF tables as ``{field: {value: relative_frequency}}``.

        Returns an empty dict when the collection does not exist yet, so a
        scorer can be built before any TF run has happened.
        """
        from .fellegi_sunter_scorer import term_frequency_tables_from_docs

        if not self.db.has_collection(self.tf_collection):
            return {}
        docs = list(self.db.collection(self.tf_collection).all())
        return term_frequency_tables_from_docs(docs)

    def load_latest(self, chash: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Load the highest-versioned model for one configuration.

        ``chash`` defaults to this estimator's own :meth:`configuration_hash`,
        so a model is only ever returned for the comparisons it was trained
        under. Pass another configuration's hash (see
        :meth:`list_model_configurations`) to load that model deliberately.

        Returns ``None`` when the configuration has no model. Through 3.10.2 a
        call without ``chash`` returned the most recently created model under
        *any* configuration, so retraining after a config change handed back
        m/u estimated under a different field set or agreement thresholds, and
        nothing said so. A model's configuration is part of its identity.
        """
        if not self.db.has_collection(self.model_collection):
            return None
        explicit = bool(chash)
        chash = chash or self.configuration_hash()
        cursor = self.db.aql.execute(
            "FOR d IN @@col FILTER d.config_hash == @h "
            "SORT d.version DESC LIMIT 1 RETURN d",
            bind_vars={"@col": self.model_collection, "h": chash},
        )
        doc = next(iter(cursor), None)
        if doc is None and not explicit:
            others = [c.get("config_hash") for c in self.list_model_configurations()]
            if others:
                logger.warning(
                    "No model trained under this estimator's configuration (%s); "
                    "models exist for %d other configuration(s): %s. They are not "
                    "used: retrain, or pass a hash to load_latest() explicitly.",
                    chash, len(others), ", ".join(map(str, others)),
                )
        return doc

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------

    def run(
        self,
        source_collection: str,
        *,
        sample_size: int = 100_000,
        with_term_frequencies: bool = True,
        tf_fields: Optional[Sequence[str]] = None,
        u_sample_size: int = 10_000,
        categorical_u_source: str = "candidates",
    ) -> Dict[str, Any]:
        """Estimate, persist, and (optionally) compute/persist term frequencies.

        ``source_collection`` is passed through to :meth:`estimate` so the binary
        path measures ``u`` from random record pairs rather than inferring it from
        the biased candidate population. ``categorical_u_source`` selects the same
        choice for the multi-level path, where the default differs — see
        :meth:`estimate_categorical_u_from_random_pairs`.
        """
        result = self.estimate(
            sample_size,
            source_collection=source_collection,
            u_sample_size=u_sample_size,
            categorical_u_source=categorical_u_source,
        )
        model_doc = self.persist(result, sample_size=sample_size)
        out: Dict[str, Any] = {
            "model": result.to_dict(),
            "model_key": model_doc["_key"],
            "version": model_doc["version"],
            "u_estimation": model_doc["u_estimation"],
        }
        if with_term_frequencies:
            fields = list(tf_fields) if tf_fields else self.field_names
            tables = self.compute_term_frequencies(source_collection, fields)
            out["term_frequency_fields"] = self.persist_term_frequencies(tables)
        return out
