"""Unit tests for ModelParameterEstimator (plan 1.1 part A)."""

from __future__ import annotations

import numpy as np
import pytest

from entity_resolution.learning.model_parameter_estimator import (
    ModelParameterEstimator,
    config_hash,
)


class _FakeCollection:
    def __init__(self, name):
        self.name = name
        self.docs = {}

    def insert(self, doc, overwrite=False):
        self.docs[doc["_key"]] = dict(doc)

    def __iter__(self):
        return iter(self.docs.values())


class _FakeAQL:
    def __init__(self, db):
        self.db = db

    def execute(self, query, bind_vars=None):
        q = " ".join(query.split())
        bind_vars = bind_vars or {}
        if "SORT RAND()" in q:  # pair sampling
            return iter(self.db._sample_pairs[: bind_vars.get("n", 0)])
        if "COLLECT h = d.config_hash" in q:  # list_model_configurations
            coll = self.db._coll(bind_vars["@col"])
            hashes = sorted({d["config_hash"] for d in coll.docs.values()})
            return iter([{"config_hash": h} for h in hashes])
        if "MAX(d.version)" in q:  # next-version lookup
            coll = self.db._coll(bind_vars["@col"])
            versions = [d["version"] for d in coll.docs.values()
                        if d.get("config_hash") == bind_vars["h"]]
            return iter([max(versions)] if versions else [None])
        # load_latest always filters to one config_hash and takes the highest
        # version within it. A query without the filter gets no results here,
        # so a regression to "newest model under any configuration" fails.
        if "SORT d.version DESC" in q and "FILTER d.config_hash == @h" in q:
            coll = self.db._coll(bind_vars["@col"])
            candidates = [d for d in coll.docs.values() if d.get("config_hash") == bind_vars["h"]]
            docs = sorted(candidates, key=lambda d: d["version"], reverse=True)
            return iter(docs[:1])
        return iter([])


class _FakeDB:
    def __init__(self, sample_pairs):
        self._collections = {}
        self._sample_pairs = sample_pairs
        self.aql = _FakeAQL(self)

    def _coll(self, name):
        return self._collections.setdefault(name, _FakeCollection(name))

    def has_collection(self, name):
        return name in self._collections

    def create_collection(self, name, edge=False):
        return self._coll(name)

    def collection(self, name):
        return self._coll(name)


class _StubSimilarityService:
    """Returns canned per-field scores for the sampled pairs."""

    algorithm_name = "jaro_winkler"

    def __init__(self, field_scores_by_pair):
        self._scores = field_scores_by_pair
        self.preserve_missing_calls = []

    def compute_similarities_detailed(
        self, pairs, threshold=0.0, preserve_missing=False
    ):
        self.preserve_missing_calls.append(preserve_missing)
        return [{"field_scores": self._scores[(a, b)]} for a, b in pairs]


def _make(sample_pairs, scores):
    db = _FakeDB(sample_pairs)
    svc = _StubSimilarityService(scores)
    est = ModelParameterEstimator(
        db=db, similarity_service=svc, edge_collection="similarTo",
        field_names=["name", "city"],
    )
    return db, est


def test_config_hash_stable_and_order_independent():
    a = config_hash(["name", "city"], {"name": 0.8, "city": 0.9}, "jaro_winkler")
    b = config_hash(["city", "name"], {"city": 0.9, "name": 0.8}, "jaro_winkler")
    assert a == b


def test_estimate_from_sampled_pairs():
    # 4 high-agreement (match-like) + 4 low-agreement (non-match-like) pairs.
    pairs = [(f"v/m{i}", f"v/n{i}") for i in range(4)] + [(f"v/x{i}", f"v/y{i}") for i in range(4)]
    scores = {}
    for i in range(4):
        scores[(f"m{i}", f"n{i}")] = {"name": 0.95, "city": 0.92}
        scores[(f"x{i}", f"y{i}")] = {"name": 0.10, "city": 0.15}
    # sample pairs come back as vertex-id pairs; estimator extracts keys.
    db, est = _make(pairs, scores)
    res = est.estimate(sample_size=8, max_iterations=100)
    assert res.m["name"] > res.u["name"]
    assert res.n_pairs == 8
    assert est.similarity_service.preserve_missing_calls == [True]


def test_persist_versions_and_loads_latest():
    pairs = [("v/a", "v/b")]
    scores = {("a", "b"): {"name": 0.9, "city": 0.9}}
    db, est = _make(pairs, scores)
    res = est.estimate(sample_size=1, max_iterations=10)

    d1 = est.persist(res, sample_size=1)
    d2 = est.persist(res, sample_size=1)
    assert d1["version"] == 1 and d2["version"] == 2

    latest = est.load_latest()
    assert latest["version"] == 2
    assert "m" in latest and "u" in latest and "lambda" in latest


def _two_configurations():
    """One database holding a model for each of two configurations, the
    other configuration's model trained *later*, as after a config change."""
    pairs = [("v/a", "v/b")]
    scores = {("a", "b"): {"name": 0.9, "city": 0.9}}
    db, est_a = _make(pairs, scores)
    est_b = ModelParameterEstimator(
        db=db, similarity_service=_StubSimilarityService(scores),
        edge_collection="similarTo", field_names=["name"],
    )
    assert est_a.configuration_hash() != est_b.configuration_hash()
    doc_a = est_a.persist(est_a.estimate(sample_size=1, max_iterations=10), sample_size=1)
    doc_b = est_b.persist(est_b.estimate(sample_size=1, max_iterations=10), sample_size=1)
    models = db.collection(est_a.model_collection).docs
    models[doc_a["_key"]]["created_at"] = "2026-01-01T00:00:00+00:00"
    models[doc_b["_key"]]["created_at"] = "2026-06-01T00:00:00+00:00"
    return db, est_a, est_b, scores


def test_load_latest_without_hash_loads_only_its_own_configuration():
    """REQ-MODEL-IDENTITY. Through 3.10.2 a hashless load_latest() returned
    the newest model under any configuration, so this returned est_b's
    one-field model to an estimator scoring two fields."""
    _db, est_a, est_b, _ = _two_configurations()
    assert est_a.load_latest()["config_hash"] == est_a.configuration_hash()
    assert est_b.load_latest()["config_hash"] == est_b.configuration_hash()


def test_load_latest_without_hash_returns_none_and_says_why(caplog):
    db, est_a, est_b, scores = _two_configurations()
    caplog.clear()
    est_c = ModelParameterEstimator(
        db=db, similarity_service=_StubSimilarityService(scores),
        edge_collection="similarTo", field_names=["city"],
    )
    with caplog.at_level("WARNING", logger="entity_resolution.learning.model_parameter_estimator"):
        assert est_c.load_latest() is None
    assert est_a.configuration_hash() in caplog.text
    assert est_b.configuration_hash() in caplog.text


def test_load_latest_with_explicit_hash_loads_that_configuration(caplog):
    _db, est_a, est_b, _ = _two_configurations()
    caplog.clear()
    with caplog.at_level("WARNING"):
        doc = est_a.load_latest(est_b.configuration_hash())
        assert est_a.load_latest("no-such-hash") is None
    assert doc["config_hash"] == est_b.configuration_hash()
    # An explicit hash is the caller's choice; a miss on it is not explained.
    assert not [r for r in caplog.records if r.name.endswith("model_parameter_estimator")]


def test_empty_sample_raises():
    db, est = _make([], {})
    with pytest.raises(ValueError, match="no candidate pairs"):
        est.estimate(sample_size=10)
