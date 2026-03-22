"""Unit tests for MCP request normalization contracts."""

from __future__ import annotations

import pytest

from entity_resolution.mcp.normalization import (
    normalize_advisor_context,
    normalize_cross_collection_args,
    normalize_find_duplicates_args,
    normalize_resolve_entity_args,
)


def test_normalize_find_duplicates_legacy_only():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name", "city"],
        strategy="bm25",
        confidence_threshold=0.9,
        max_block_size=120,
        store_clusters=False,
    )

    assert req.collection == "companies"
    assert req.fields == ["name", "city"]
    assert req.strategy == "bm25"
    assert req.confidence_threshold == 0.9
    assert req.max_block_size == 120
    assert req.store_clusters is False
    assert req.deprecation_warnings == []


def test_normalize_find_duplicates_options_override_legacy_with_warning():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        strategy="exact",
        confidence_threshold=0.8,
        max_block_size=200,
        options={
            "blocking": {"strategy": "bm25", "max_block_size": 80, "fields": ["name", "postal_code"]},
            "similarity": {"confidence_threshold": 0.91},
            "active_learning": {"enabled": True, "refresh_every": 7},
        },
    )

    assert req.strategy == "bm25"
    assert req.max_block_size == 80
    assert req.fields == ["name", "postal_code"]
    assert req.confidence_threshold == 0.91
    assert req.enable_active_learning is True
    assert req.active_learning_refresh_every == 7
    assert len(req.deprecation_warnings) >= 1


def test_normalize_find_duplicates_stages_from_options():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "stages": [
                {"type": "exact", "fields": ["name", "postal_code"], "min_score": 1.0},
                {"type": "embedding", "fields": ["description"], "min_score": 0.78},
            ],
        },
    )
    assert len(req.stages) == 2
    assert req.stages[0]["type"] == "exact"
    assert req.stages[0]["fields"] == ["name", "postal_code"]
    assert req.stages[1]["type"] == "embedding"


def test_normalize_find_duplicates_gating_options():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "gating": {
                "min_margin": 0.07,
                "mode": "report_only",
                "require_token_overlap": True,
                "token_overlap_bypass_score": 0.93,
                "word_index_stopwords": ["llc", "inc"],
                "token_type_affinity": {
                    "bank": ["financial_institution"],
                    "school": {"allowed_types": ["educational_institution"]},
                },
                "target_type_field": "entity_type",
            }
        },
    )
    assert req.min_margin == 0.07
    assert req.gating_mode == "report_only"
    assert req.require_token_overlap is True
    assert req.token_overlap_bypass_score == 0.93
    assert req.word_index_stopwords == ["llc", "inc"]
    assert req.target_type_field == "entity_type"
    assert req.token_type_affinity["bank"] == ["financial_institution"]
    assert req.token_type_affinity["school"] == ["educational_institution"]


def test_normalize_find_duplicates_aliasing_sources():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "aliasing": {
                "sources": [
                    {"type": "inline", "map": {"co": ["company"], "corp": "corporation"}},
                    {"type": "field", "field": "aliases"},
                    {"type": "acronym", "auto": True, "min_word_len": 3},
                    {"type": "managed_ref", "ref": "entity_aliases_v1"},
                ],
                "managed_refs": {"entity_aliases_v1": {"ibm": ["international", "business", "machines"]}},
            }
        },
    )
    assert len(req.alias_sources) == 4
    assert req.alias_sources[0]["type"] == "inline"
    assert req.alias_sources[0]["map"]["corp"] == ["corporation"]
    assert req.alias_sources[1] == {"type": "field", "field": "aliases"}
    assert req.alias_sources[2]["type"] == "acronym"
    assert req.alias_sources[3] == {"type": "managed_ref", "ref": "entity_aliases_v1"}
    assert req.options.aliasing["managed_refs"]["entity_aliases_v1"]["ibm"] == [
        "international",
        "business",
        "machines",
    ]


def test_normalize_find_duplicates_token_jaccard_similarity_options():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "similarity": {
                "type": "token_jaccard",
                "token_jaccard_fields": ["name", "aliases"],
                "token_jaccard_min_score": 0.62,
            }
        },
    )
    assert req.similarity_type == "token_jaccard"
    assert req.token_jaccard_fields == ["name", "aliases"]
    assert req.token_jaccard_min_score == 0.62


def test_normalize_resolve_entity_options_override():
    req = normalize_resolve_entity_args(
        collection="companies",
        record={"name": "Acme"},
        fields=["name"],
        confidence_threshold=0.75,
        top_k=5,
        options={
            "retrieval": {"fields": ["name", "aliases"], "top_k": 3},
            "similarity": {"confidence_threshold": 0.85},
        },
    )

    assert req.fields == ["name", "aliases"]
    assert req.top_k == 3
    assert req.confidence_threshold == 0.85
    assert len(req.deprecation_warnings) >= 1


def test_normalize_advisor_context_preserves_request_id_and_options():
    ctx = normalize_advisor_context(
        request_id="req-123",
        options={"diagnostics": {"include_warnings": True}},
    )
    assert ctx.request_id == "req-123"
    assert ctx.options.diagnostics["include_warnings"] is True
    assert ctx.deprecation_warnings == []


def test_normalize_options_rejects_non_dict():
    with pytest.raises(ValueError, match="options must be an object/dict"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options="bad",  # type: ignore[arg-type]
        )


def test_normalize_options_rejects_non_dict_blocks():
    with pytest.raises(ValueError, match="options\\.blocking must be an object/dict"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"blocking": ["bad"]},
        )


def test_normalize_find_duplicates_rejects_bad_stage_shape():
    with pytest.raises(ValueError, match="options.stages\\[0\\]\\.type is required"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"stages": [{}]},
        )


def test_normalize_find_duplicates_rejects_non_list_stopwords():
    with pytest.raises(ValueError, match="word_index_stopwords must be an array/list"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"gating": {"word_index_stopwords": "llc"}},
        )


def test_normalize_find_duplicates_rejects_bad_token_type_affinity():
    with pytest.raises(ValueError, match="token_type_affinity values must be lists"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"gating": {"token_type_affinity": {"bank": "financial_institution"}}},
        )


def test_normalize_find_duplicates_rejects_invalid_gating_mode():
    with pytest.raises(ValueError, match="options.gating.mode must be one of"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"gating": {"mode": "strict_only"}},
        )


def test_normalize_find_duplicates_rejects_bad_aliasing_sources_shape():
    with pytest.raises(ValueError, match="options.aliasing.sources must be an array/list"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"aliasing": {"sources": {"type": "inline"}}},
        )


def test_normalize_find_duplicates_rejects_managed_ref_without_ref():
    with pytest.raises(ValueError, match="\\.ref is required for type=managed_ref"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"aliasing": {"sources": [{"type": "managed_ref"}]}},
        )


def test_normalize_find_duplicates_rejects_unknown_alias_source_type():
    with pytest.raises(ValueError, match="must be one of inline, field, acronym, managed_ref"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"aliasing": {"sources": [{"type": "taxonomy"}]}},
        )


def test_normalize_find_duplicates_rejects_non_object_managed_refs():
    with pytest.raises(ValueError, match="options.aliasing.managed_refs must be an object/dict"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"aliasing": {"managed_refs": ["bad"]}},
        )


def test_normalize_find_duplicates_accepts_null_managed_refs():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "aliasing": {
                "sources": [{"type": "managed_ref", "ref": "entity_aliases_v1"}],
                "managed_refs": None,
            }
        },
    )
    assert req.alias_sources == [{"type": "managed_ref", "ref": "entity_aliases_v1"}]
    assert req.options.aliasing["managed_refs"] is None


def test_normalize_find_duplicates_canonicalizes_managed_ref_scalar_values():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "aliasing": {
                "sources": [{"type": "managed_ref", "ref": "entity_aliases_v1"}],
                "managed_refs": {"entity_aliases_v1": {"IBM": "International Business Machines"}},
            }
        },
    )
    assert req.options.aliasing["managed_refs"]["entity_aliases_v1"] == {
        "ibm": ["international business machines"]
    }


def test_normalize_find_duplicates_canonicalizes_managed_ref_list_values():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "aliasing": {
                "sources": [{"type": "managed_ref", "ref": "entity_aliases_v1"}],
                "managed_refs": {
                    "entity_aliases_v1": {
                        "IBM ": [" International ", "", "Business", "  ", "MACHINES"],
                    }
                },
            }
        },
    )
    assert req.options.aliasing["managed_refs"]["entity_aliases_v1"] == {
        "ibm": ["international", "business", "machines"]
    }


def test_normalize_find_duplicates_drops_empty_managed_ref_and_token_keys():
    req = normalize_find_duplicates_args(
        collection="companies",
        fields=["name"],
        options={
            "aliasing": {
                "managed_refs": {
                    " ": {"ibm": ["international"]},
                    "entity_aliases_v1": {
                        "   ": ["ignored"],
                        "IBM": ["International"],
                    },
                }
            }
        },
    )
    assert req.options.aliasing["managed_refs"] == {
        "entity_aliases_v1": {"ibm": ["international"]}
    }


def test_normalize_find_duplicates_rejects_non_object_managed_ref_entry():
    with pytest.raises(ValueError, match="options.aliasing.managed_refs.entity_aliases_v1 must be an object/dict"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"aliasing": {"managed_refs": {"entity_aliases_v1": ["bad"]}}},
        )


def test_normalize_find_duplicates_rejects_non_list_token_jaccard_fields():
    with pytest.raises(ValueError, match="token_jaccard_fields must be an array/list"):
        normalize_find_duplicates_args(
            collection="companies",
            fields=["name"],
            options={"similarity": {"token_jaccard_fields": "name"}},
        )


# ---------------------------------------------------------------------------
# normalize_cross_collection_args
# ---------------------------------------------------------------------------


def test_normalize_cross_collection_positional_fields():
    req = normalize_cross_collection_args(
        source_collection="registrations",
        target_collection="companies",
        source_fields=["company_name", "city"],
        target_fields=["legal_name", "location_city"],
    )

    assert req.source_collection == "registrations"
    assert req.target_collection == "companies"
    assert req.source_fields == {"company_name": "company_name", "city": "city"}
    assert req.target_fields == {"company_name": "legal_name", "city": "location_city"}
    assert req.confidence_threshold == 0.85
    assert req.candidate_limit == 1000
    assert req.batch_size == 100
    assert req.max_runtime_ms == 300000
    assert req.deterministic_tiebreak is True
    assert req.blocking_fields == ["company_name"]
    assert req.edge_collection == "registrations_companies_resolved_edges"
    assert req.deprecation_warnings == []
    assert abs(sum(req.field_weights.values()) - 1.0) < 0.01


def test_normalize_cross_collection_field_mapping_overrides_positional():
    req = normalize_cross_collection_args(
        source_collection="regs",
        target_collection="companies",
        source_fields=["name"],
        target_fields=["legal_name"],
        options={
            "retrieval": {
                "field_mapping": {
                    "company": {"source": "BR_Name", "target": "COMPANY_NAME"},
                    "address": {"source": "ADDRESS", "target": "ADDR_STREET"},
                },
                "candidate_limit": 500,
            },
            "similarity": {"confidence_threshold": 0.92},
            "blocking": {"fields": ["company"], "strategy": "exact"},
            "execution": {"batch_size": 25, "max_runtime_ms": 60000},
            "clustering": {"edge_collection": "custom_edges"},
        },
    )

    assert req.source_fields == {"company": "BR_Name", "address": "ADDRESS"}
    assert req.target_fields == {"company": "COMPANY_NAME", "address": "ADDR_STREET"}
    assert req.confidence_threshold == 0.92
    assert req.candidate_limit == 500
    assert req.batch_size == 25
    assert req.max_runtime_ms == 60000
    assert req.blocking_fields == ["company"]
    assert req.edge_collection == "custom_edges"
    assert len(req.deprecation_warnings) >= 1
    assert any("field_mapping" in w for w in req.deprecation_warnings)


def test_normalize_cross_collection_rejects_length_mismatch():
    with pytest.raises(ValueError, match="same length"):
        normalize_cross_collection_args(
            source_collection="a",
            target_collection="b",
            source_fields=["x"],
            target_fields=["y", "z"],
        )


def test_normalize_cross_collection_rejects_empty_mapping_value():
    with pytest.raises(ValueError, match="non-empty source and target"):
        normalize_cross_collection_args(
            source_collection="a",
            target_collection="b",
            source_fields=[],
            target_fields=[],
            options={
                "retrieval": {
                    "field_mapping": {
                        "name": {"source": "x", "target": ""},
                    }
                }
            },
        )


def test_normalize_cross_collection_filters():
    req = normalize_cross_collection_args(
        source_collection="regs",
        target_collection="companies",
        source_fields=["name"],
        target_fields=["name"],
        options={
            "retrieval": {
                "target_filter": {"status": {"equals": "active"}},
                "source_skip_values": {"name": ["UNKNOWN", "N/A"]},
            }
        },
    )

    assert req.target_filter == {"status": {"equals": "active"}}
    assert req.source_skip_values == {"name": ["UNKNOWN", "N/A"]}
