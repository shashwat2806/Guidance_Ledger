import pytest

from core.extraction.claims import ExtractedClaim, parse_claims, postprocess_claims
from core.verification.checker import check_claim

RELEASE = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "


def fact(start, end, value, **extra):
    base = {"value": value, "start_date": start, "end_date": end, "gaap_basis": "GAAP", "canonical_concept": "revenue"}
    base.update(extra)
    return base


Q2 = fact("2026-05-01", "2026-07-31", 11345000000)
Q2_PRIOR = fact("2025-05-01", "2025-07-31", 10236000000)
FY26 = fact("2025-02-01", "2026-01-31", 41525000000)
FY25 = fact("2024-02-01", "2025-01-31", 37895000000)


def make_claim(quote, metric="revenue", value=None, release_extra="", **overrides):
    import json
    value = value if value is not None else 11.3e9
    item = {"claim_quote": quote, "claim_type": "reported", "metric": metric, "value_low": value, "value_high": value,
            "extraction_confidence": 0.9, "period_end": None}
    item.update(overrides)
    text = RELEASE + release_extra + quote
    return postprocess_claims(parse_claims(json.dumps([item])), text)[0]


def test_a_figure_within_its_stated_rounding_is_supported():
    result = check_claim(make_claim("Revenue of $11.3 billion"), Q2)

    assert result["verdict"] == "supported"
    assert result["accepted_range"] == {"low": 11250000000.0, "high": 11350000000.0}
    assert result["stated_precision"] == "to the nearest $0.1 billion"


def test_the_example_from_the_review_11_55_billion_against_11_345_billion_is_contradicted():
    result = check_claim(make_claim("Revenue of $11.55 billion", value=11.55e9), Q2)

    assert result["verdict"] == "contradicted"
    assert result["difference"] == pytest.approx(0.0181, abs=1e-4)


def test_the_flat_two_percent_band_no_longer_decides_anything():
    result = check_claim(make_claim("Revenue of $11.5 billion", value=11.5e9), Q2)

    assert result["verdict"] == "contradicted"


def test_both_edges_of_the_rounding_interval_are_supported_and_just_beyond_is_not():
    claim = make_claim("Revenue of $11.3 billion")

    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 11250000000))["verdict"] == "supported"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 11350000000))["verdict"] == "supported"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 11350000001))["verdict"] == "contradicted"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 11249999999))["verdict"] == "contradicted"


def test_more_stated_digits_demand_a_closer_match():
    claim = make_claim("Revenue of $11.30 billion", value=11.3e9)

    assert check_claim(claim, Q2)["verdict"] == "contradicted"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 11304000000))["verdict"] == "supported"


def test_growth_within_its_stated_rounding_is_supported():
    result = check_claim(make_claim("up 11% Y/Y", "revenue_growth", 11.0), Q2, Q2_PRIOR)

    assert result["verdict"] == "supported"
    assert result["actual_value"] == pytest.approx(10.834, abs=0.001)
    assert result["difference"] == pytest.approx(0.1657, abs=1e-3)


def test_eleven_percent_does_not_accept_ten_or_twelve_percent_growth():
    claim = make_claim("up 11% Y/Y", "revenue_growth", 11.0)

    twelve = check_claim(claim, fact("2026-05-01", "2026-07-31", 11424000000), Q2_PRIOR)
    ten = check_claim(claim, fact("2026-05-01", "2026-07-31", 11259600000), Q2_PRIOR)

    assert twelve["verdict"] == "contradicted"
    assert ten["verdict"] == "contradicted"


def test_a_one_decimal_percentage_is_held_to_one_decimal():
    claim = make_claim("up 10.8% Y/Y", "revenue_growth", 10.8)

    assert check_claim(claim, Q2, Q2_PRIOR)["verdict"] == "supported"
    assert check_claim(make_claim("up 11.5% Y/Y", "revenue_growth", 11.5), Q2, Q2_PRIOR)["verdict"] == "contradicted"


def test_annual_growth_is_verified_when_the_sec_tags_both_years_alike():
    claim = make_claim("FY26 up 10% Y/Y", "revenue_growth", 10.0)

    result = check_claim(claim, {**FY26, "fiscal_year": 2025}, {**FY25, "fiscal_year": 2025})

    assert result["verdict"] == "supported"


def test_a_prior_year_that_is_not_a_year_earlier_abstains():
    fy24 = fact("2023-02-01", "2024-01-31", 34857000000)

    result = check_claim(make_claim("up 10% Y/Y", "revenue_growth", 10.0), FY26, fy24)

    assert result["abstention_reason"] == "prior-year fact is not from a comparable year-earlier period"


def test_a_prior_period_of_a_different_length_abstains():
    quarter = fact("2024-11-01", "2025-01-31", 9993000000)

    result = check_claim(make_claim("up 10% Y/Y", "revenue_growth", 10.0), FY26, quarter)

    assert result["abstention_reason"] == "current and prior-year facts cover different period lengths"


def test_growth_without_a_prior_fact_abstains():
    result = check_claim(make_claim("up 11% Y/Y", "revenue_growth", 11.0), Q2, None)

    assert result["verdict"] == "insufficient_evidence"
    assert "no prior-year figure" in result["abstention_reason"]


def test_a_zero_prior_year_figure_abstains():
    zero = fact("2025-05-01", "2025-07-31", 0)

    result = check_claim(make_claim("up 11% Y/Y", "revenue_growth", 11.0), Q2, zero)

    assert "zero" in result["abstention_reason"]


def test_a_claim_whose_value_is_not_in_its_quote_abstains():
    claim = make_claim("Revenue of $11.3 billion", value=12e9)

    result = check_claim(claim, Q2)

    assert result["verdict"] == "insufficient_evidence"
    assert "could not be confirmed in the quote" in result["abstention_reason"]


def test_a_claim_that_was_never_number_checked_abstains():
    claim = ExtractedClaim(claim_quote="Revenue of $11.3 billion", metric="revenue", value_low=11.3e9, value_high=11.3e9, extraction_confidence=0.9)

    assert check_claim(claim, Q2)["verdict"] == "insufficient_evidence"


@pytest.mark.parametrize("quote", ["Non-GAAP revenue of $11.3 billion", "Adjusted revenue of $11.3 billion", "Organic revenue of $11.3 billion"])
def test_a_non_gaap_claim_is_never_compared_with_a_gaap_figure(quote):
    result = check_claim(make_claim(quote), Q2)

    assert result["verdict"] == "insufficient_evidence"
    assert "GAAP" in result["abstention_reason"]


def test_a_match_is_still_supported_when_the_basis_is_unknown():
    claim = make_claim("Revenue of $11.3 billion", release_extra="Non-GAAP revenue was $11.4 billion. ")

    assert claim.comparison_basis == "unknown"
    assert check_claim(claim, Q2)["verdict"] == "supported"


def test_a_mismatch_is_not_a_contradiction_when_the_basis_is_unknown():
    claim = make_claim("Revenue of $11.9 billion", value=11.9e9, release_extra="Non-GAAP revenue was $11.4 billion. ")

    result = check_claim(claim, Q2)

    assert result["verdict"] == "insufficient_evidence"
    assert "basis is unknown" in result["abstention_reason"]
    assert result["difference"] is not None


def test_a_non_gaap_filed_fact_is_refused():
    result = check_claim(make_claim("Revenue of $11.3 billion"), {**Q2, "gaap_basis": "unknown"})

    assert "not a GAAP figure" in result["abstention_reason"]


def test_a_floor_claim_is_supported_when_the_filed_figure_is_above_it():
    claim = make_claim("Revenue of at least $11 billion", value=11e9)

    assert check_claim(claim, Q2)["verdict"] == "supported"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 10900000000))["verdict"] == "contradicted"


def test_a_ceiling_claim_is_supported_when_the_filed_figure_is_below_it():
    claim = make_claim("Revenue of up to $12 billion", value=12e9)

    assert check_claim(claim, Q2)["verdict"] == "supported"
    assert check_claim(claim, fact("2026-05-01", "2026-07-31", 12100000000))["verdict"] == "contradicted"


def test_a_zero_filed_figure_makes_any_claim_contradicted_with_no_relative_gap():
    result = check_claim(make_claim("Revenue of $11.3 billion"), fact("2026-05-01", "2026-07-31", 0))

    assert result["verdict"] == "contradicted"
    assert result["difference"] is None
