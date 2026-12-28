"""Field profiling with the column-fingerprints library.

The profiler asks the library first, with the field's name, and maps what it
recognises (IBAN, payment card, ISO country code, ZIP...) to a profile type.
These tests pin the mapping, the cases the regex profiler got wrong, and that
the emitted comparator really compares the values a standard writes two ways.
"""

from __future__ import annotations

import column_fingerprints
import pytest
from test_wiring_conformance import FakeDatabase

from entity_resolution.learning.field_profiler import (
    _TYPE_WEIGHT,
    FINGERPRINT_TYPES,
    TYPE_DEFAULTS,
    FieldProfiler,
    classify_values,
)
from entity_resolution.similarity.weighted_field_similarity import WeightedFieldSimilarity

# Standard test card numbers (all Luhn-valid), written with spaces.
_CARDS = [
    "4111 1111 1111 1111", "5555 5555 5555 4444", "4012 8888 8888 1881",
    "6011 1111 1111 1117", "5105 1051 0510 5100",
] * 3
_IBANS = ["GB82 WEST 1234 5698 7654 32", "DE89 3704 0044 0532 0130 00", "FR14 2004 1010 0505 0001 3M02 606"] * 3
_COUNTRIES = ["US", "GB", "DE", "FR", "JP", "CA", "BR", "IN", "MX", "NL"] * 2
_ZIPS = ["02134", "10001", "94105", "60614", "73301", "33101"] * 3
_LIBRARY = tuple(int(part) for part in column_fingerprints.__version__.split(".")[:2])


def test_every_library_type_has_a_profile_type():
    library = {spec.spec_id for spec in column_fingerprints.UNIVERSAL_SPECS}
    assert library <= set(FINGERPRINT_TYPES)
    if _LIBRARY >= (0, 8):  # Earlier versions lack the last few types.
        assert set(FINGERPRINT_TYPES) == library


def test_every_mapped_type_has_a_comparator_weight_and_valid_transformers():
    for ftype in set(FINGERPRINT_TYPES.values()):
        assert ftype in TYPE_DEFAULTS, ftype
        assert ftype in _TYPE_WEIGHT, ftype
        for name in TYPE_DEFAULTS[ftype]["transformers"]:
            assert name in WeightedFieldSimilarity.VALID_TRANSFORMERS, (ftype, name)


def test_spaced_card_numbers_are_identifiers_not_phones():
    # The phone pattern accepts any run of 7+ digits with spaces, so a card
    # column was typed "phone" and compared on digits with phone priors.
    result = classify_values(_CARDS, field_name="ref")
    assert result["type"] == "standard_id"
    assert result["fingerprint"]["id"] == "payment_card"
    assert result["fingerprint"]["pii_level"] == "critical"


def test_country_codes_are_codes_not_short_strings():
    # Two-letter codes were "short_string": case-sensitive ("US" and "us"
    # scored 0) and seeded at weight 0.5, as strong as a name.
    result = classify_values(_COUNTRIES, field_name="country")
    assert result["type"] == "code"
    assert result["fingerprint"]["id"] == "iso_country_alpha2"


def test_header_decides_digit_codes():
    zips = classify_values(_ZIPS, field_name="zip")
    assert zips["type"] == "postal_code"
    assert zips["fingerprint"]["header_matched"] is True
    # Five digits under a header that says nothing are left to the regex. A
    # leading zero does not make them ZIP codes: zero-padded ids have one too.
    plain = [z for z in _ZIPS if not z.startswith("0")]
    assert classify_values(plain, field_name="zip")["type"] == "postal_code"
    quantities = classify_values(plain, field_name="qty")
    assert quantities["fingerprint"] is None
    assert quantities["type"] == "numeric"
    padded = classify_values(_ZIPS, field_name="qty")
    # column-fingerprints before 0.4 took the leading zero as evidence.
    expected = "numeric" if _LIBRARY >= (0, 4) else "postal_code"
    assert padded["type"] == expected


def test_unrecognised_fields_keep_their_regex_type_and_no_fingerprint():
    names = classify_values(["John Smith", "Jane Doe", "Bob Martinez"] * 5, field_name="name")
    assert names["type"] == "person_name"
    assert names["fingerprint"] is None
    assert classify_values([None, ""])["fingerprint"] is None
    assert classify_values([[0.1, 0.2, 0.3]] * 5)["fingerprint"] is None


def test_recognised_standard_types_keep_their_existing_profile_type():
    emails = [f"user{i}@example.com" for i in range(20)]
    assert classify_values(emails, field_name="email")["type"] == "email"
    dates = ["2024-01-01", "2023-12-31", "2020-06-15"] * 5
    assert classify_values(dates, field_name="created")["type"] == "date"


@pytest.mark.skipif(_LIBRARY < (0, 5), reason="needs column-fingerprints 0.5")
@pytest.mark.parametrize(
    ("field", "values", "spec_id", "ftype"),
    [
        ("hired", ["12/31/2020", "1/15/2021", "2/20/2021"], "mdy_date", "date"),
        # The phone pattern accepts any run of 7+ digits with dots or hyphens.
        ("hired", ["31.12.2020", "15.10.2020", "20.11.2021"], "dmy_date", "date"),
        ("hired", ["31-12-2020", "15-10-2020", "20-11-2021"], "dmy_date", "date"),
        ("start_time", ["09:41", "10:15", "18:20"], "iso_time", "date"),
        ("year", ["1999", "2001", "1987"], "year", "numeric"),
        ("lat", ["37.65", "38.123", "12.5"], "latitude", "numeric"),
        ("lng", ["-122.1", "-121.23", "101.5"], "longitude", "numeric"),
    ],
)
def test_dates_times_years_and_positions(field, values, spec_id, ftype):
    result = classify_values(values * 5, field_name=field)
    assert result["fingerprint"]["id"] == spec_id
    assert result["type"] == ftype


@pytest.mark.skipif(_LIBRARY < (0, 6), reason="needs column-fingerprints 0.6")
@pytest.mark.parametrize(
    ("values", "spec_id"),
    [
        (["12/31/20", "1/15/21", "2/20/21"], "mdy_short_date"),
        (["31.12.99", "15.10.98", "20.11.97"], "dmy_short_date"),
        (["2020/12/31", "2020/10/15", "2021/11/20"], "ymd_date"),
        (["12/31/2020 14:30", "1/15/2021 9:05", "2/20/2021 23:59"], "mdy_timestamp"),
        (["31.12.2020 14:30", "15.10.2020 09:05", "20.11.2021 23:59"], "dmy_timestamp"),
        (["2020/12/31 14:30", "2020/10/15 09:05", "2021/11/20 23:59"], "ymd_timestamp"),
        (["12/31/20 2:30 PM", "1/15/21 9:05 AM", "2/20/21 11:59 PM"], "mdy_short_timestamp"),
        (["31/12/99 14:30", "15/10/98 09:05", "20/11/97 23:59"], "dmy_short_timestamp"),
        (["2020-12-31 14:30", "2020-10-15 09:05", "2021-11-20 23:59"], "iso_timestamp"),
    ],
)
def test_short_years_year_first_and_times_after_dates(values, spec_id):
    result = classify_values(values * 5, field_name="created_date")
    assert result["fingerprint"]["id"] == spec_id
    assert result["type"] == "date"


@pytest.mark.skipif(_LIBRARY < (0, 7), reason="needs column-fingerprints 0.7")
@pytest.mark.parametrize(
    ("values", "spec_id"),
    [
        # Three or more words with a digit in them used to look like an address.
        (["August 14, 2020", "May 1, 2021"], "mdy_text_date"),
        (["14 August 2020", "1 May 2021"], "dmy_text_date"),
        (["14-Aug-20", "01-MAY-21"], "dmy_short_text_date"),
        (["Aug 14, 2020 2:30 PM", "May 1, 2021 9:05 AM"], "mdy_text_timestamp"),
        (["14 Aug 2020 14:30", "1 May 2021 09:05"], "dmy_text_timestamp"),
        (["14-Aug-20 14:30", "01-MAY-21 09:05"], "dmy_short_text_timestamp"),
        (["Fri, 14 Aug 2020 14:30:00 GMT", "Sat, 01 May 2021 09:05:00 GMT"], "rfc5322_timestamp"),
        (["Fri Aug 14 14:30:00 2020", "Sat May  1 09:05:00 2021"], "ctime_timestamp"),
    ],
)
def test_dates_with_month_names(values, spec_id):
    result = classify_values(values * 5, field_name="created_date")
    assert result["fingerprint"]["id"] == spec_id
    assert result["type"] == "date"


@pytest.mark.skipif(_LIBRARY < (0, 8), reason="needs column-fingerprints 0.8")
@pytest.mark.parametrize(
    ("field", "values", "spec_id"),
    [
        # Runs of 8 and 14 digits used to look like phone numbers.
        ("hired", ["20201231", "20210115", "20210220"], "compact_date"),
        ("updated_at", ["20201231143000", "20210115090500"], "compact_timestamp"),
        ("x", ["20201231T143000Z", "20210115T090500Z"], "compact_timestamp"),
        ("x", ["20201231 14:30", "20210115 09:05"], "compact_timestamp"),
    ],
)
def test_dates_without_separators(field, values, spec_id):
    result = classify_values(values * 5, field_name=field)
    assert result["fingerprint"]["id"] == spec_id
    assert result["type"] == "date"


def test_eight_digits_that_are_not_dates_are_not_typed_as_dates():
    result = classify_values(["55512345", "20209999", "87654321"] * 5, field_name="hired")
    assert result["type"] != "date"


def test_profile_reports_the_fingerprint_per_field():
    docs = [
        {"_key": str(i), "card": c, "country": k, "name": n}
        for i, (c, k, n) in enumerate(zip(_CARDS, _COUNTRIES, ["John Smith", "Jane Doe", "Bob Martinez"] * 5))
    ]
    profile = FieldProfiler(db=FakeDatabase(results=docs), collection="people").profile()
    fields = profile["fields"]
    assert fields["card"]["fingerprint"]["label"] == "Payment Card Number (PAN)"
    assert fields["country"]["type"] == "code"
    assert fields["name"]["fingerprint"] is None
    assert "_key" not in fields


def test_emitted_identifier_comparator_ignores_separators():
    """An IBAN written with and without spaces must agree; two IBANs must not."""
    from entity_resolution.config.er_config import ERPipelineConfig
    from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline

    docs = [{"_key": str(i), "iban": v} for i, v in enumerate(_IBANS)]
    profiler = FieldProfiler(db=FakeDatabase(results=docs), collection="accounts")
    emitted = profiler.emit_similarity_config(profiler.profile())
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "accounts",
        "blocking": {"strategy": "exact", "fields": ["iban"]},
        **emitted,
    }})
    assert config.validate() == []

    computer = ConfigurableERPipeline(db=None, config=config).build_similarity_service().similarity_computer
    same = computer.compute_detailed({"iban": "GB82 WEST 1234 5698 7654 32"}, {"iban": "gb82west12345698765432"})
    other = computer.compute_detailed({"iban": "GB82 WEST 1234 5698 7654 32"}, {"iban": "DE89 3704 0044 0532 0130 00"})
    assert same["field_scores"]["iban"] == pytest.approx(1.0)
    assert other["field_scores"]["iban"] < 1.0


def test_emitted_code_comparator_ignores_case():
    """Country codes in different case agree; different countries do not."""
    from entity_resolution.config.er_config import ERPipelineConfig
    from entity_resolution.core.configurable_pipeline import ConfigurableERPipeline

    docs = [{"_key": str(i), "country": v} for i, v in enumerate(_COUNTRIES)]
    profiler = FieldProfiler(db=FakeDatabase(results=docs), collection="firms")
    emitted = profiler.emit_similarity_config(profiler.profile())
    config = ERPipelineConfig.from_dict({"entity_resolution": {
        "collection_name": "firms",
        "blocking": {"strategy": "exact", "fields": ["country"]},
        **emitted,
    }})
    computer = ConfigurableERPipeline(db=None, config=config).build_similarity_service().similarity_computer
    assert computer.compute_detailed({"country": "US"}, {"country": "us"})["field_scores"]["country"] == pytest.approx(1.0)
    assert computer.compute_detailed({"country": "US"}, {"country": "GB"})["field_scores"]["country"] < 1.0
