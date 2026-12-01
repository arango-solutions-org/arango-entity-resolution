"""REQ-L05: a review band is justified against the error distribution.

The product must report what share of its errors fall inside a candidate band,
and must not present the fixed 0.55-0.80 default as suitable without evidence.
Measured on Amazon-Google that default held 8.5% of the errors.

Only the database wire is faked here (a hand-written store that raises on
anything it does not implement); every class under test is the real one.
"""

from __future__ import annotations

import logging
import random

import pytest

from entity_resolution.learning.review_band import (
    CANDIDATE_BANDS,
    DEFAULT_REVIEW_BAND,
    labelled_scores_from_feedback,
    measure_review_bands,
    select_review_band,
)


# ---------------------------------------------------------------------------
# measure_review_bands
# ---------------------------------------------------------------------------

#: Threshold 0.5. Errors: c-d (match scored 0.45, a false negative), e-f (non-
#: match scored 0.62, a false positive), and x-y (a match blocking never
#: scored). a-b and g-h are right; u-v is scored but unlabelled.
SCORES = {("a", "b"): 0.91, ("d", "c"): 0.45, ("e", "f"): 0.62, ("g", "h"): 0.10, ("u", "v"): 0.58}
LABELS = {("a", "b"): True, ("c", "d"): True, ("e", "f"): False, ("g", "h"): False, ("y", "x"): True}


def test_measure_counts_errors_and_shares_per_band():
    report = measure_review_bands(SCORES, LABELS, threshold=0.5, bands=[(0.4, 0.7), (0.55, 0.8)])

    assert (report.false_positives, report.false_negatives, report.unscored_matches) == (1, 2, 1)
    wide, narrow = report.bands
    # [0.4, 0.7): c-d, e-f and the unlabelled u-v; two of the three errors.
    assert (wide.pairs, wide.labelled_pairs, wide.true_pairs, wide.errors_in_band) == (3, 2, 1, 2)
    assert wide.error_share == pytest.approx(2 / 3)
    # [0.55, 0.8): e-f and u-v; only the false positive.
    assert (narrow.pairs, narrow.errors_in_band) == (2, 1)
    assert narrow.error_share == pytest.approx(1 / 3)
    assert report.labelled_score_range == (0.10, 0.91)


def test_oracle_judging_a_band_perfectly_bounds_its_value():
    report = measure_review_bands(SCORES, LABELS, threshold=0.5, bands=[(0.4, 0.7)])
    # Baseline predicts {a-b, e-f}; truth {a-b, c-d, x-y}: P 1/2, R 1/3, F1 0.4.
    assert report.baseline["f1"] == pytest.approx(0.4)
    # Judging [0.4, 0.7) perfectly fixes c-d and e-f; x-y is unreachable.
    (band,) = report.bands
    assert band.oracle_f1 == pytest.approx(0.8)
    assert band.oracle_delta_f1 == pytest.approx(0.4)


def test_measure_accepts_triples_and_either_pair_order():
    triples = [(b, a, s) for (a, b), s in SCORES.items()]
    assert measure_review_bands(triples, LABELS, 0.5).to_dict() == measure_review_bands(SCORES, LABELS, 0.5).to_dict()


def test_default_candidate_bands_start_with_the_shipped_default():
    assert CANDIDATE_BANDS[0] == DEFAULT_REVIEW_BAND == (0.55, 0.80)
    report = measure_review_bands(SCORES, LABELS, 0.5)
    assert [b.band for b in report.bands] == CANDIDATE_BANDS


# ---------------------------------------------------------------------------
# select_review_band
# ---------------------------------------------------------------------------

def _errors_between(low, high, n_errors=60, seed=7):
    """Scored pairs whose errors all sit in [low, high), with clean pairs outside."""
    rng = random.Random(seed)
    scores, labels = {}, {}
    for i in range(n_errors):
        s = round(rng.uniform(low, high - 1e-3), 4)
        scores[(f"e{i}", f"f{i}")] = s
        labels[(f"e{i}", f"f{i}")] = s < 0.5  # wrong side of the 0.5 threshold
    for i in range(200):
        s = round(rng.uniform(0.0, 0.2), 4) if i % 2 else round(rng.uniform(0.9, 1.0), 4)
        scores[(f"c{i}", f"d{i}")] = s
        labels[(f"c{i}", f"d{i}")] = s >= 0.5
    return scores, labels


def test_select_derives_the_band_from_where_the_errors_are():
    scores, labels = _errors_between(0.35, 0.65)
    sel = select_review_band(scores, labels, threshold=0.5, target_error_share=1.0)

    assert sel.method == "labelled_errors" and sel.warning is None
    assert 0.35 <= sel.low and sel.high <= 0.66
    assert sel.measurement.error_share == 1.0
    assert sel.measurement.pairs == 60  # none of the clean pairs is adjudicated
    # The shipped default would have caught only part of the same errors.
    (default,) = measure_review_bands(scores, labels, 0.5, bands=[DEFAULT_REVIEW_BAND]).bands
    assert default.error_share < 0.6


def test_select_with_a_lower_target_returns_a_narrower_band():
    scores, labels = _errors_between(0.35, 0.65)
    full = select_review_band(scores, labels, 0.5, target_error_share=1.0)
    most = select_review_band(scores, labels, 0.5, target_error_share=0.5)
    assert most.high - most.low < full.high - full.low
    assert most.measurement.error_share >= 0.5


def test_select_takes_the_narrowest_window_not_the_first():
    # Six errors at threshold 0.5; half of them (k=3) fit in 0.50-0.52, a
    # window 0.02 wide, while the lowest three span 0.10-0.50.
    error_scores = [0.10, 0.30, 0.50, 0.51, 0.52, 0.53]
    scores = {(f"a{i}", f"b{i}"): s for i, s in enumerate(error_scores)}
    labels = {p: s < 0.5 for p, s in scores.items()}  # every pair is on the wrong side
    sel = select_review_band(scores, labels, 0.5, target_error_share=0.5, min_errors=1)
    assert (sel.low, sel.high) == (0.50, 0.5201)
    assert sel.measurement.errors_in_band == 3


def test_select_declines_without_enough_labelled_errors():
    scores, labels = _errors_between(0.35, 0.65, n_errors=5)
    sel = select_review_band(scores, labels, 0.5, min_errors=20)
    assert sel.method == "default" and sel.band == DEFAULT_REVIEW_BAND
    assert sel.measurement is None
    assert "unmeasured default" in sel.warning and "5 labelled error" in sel.warning


def test_select_warns_when_the_band_reaches_the_edge_of_the_labels():
    # Labels only cover 0.4-0.6, as verdicts gathered inside an old band would.
    scores, labels = _errors_between(0.4, 0.6)
    scores = {p: s for p, s in scores.items() if 0.4 <= s < 0.6}
    labels = {p: labels[p] for p in scores}
    sel = select_review_band(scores, labels, 0.5, target_error_share=1.0)
    assert sel.method == "labelled_errors"
    assert "edge of the labelled scores" in sel.warning


@pytest.mark.parametrize("kwargs", [{"target_error_share": 0.0}, {"target_error_share": 1.5}, {"min_errors": 0}])
def test_select_rejects_meaningless_parameters(kwargs):
    with pytest.raises(ValueError):
        select_review_band(SCORES, LABELS, 0.5, **kwargs)


# ---------------------------------------------------------------------------
# Labels from the product's own review history
# ---------------------------------------------------------------------------

class _Collection:
    def __init__(self):
        self.docs = {}

    def insert(self, doc, overwrite=False):
        if doc["_key"] in self.docs and not overwrite:
            raise KeyError(doc["_key"])
        self.docs[doc["_key"]] = dict(doc)

    def get(self, key):
        return self.docs.get(key)

    def count(self):
        return len(self.docs)


class _AQL:
    def __init__(self, db):
        self.db = db

    def execute(self, query, bind_vars=None, **_kw):
        if " ".join(query.split()) == "FOR doc IN @@col RETURN doc":
            return iter(list(self.db.collection(bind_vars["@col"]).docs.values()))
        raise NotImplementedError(query)


class _DB:
    """Just enough of python-arango for FeedbackStore; anything else raises."""

    def __init__(self):
        self._cols = {}
        self.aql = _AQL(self)

    def has_collection(self, name):
        return name in self._cols

    def create_collection(self, name, **_kw):
        return self._cols.setdefault(name, _Collection())

    def collection(self, name):
        return self._cols[name]


def _store():
    from entity_resolution.reasoning.feedback import FeedbackStore

    return FeedbackStore(_DB(), collection="verdicts")


def test_human_correction_keeps_the_score_the_pair_was_judged_at():
    """Through 3.10.2 every Workbench verdict stored score 0.0, overwriting it."""
    store = _store()
    store.save({"_key": "a"}, {"_key": "b"}, score=0.67, decision="match", confidence=0.8, source="llm")
    store.record_human_correction("b", "a", "no_match")
    (verdict,) = store.all_verdicts()
    assert (verdict["source"], verdict["decision"], verdict["score"]) == ("human", "no_match", 0.67)


def test_human_correction_on_an_unscored_pair_records_the_score_as_unknown():
    store = _store()
    store.record_human_correction("a", "b", "match")
    assert store.all_verdicts()[0]["score"] is None


def test_labelled_scores_from_feedback_uses_human_verdicts_only():
    store = _store()
    store.save({"_key": "a"}, {"_key": "b"}, score=0.6, decision="match", confidence=0.9, source="llm")
    store.save({"_key": "c"}, {"_key": "d"}, score=0.7, decision="no_match", confidence=0.9, source="llm")
    store.record_human_correction("c", "d", "match")  # keeps 0.7
    store.record_human_correction("e", "f", "no_match")  # never scored: skipped
    scores, labels = labelled_scores_from_feedback(store)
    assert scores == {("c", "d"): 0.7}
    assert labels == {("c", "d"): True}


def test_threshold_optimizer_ignores_verdicts_without_a_score():
    from entity_resolution.reasoning.feedback import ThresholdOptimizer

    store = _store()
    for i in range(30):
        store.record_human_correction(f"a{i}", f"b{i}", "match")
    result = ThresholdOptimizer(store, min_samples=20).optimize()
    assert result["optimized"] is False and result["sample_count"] == 0


# ---------------------------------------------------------------------------
# The default band is reported as the default
# ---------------------------------------------------------------------------

def test_verifier_reports_whether_its_band_is_the_default():
    from entity_resolution.reasoning.llm_verifier import LLMMatchVerifier

    assert LLMMatchVerifier(model="test/model", api_key="k").review_band() == {
        "low": 0.55, "high": 0.80, "source": "default"}
    assert LLMMatchVerifier(model="test/model", api_key="k", low_threshold=0.3, high_threshold=0.95
                            ).review_band() == {"low": 0.3, "high": 0.95, "source": "configured"}


def test_adaptive_verifier_marks_a_feedback_derived_band():
    from entity_resolution.reasoning.feedback import AdaptiveLLMVerifier

    store = _store()
    for i in range(40):
        s = 0.3 + i * 0.015
        store.save({"_key": f"a{i}"}, {"_key": f"b{i}"}, score=s,
                   decision="match" if s > 0.6 else "no_match", confidence=1.0, source="human")
    adaptive = AdaptiveLLMVerifier(store, optimizer_min_samples=20, model="test/model", api_key="k")
    assert adaptive.verifier.band_source == "default"
    assert adaptive.optimize_thresholds()["optimized"] is True
    assert adaptive.verifier.band_source == "feedback"


def test_config_distinguishes_an_unset_band_from_a_chosen_one():
    from entity_resolution.config.er_config import ActiveLearningConfig

    unset = ActiveLearningConfig.from_dict({"enabled": True})
    assert unset.band_is_default and (unset.low_threshold, unset.high_threshold) == (0.55, 0.80)
    assert "low_threshold" not in unset.to_dict()  # a default is not written back as a choice

    chosen = ActiveLearningConfig.from_dict({"enabled": True, "low_threshold": 0.3, "high_threshold": 0.95})
    assert not chosen.band_is_default
    again = ActiveLearningConfig.from_dict(chosen.to_dict())
    assert (again.low_threshold, again.high_threshold, again.band_is_default) == (0.3, 0.95, False)


def _pipeline(active_learning):
    from test_wiring_conformance import FakeDatabase

    from entity_resolution import ConfigurableERPipeline
    from entity_resolution.config.er_config import ERPipelineConfig

    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "entity_type": "company", "collection_name": "companies",
        "blocking": {"strategy": "exact", "fields": [{"field": "name"}]},
        "similarity": {"field_weights": {"name": 1.0}, "threshold": 0.85},
        "active_learning": {"enabled": True, "model": "test/model", **active_learning},
    }})
    return ConfigurableERPipeline(db=FakeDatabase(), config=config)


class _ScoresOutsideAnyBand:
    """Similarity stage stub: both pairs score clear of the band, so no LLM call."""

    def compute_similarities_detailed(self, candidate_pairs, threshold):
        return [{"doc1_key": "a", "doc2_key": "b", "field_scores": {"name": 0.95}, "weighted_score": 0.95},
                {"doc1_key": "c", "doc2_key": "d", "field_scores": {"name": 0.10}, "weighted_score": 0.10}]

    def batch_fetch_documents(self, keys):
        return {}


def test_pipeline_run_reports_and_warns_about_the_default_band(caplog):
    pipe = _pipeline({})
    with caplog.at_level(logging.WARNING):
        matches = pipe._run_similarity_with_active_learning(_ScoresOutsideAnyBand(), [("a", "b"), ("c", "d")])
    assert matches == [("a", "b", 0.95)]
    assert pipe._active_learning_stats["review_band"] == {"low": 0.55, "high": 0.80, "source": "default"}
    assert "unmeasured default" in caplog.text


def test_pipeline_run_with_a_chosen_band_reports_it_without_a_warning(caplog):
    pipe = _pipeline({"low_threshold": 0.3, "high_threshold": 0.95})
    with caplog.at_level(logging.WARNING):
        pipe._run_similarity_with_active_learning(_ScoresOutsideAnyBand(), [("a", "b"), ("c", "d")])
    assert pipe._active_learning_stats["review_band"] == {"low": 0.3, "high": 0.95, "source": "configured"}
    assert "unmeasured default" not in caplog.text


def test_mcp_options_leave_an_unset_band_unset():
    from entity_resolution.mcp.normalization import normalize_find_duplicates_args

    unset = normalize_find_duplicates_args(collection="c", fields=["name"], enable_active_learning=True)
    assert (unset.active_learning_low_threshold, unset.active_learning_high_threshold) == (None, None)

    via_options = normalize_find_duplicates_args(
        collection="c", fields=["name"], enable_active_learning=True,
        options={"active_learning": {"low_threshold": 0.3, "high_threshold": 0.95}},
    )
    assert (via_options.active_learning_low_threshold, via_options.active_learning_high_threshold) == (0.3, 0.95)
    assert not [w for w in via_options.deprecation_warnings if "threshold" in w]
