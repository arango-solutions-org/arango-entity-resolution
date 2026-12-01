"""Is a review band worth adjudicating? Measure it against the errors.

Routing pairs in a score band to an LLM or a person only pays if the band holds
the matcher's mistakes. Measured on Amazon-Google, the shipped 0.55-0.80 band
held 8.5% of the errors and 0.30-0.95 held 61%: the difference between a tier
worth +0.02 F1 and one worth +0.25 (``docs/BENCHMARKS.md``). A band is a claim
about where the errors are, so it is checked against them (PRD REQ-L05).

Two functions, both label-driven:

* :func:`measure_review_bands` reports, for each candidate band, how many pairs
  it holds, what share of the labelled errors fall inside it, and the F1 a
  perfect adjudicator (an *oracle*) would reach by judging it. The oracle is an
  upper bound: if it barely moves F1 on a band, no model is worth running there.
* :func:`select_review_band` derives a band from the labelled errors: the
  narrowest score interval holding a target share of them. With too few
  labelled errors it declines and says so, rather than return a band that looks
  measured and is not.

Labels are a truth set, a labelled sample, or analyst verdicts. Human verdicts
from a :class:`~entity_resolution.reasoning.feedback.FeedbackStore` carry the
score each pair had, so :func:`labelled_scores_from_feedback` turns review
history into the input both functions need. Verdicts collected only inside an
earlier band cannot reveal errors outside it; ``labelled_score_range`` in each
result shows what the labels cover.

``scripts/measure_review_band.py`` produces the published band table through
:func:`measure_review_bands`, so the product and the benchmark share one
implementation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

Pair = Tuple[str, str]
Band = Tuple[float, float]
Scores = Union[Mapping[Pair, float], Iterable[Tuple[str, str, float]]]

#: The verification band ``LLMMatchVerifier`` uses when none is configured.
#: It was never derived from data, and measured it held 8.5% of errors on
#: Amazon-Google. Anything that applies it says that it is the default.
DEFAULT_REVIEW_BAND: Band = (0.55, 0.80)

#: Bands :func:`measure_review_bands` compares when none are given: the default
#: first, then progressively wider ones. Upper bounds above 1.0 include a
#: perfect score, since bands are half-open ``[low, high)``.
CANDIDATE_BANDS: List[Band] = [DEFAULT_REVIEW_BAND, (0.40, 0.90), (0.30, 0.95), (0.20, 1.01), (0.0, 1.01)]


def _canon(a: str, b: str) -> Pair:
    return (a, b) if a < b else (b, a)


def _score_map(scores: Scores) -> Dict[Pair, float]:
    if isinstance(scores, Mapping):
        return {_canon(*pair): float(s) for pair, s in scores.items()}
    return {_canon(a, b): float(s) for a, b, s in scores}


def _f1(predicted: Set[Pair], truth: Set[Pair]) -> Dict[str, float]:
    tp = len(predicted & truth)
    p = tp / len(predicted) if predicted else 0.0
    r = tp / len(truth) if truth else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if (p + r) else 0.0}


@dataclass
class BandMeasurement:
    """One band's contents and what judging it perfectly would be worth."""

    band: Band
    #: Scored pairs in ``[low, high)``, labelled or not: the adjudication cost.
    pairs: int
    labelled_pairs: int
    #: Labelled matches in the band.
    true_pairs: int
    errors_in_band: int
    #: Share of *all* labelled errors in the band, including matches that were
    #: never scored (blocking misses), which no band can reach.
    error_share: float
    oracle_f1: float
    oracle_delta_f1: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "band": list(self.band),
            "pairs": self.pairs,
            "labelled_pairs": self.labelled_pairs,
            "true_pairs": self.true_pairs,
            "errors_in_band": self.errors_in_band,
            "error_share": round(self.error_share, 4),
            "oracle_f1": round(self.oracle_f1, 4),
            "oracle_delta_f1": round(self.oracle_delta_f1, 4),
        }


@dataclass
class ReviewBandReport:
    """Where a matcher's labelled errors sit relative to candidate bands."""

    threshold: float
    labelled_pairs: int
    false_positives: int
    false_negatives: int
    #: Labelled matches with no score: errors outside every band.
    unscored_matches: int
    baseline: Dict[str, float]
    bands: List[BandMeasurement]
    labelled_score_range: Optional[Band]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "threshold": self.threshold,
            "labelled_pairs": self.labelled_pairs,
            "errors": {
                "false_positives": self.false_positives,
                "false_negatives": self.false_negatives,
                "unscored_matches": self.unscored_matches,
            },
            "baseline": {k: round(v, 4) for k, v in self.baseline.items()},
            "labelled_score_range": list(self.labelled_score_range) if self.labelled_score_range else None,
            "bands": [b.to_dict() for b in self.bands],
        }


def measure_review_bands(
    scores: Scores,
    labels: Mapping[Pair, bool],
    threshold: float,
    bands: Optional[Sequence[Band]] = None,
) -> ReviewBandReport:
    """Report the share of labelled errors inside each candidate band.

    Parameters
    ----------
    scores:
        The matcher's score for each candidate pair, as ``{(a, b): score}`` or
        ``(a, b, score)`` triples. Pair order does not matter.
    labels:
        ``{(a, b): is_match}`` for the pairs whose answer is known. A labelled
        match with no score is a pair blocking never produced: it counts as a
        false negative that no band can reach. Unlabelled scored pairs count
        toward a band's ``pairs`` (its cost) and nothing else.
    threshold:
        The operating point errors are judged at: a pair scoring at or above it
        is predicted a match.
    bands:
        Half-open ``[low, high)`` intervals. Defaults to :data:`CANDIDATE_BANDS`.
    """
    by_pair = _score_map(scores)
    known = {_canon(*pair): bool(is_match) for pair, is_match in labels.items()}
    truth = {p for p, is_match in known.items() if is_match}
    labelled_scored = {p for p in known if p in by_pair}
    predicted = {p for p in labelled_scored if by_pair[p] >= threshold}
    errors = (predicted - truth) | (truth - predicted)
    baseline = _f1(predicted, truth)

    measured = []
    for low, high in bands or CANDIDATE_BANDS:
        in_band = {p for p, s in by_pair.items() if low <= s < high}
        labelled_in_band = in_band & labelled_scored
        oracle = _f1((predicted - labelled_in_band) | (labelled_in_band & truth), truth)
        errs = len(errors & in_band)
        measured.append(BandMeasurement(
            band=(low, high),
            pairs=len(in_band),
            labelled_pairs=len(labelled_in_band),
            true_pairs=len(labelled_in_band & truth),
            errors_in_band=errs,
            error_share=errs / len(errors) if errors else 0.0,
            oracle_f1=oracle["f1"],
            oracle_delta_f1=oracle["f1"] - baseline["f1"],
        ))

    covered = [by_pair[p] for p in labelled_scored]
    return ReviewBandReport(
        threshold=threshold,
        labelled_pairs=len(known),
        false_positives=len(predicted - truth),
        false_negatives=len(truth - predicted),
        unscored_matches=len(truth - set(by_pair)),
        baseline=baseline,
        bands=measured,
        labelled_score_range=(min(covered), max(covered)) if covered else None,
    )


@dataclass
class ReviewBandSelection:
    """A review band and the evidence for it, or the reason there is none."""

    low: float
    high: float
    #: ``"labelled_errors"`` when derived from errors, ``"default"`` when the
    #: selection declined and :data:`DEFAULT_REVIEW_BAND` is returned unchanged.
    method: str
    #: The derived band measured against the same labels (``None`` if declined).
    measurement: Optional[BandMeasurement]
    scored_errors: int
    target_error_share: float
    labelled_score_range: Optional[Band]
    warning: Optional[str] = None
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def band(self) -> Band:
        return (self.low, self.high)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "low_threshold": self.low,
            "high_threshold": self.high,
            "method": self.method,
            "measurement": self.measurement.to_dict() if self.measurement else None,
            "scored_errors": self.scored_errors,
            "target_error_share": self.target_error_share,
            "labelled_score_range": list(self.labelled_score_range) if self.labelled_score_range else None,
            "warning": self.warning,
            "diagnostics": dict(self.diagnostics),
        }


def select_review_band(
    scores: Scores,
    labels: Mapping[Pair, bool],
    threshold: float,
    *,
    target_error_share: float = 0.8,
    min_errors: int = 20,
) -> ReviewBandSelection:
    """Derive the narrowest band holding ``target_error_share`` of the errors.

    Only errors with a score can be adjudicated, so the target applies to them;
    the returned measurement also states the share of *all* labelled errors,
    blocking misses included. The band is rounded outward to four decimals, so
    every error it was built from is inside ``[low, high)``, the comparison
    both the measurement and ``LLMMatchVerifier`` use.

    With fewer than ``min_errors`` scored errors the selection declines: it
    returns :data:`DEFAULT_REVIEW_BAND`, ``method="default"`` and a warning,
    because a band fitted to a handful of mistakes is a guess that looks like a
    measurement.
    """
    if not 0.0 < target_error_share <= 1.0:
        raise ValueError(f"target_error_share must be in (0, 1], got {target_error_share}")
    if min_errors < 1:
        raise ValueError(f"min_errors must be at least 1, got {min_errors}")

    by_pair = _score_map(scores)
    report = measure_review_bands(by_pair, labels, threshold, bands=[])
    known = {_canon(*pair): bool(m) for pair, m in labels.items()}
    error_scores = sorted(
        s for p, s in by_pair.items()
        if p in known and (s >= threshold) != known[p]
    )
    n = len(error_scores)
    common = dict(
        scored_errors=n,
        target_error_share=target_error_share,
        labelled_score_range=report.labelled_score_range,
    )
    if n < min_errors:
        return ReviewBandSelection(
            low=DEFAULT_REVIEW_BAND[0], high=DEFAULT_REVIEW_BAND[1], method="default",
            measurement=None,
            warning=(
                f"Only {n} labelled error(s) have a score (need {min_errors}); the "
                f"band {DEFAULT_REVIEW_BAND[0]}-{DEFAULT_REVIEW_BAND[1]} is the "
                f"unmeasured default, not a band derived from your data. Label "
                f"more pairs around the threshold."
            ),
            diagnostics={"unscored_matches": report.unscored_matches},
            **common,
        )

    k = max(1, math.ceil(target_error_share * n))
    start = min(range(n - k + 1), key=lambda i: (error_scores[i + k - 1] - error_scores[i], i))
    low = math.floor(error_scores[start] * 10_000) / 10_000
    high = (math.floor(error_scores[start + k - 1] * 10_000) + 1) / 10_000
    (measurement,) = measure_review_bands(by_pair, labels, threshold, bands=[(low, high)]).bands

    warning = None
    span = report.labelled_score_range
    if span and (low <= span[0] or high > span[1]):
        warning = (
            f"The band reaches the edge of the labelled scores ({span[0]:.4f}-"
            f"{span[1]:.4f}): errors beyond what the labels cover cannot be "
            f"seen, so the band may need to be wider. Label pairs outside it."
        )
    return ReviewBandSelection(
        low=low, high=high, method="labelled_errors", measurement=measurement,
        warning=warning,
        diagnostics={
            "errors_covered": k,
            "unscored_matches": report.unscored_matches,
            "scored_pairs_in_band": measurement.pairs,
            "scored_pairs": len(by_pair),
        },
        **common,
    )


def labelled_scores_from_feedback(
    store: Any,
    sources: Sequence[str] = ("human",),
) -> Tuple[Dict[Pair, float], Dict[Pair, bool]]:
    """Scores and labels from stored verdicts, for the two functions above.

    Each :class:`~entity_resolution.reasoning.feedback.FeedbackStore` verdict
    records the pair's similarity score when it was judged. Only ``"human"``
    verdicts are used by default: an LLM's verdicts are what a band is being
    chosen *for*, so treating them as truth would grade the model against
    itself.
    """
    allowed = set(sources)
    scores: Dict[Pair, float] = {}
    labels: Dict[Pair, bool] = {}
    for verdict in store.all_verdicts():
        if verdict.get("source") not in allowed or verdict.get("decision") not in ("match", "no_match"):
            continue
        if verdict.get("score") is None:  # labelled, but never scored here
            continue
        pair = _canon(str(verdict["key_a"]), str(verdict["key_b"]))
        scores[pair] = float(verdict["score"])
        labels[pair] = verdict["decision"] == "match"
    return scores, labels
