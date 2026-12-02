"""Exact, match-only, cosine and Unicode-normalised field scoring (issue #7).

arango-ontoextract treats a URI match as evidence and a URI mismatch as
neutral, compares stored embeddings as one weighted field, and ingests
labels in more than one Unicode form. None of that was expressible: a
mismatch scored 0 with full weight, every value was compared as text, and no
Unicode normalisation ran anywhere, so fullwidth "Ｐｅｒｓｏｎ" scored 0.0
against "Person". (Upper-casing already expanded ligatures such as "ﬁ".)
"""

from __future__ import annotations

import inspect
import uuid

import pytest
from test_wiring_conformance import FakeDatabase

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.learning.fellegi_sunter_scorer import FellegiSunterScorer
from entity_resolution.services.batch_similarity_service import BatchSimilarityService
from entity_resolution.similarity.weighted_field_similarity import WeightedFieldSimilarity


def _wfs(weights, **kw):
    return WeightedFieldSimilarity(field_weights=weights, **kw)


def test_exact_compares_normalised_values():
    exact = _wfs({"uri": 1.0}, field_algorithms={"uri": "exact"})
    assert exact.compute({"uri": "ex:Person"}, {"uri": "EX:PERSON "}) == 1.0
    assert exact.compute({"uri": "ex:Person"}, {"uri": "ex:Persons"}) == 0.0


def test_match_only_counts_a_match_and_drops_a_mismatch():
    weights = {"label": 1.0, "uri": 1.0}
    match_only = _wfs(weights, field_algorithms={"uri": "exact"}, field_policies={"uri": "match_only"})
    label_only = _wfs({"label": 1.0})
    a = {"label": "Person", "uri": "ex:Person"}
    other_uri = {"label": "Persons", "uri": "ex2:Person"}
    same_uri = {"label": "Persons", "uri": "ex:Person"}

    assert match_only.compute(a, other_uri) == label_only.compute(a, other_uri)  # neutral
    assert match_only.compute_detailed(a, other_uri)["field_scores"]["uri"] is None
    assert match_only.compute(a, same_uri) > label_only.compute(a, same_uri)  # evidence
    plain = _wfs(weights, field_algorithms={"uri": "exact"})
    assert plain.compute(a, other_uri) < label_only.compute(a, other_uri)  # without the policy: a 0


def test_match_only_mismatch_is_the_null_level_under_fellegi_sunter():
    docs = [{"_key": "a", "label": "Person", "uri": "ex:Person"},
            {"_key": "b", "label": "Person", "uri": "ex2:Person"}]
    m, u = {"label": 0.9, "uri": 0.95}, {"label": 0.1, "uri": 0.01}
    service = BatchSimilarityService(
        FakeDatabase(results=docs), "C", {"label": 1.0, "uri": 1.0},
        field_algorithms={"uri": "exact"}, field_policies={"uri": "match_only"},
        scoring_method="fellegi_sunter", fs_scorer=FellegiSunterScorer(m=m, u=u))
    without_uri = BatchSimilarityService(
        FakeDatabase(results=docs), "C", {"label": 1.0}, scoring_method="fellegi_sunter",
        fs_scorer=FellegiSunterScorer(m={"label": 0.9}, u={"label": 0.1}))
    ((_, _, score),) = service.compute_similarities([("a", "b")], threshold=0.0)
    ((_, _, baseline),) = without_uri.compute_similarities([("a", "b")], threshold=0.0)
    assert score == pytest.approx(baseline)


@pytest.mark.parametrize("v1, v2, expected", [
    ([1.0, 0.0], [2.0, 0.0], 1.0),
    ([1.0, 0.0], [0.0, 3.0], 0.0),
    ([1.0, 0.0], [-1.0, 0.0], 0.0),  # opposed vectors clamp to 0
    ([1.0, 1.0], [1.0, 0.0], pytest.approx(0.7071, abs=1e-4)),
])
def test_cosine_compares_stored_vectors(v1, v2, expected):
    cos = _wfs({"emb": 1.0}, field_algorithms={"emb": "cosine"})
    assert cos.compute({"emb": v1}, {"emb": v2}) == expected


@pytest.mark.parametrize("v2", [[1.0, 0.0, 0.0], "text", [], [0.0, 0.0], None])
def test_cosine_skips_what_it_cannot_compare(v2):
    cos = _wfs({"emb": 1.0, "label": 1.0}, field_algorithms={"emb": "cosine"})
    detailed = cos.compute_detailed({"emb": [1.0, 0.0], "label": "A"}, {"emb": v2, "label": "A"})
    assert detailed["field_scores"]["emb"] is None and detailed["weighted_score"] == 1.0


def test_cosine_is_per_field_only():
    with pytest.raises(ValueError, match="per-field"):
        _wfs({"emb": 1.0}, algorithm="cosine")


@pytest.mark.parametrize("a, b", [("Ｐｅｒｓｏｎ", "Person"), ("ｶﾀｶﾅ", "カタカナ"), ("Ⅻ", "XII")])
def test_compatibility_forms_compare_equal_by_default(a, b):
    assert _wfs({"x": 1.0}).compute({"x": a}, {"x": b}) == 1.0
    assert _wfs({"x": 1.0}, normalization_config={"unicode": None}).compute({"x": a}, {"x": b}) < 1.0


def test_accent_folding_is_opt_in():
    a, b = {"x": "Café Ångström"}, {"x": "Cafe Angstrom"}
    assert _wfs({"x": 1.0}, field_algorithms={"x": "exact"}).compute(a, b) == 0.0
    assert _wfs({"x": 1.0}, field_algorithms={"x": "exact"},
                normalization_config={"fold_accents": True}).compute(a, b) == 1.0
    per_field = _wfs({"x": 1.0}, field_algorithms={"x": "exact"}, field_transformers={"x": ["fold_accents"]})
    assert per_field.compute(a, b) == 1.0


def test_casefold_handles_what_upper_does_not():
    a, b = {"x": "Straße"}, {"x": "STRASSE"}
    assert _wfs({"x": 1.0}, field_algorithms={"x": "exact"},
                normalization_config={"case": "casefold"}).compute(a, b) == 1.0


def _config(**similarity):
    return ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "C", "blocking": {"strategy": "exact", "fields": ["uri"]},
        "similarity": {"field_weights": {"label": 1.0, "uri": 1.0}, **similarity}}})


def test_options_round_trip_and_reach_the_scorer():
    config = _config(field_algorithms={"uri": "exact", "emb": "cosine"},
                     field_policies={"uri": "match_only"},
                     normalization={"fold_accents": True, "case": "casefold"})
    assert config.validate() == []
    again = ERPipelineConfig.from_dict(config.to_dict())
    assert again.similarity.field_policies == {"uri": "match_only"}
    assert again.similarity.normalization == {"fold_accents": True, "case": "casefold"}

    params = inspect.signature(BatchSimilarityService.__init__).parameters
    assert {"field_policies", "normalization_config"} <= set(params)
    computer = ConfigurableERPipeline(db=FakeDatabase(), config=config).build_similarity_service().similarity_computer
    assert computer.field_policies == {"uri": "match_only"}
    assert computer.normalization_config["fold_accents"] is True
    assert computer.normalization_config["unicode"] == "NFKC"  # defaults kept beside overrides


@pytest.mark.parametrize("similarity, message", [
    ({"field_policies": {"uri": "neutral"}}, "field_policies['uri'] must be one of"),
    ({"normalization": {"unicod": "NFKC"}}, "unknown key 'unicod'"),
    ({"normalization": {"unicode": "NFX"}}, "normalization.unicode must be one of"),
    ({"algorithm": "cosine"}, "similarity.algorithm must be one of"),
    ({"field_algorithms": {"uri": "hamming"}}, "field_algorithms['uri'] must be one of"),
])
def test_options_that_cannot_be_honoured_are_reported(similarity, message):
    errors = _config(**similarity).validate()
    assert any(message in e for e in errors), errors


def test_the_record_fetch_returns_stored_values():
    db = FakeDatabase(results=[])
    BatchSimilarityService(db, "C", {"count": 1.0}).batch_fetch_documents(["a"])
    assert '|| ""' not in db.aql.executed[0]["query"]


@pytest.mark.integration
def test_zero_and_false_are_compared_not_dropped(db_connection):
    """``doc.f || ""`` made 0 and false compare as missing, server-side."""
    name = f"fs_docs_{uuid.uuid4().hex[:8]}"
    coll = db_connection.create_collection(name)
    coll.insert_many([
        {"_key": "a", "count": 0, "active": False, "emb": [1.0, 0.0]},
        {"_key": "b", "count": 0, "active": False, "emb": [1.0, 0.0]},
        {"_key": "c", "count": 7, "active": True, "emb": [1.0, 0.0]},
    ])
    try:
        service = BatchSimilarityService(
            db_connection, name, {"count": 1.0, "active": 1.0, "emb": 1.0},
            field_algorithms={"count": "exact", "active": "exact", "emb": "cosine"})
        scores = {(a, b): s for a, b, s in service.compute_similarities([("a", "b"), ("a", "c")], threshold=0.0)}
        # a-c agree only on emb. Coerced to "", count and active were
        # skipped as missing and the pair scored 1.0 on emb alone.
        assert scores == {("a", "b"): 1.0, ("a", "c"): pytest.approx(1 / 3, abs=1e-4)}
    finally:
        db_connection.delete_collection(name)
