import pytest

from core.extraction.claims import ExtractedClaim, with_source_span
from core.verification.evidence import build_evidence_card
from core.verification.matching import match_facts
from core.verification.verifier import verify_claim


def make_fact(start, end, value, fiscal_year, accession, filed, period="FY", form="10-K"):
    return {
        "raw_tag": "RevenueFromContractWithCustomerExcludingAssessedTax",
        "canonical_concept": "revenue",
        "value": value,
        "unit": "USD",
        "fiscal_year": fiscal_year,
        "fiscal_period": period,
        "start_date": start,
        "end_date": end,
        "form": form,
        "accession_number": accession,
        "filed_date": filed,
        "gaap_basis": "GAAP",
    }


FY26 = make_fact("2025-02-01", "2026-01-31", 41525000000, 2025, "0001108524-26-000060", "2026-03-02")
FY25 = make_fact("2024-02-01", "2025-01-31", 37895000000, 2025, "0001108524-25-000006", "2025-03-05")
FY24 = make_fact("2023-02-01", "2024-01-31", 34857000000, 2024, "0001108524-24-000005", "2024-03-06")

QUOTE = "FY26 revenue of $41.5 billion, up 10% Y/Y"
TEXT = "Salesforce announced fourth quarter results. " + QUOTE + " and more text follows."
SOURCE = {"document_url": "https://example.com/q4.htm", "accession_number": "0001108524-26-000056"}


def growth_claim():
    claim = ExtractedClaim(
        claim_quote=QUOTE, claim_type="reported", metric="revenue_growth", value_low=10.0, value_high=10.0,
        comparison_basis="GAAP", basis_assumed=True, period_end="2026-01-31", period_from_release=True,
        extraction_confidence=0.9,
    )
    return with_source_span(claim, TEXT)


def test_annual_growth_is_checked_even_when_the_sec_gives_both_years_the_same_fiscal_year_tag():
    claim = growth_claim()
    fact, prior = match_facts(claim, [FY26, FY25, FY24])

    card = build_evidence_card(claim, TEXT, SOURCE, fact, prior_fact=prior)

    assert card["verdict"] == "supported"
    assert card["abstention_reason"] is None
    assert card["difference"] == pytest.approx(0.4209, abs=0.01)
    assert card["filed_fact"]["accession_number"] == "0001108524-26-000060"
    assert card["prior_fact"]["accession_number"] == "0001108524-25-000006"


def test_a_prior_year_that_is_not_a_year_earlier_is_still_refused():
    result = verify_claim(growth_claim(), FY26, prior_fact=FY24)

    assert result["verdict"] == "insufficient_evidence"
    assert result["abstention_reason"] == "prior-year fact is not from a comparable year-earlier period"


def test_a_prior_period_of_a_different_length_is_still_refused():
    quarter = make_fact("2024-11-01", "2025-01-31", 9993000000, 2025, "0001108524-25-000006", "2025-03-05", period="Q4")

    result = verify_claim(growth_claim(), FY26, prior_fact=quarter)

    assert result["verdict"] == "insufficient_evidence"
    assert result["abstention_reason"] == "current and prior-year facts cover different period lengths"
