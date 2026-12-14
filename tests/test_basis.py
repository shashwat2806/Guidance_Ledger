import pytest

from core.extraction.basis import ADJUSTED, GAAP, NON_GAAP, UNKNOWN, explicit_basis, resolve_basis, section_basis, variant_in_release
from core.extraction.numbers import match_claim_numbers


def resolve(quote, metric="revenue", value=11.3e9, release="plain release text", passage=None, start=None):
    match = match_claim_numbers(quote, metric, value, value)
    return resolve_basis(quote, metric, match.low or match.high, release, passage, start)


def test_a_quote_that_says_gaap_is_gaap_and_not_assumed():
    decision = resolve("GAAP revenue of $11.3 billion")

    assert (decision.basis, decision.source, decision.assumed) == (GAAP, "quote", False)


@pytest.mark.parametrize("quote, basis", [
    ("Non-GAAP revenue of $11.3 billion", NON_GAAP),
    ("Revenue of $11.3 billion in constant currency", NON_GAAP),
    ("Organic revenue of $11.3 billion", NON_GAAP),
    ("Revenue excluding Informatica of $11.3 billion", NON_GAAP),
    ("Pro forma revenue of $11.3 billion", NON_GAAP),
    ("Adjusted revenue of $11.3 billion", ADJUSTED),
    ("Adjusted EBITDA of $11.3 billion", ADJUSTED),
    ("Non-GAAP EPS of $11.3 billion", NON_GAAP),
])
def test_explicit_qualifiers_are_classified(quote, basis):
    assert resolve(quote).basis == basis


def test_gaap_and_non_gaap_table_headers_do_not_make_a_quote_non_gaap():
    assert explicit_basis("Full Year FY27 Guidance GAAP Non-GAAP (1) Revenue $46.1 - $46.4 billion") is None


def test_a_real_non_gaap_phrase_beside_table_headers_still_counts():
    assert explicit_basis("GAAP Non-GAAP (1) Non-GAAP revenue of $11.3 billion")[0] == NON_GAAP


def test_a_clean_release_with_no_non_gaap_revenue_makes_an_unqualified_figure_gaap_by_elimination():
    decision = resolve("Revenue of $11.3 billion", release="Revenue of $11.3 billion, up 11% Y/Y. Net income was $1 billion.")

    assert (decision.basis, decision.source, decision.assumed) == (GAAP, "no_non_gaap_variant", True)


def test_basis_is_not_assumed_when_the_release_reports_a_non_gaap_version():
    release = "Revenue of $11.3 billion. Non-GAAP revenue was $11.4 billion."

    decision = resolve("Revenue of $11.3 billion", release=release)

    assert (decision.basis, decision.source, decision.assumed) == (UNKNOWN, "ambiguous", False)
    assert "non-GAAP" in decision.detail


def test_a_constant_currency_variant_makes_unqualified_growth_ambiguous():
    decision = resolve("growth of 11%", "revenue_growth", 11.0, release="Revenue growth of 11%. Growth in constant currency was 10%.")

    assert decision.basis == UNKNOWN


def test_growth_stated_as_year_over_year_is_reported_growth_even_when_cc_exists_elsewhere():
    decision = resolve("up 11% Y/Y and in CC", "revenue_growth", 11.0, release="up 11% Y/Y and in CC. constant currency")

    assert (decision.basis, decision.source) == (GAAP, "number_context")


def test_a_figure_directly_followed_by_cc_is_non_gaap():
    decision = resolve("up 10% in CC", "revenue_growth", 10.0)

    assert (decision.basis, decision.source) == (NON_GAAP, "number_context")


def test_a_gaap_statement_section_label_before_the_claim_gives_gaap():
    passage = "Condensed Consolidated Statements of Operations Total revenues of $11.3 billion"

    decision = resolve("Total revenues of $11.3 billion", release="Non-GAAP revenue exists elsewhere. " + passage, passage=passage, start=passage.index("Total"))

    assert (decision.basis, decision.source) == (GAAP, "section_label")


def test_a_non_gaap_section_label_before_the_claim_gives_non_gaap():
    passage = "Reconciliation Non-GAAP Financial Measures Revenue of $11.3 billion"

    decision = resolve("Revenue of $11.3 billion", passage=passage, start=passage.index("Revenue"))

    assert (decision.basis, decision.source) == (NON_GAAP, "section_label")


def test_the_nearest_section_label_wins_in_a_mixed_basis_release():
    passage = "Non-GAAP Financial Measures ... Consolidated Statements of Operations Revenue of $11.3 billion"

    assert section_basis(passage, passage.index("Revenue"))[0] == GAAP


def test_a_gaap_phrase_inside_a_non_gaap_label_is_not_read_as_a_gaap_section():
    passage = "Non-GAAP results Revenue of $11.3 billion"

    assert section_basis(passage, passage.index("Revenue"))[0] == NON_GAAP


def test_no_section_label_gives_no_section_basis():
    assert section_basis("Revenue of $11.3 billion", 0) is None
    assert section_basis(None, None) is None


def test_variant_detection_finds_the_phrase_for_the_right_metric():
    assert variant_in_release("Organic revenue was up", "revenue") == "Organic revenue"
    assert variant_in_release("growth in constant currency", "revenue") is None
    assert variant_in_release("growth in constant currency", "revenue_growth") is not None
