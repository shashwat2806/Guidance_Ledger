import pytest

from core.extraction.numbers import match_claim_numbers, parse_numbers
from core.extraction.periods import release_context
from core.extraction.references import classify_reference, resolve_period

Q2_TEXT = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026."
Q4_TEXT = "Salesforce announced fourth quarter and fiscal 2026 results for the period ended January 31, 2026."
Q2 = release_context(Q2_TEXT)
Q4 = release_context(Q4_TEXT)


def decide(quote, metric, value, context=Q2, model=None):
    tokens = parse_numbers(quote)
    match = match_claim_numbers(quote, metric, value, value)
    number = match.low or match.high
    return resolve_period(quote, number, tokens, model, context)


def test_a_current_period_claim_takes_the_release_period():
    decision = decide("Revenue of $11.3 billion, up 11% Y/Y", "revenue", 11.3e9)

    assert (decision.period_end, decision.source, decision.reference) == ("2026-07-31", "release_period", "current")


def test_year_over_year_growth_belongs_to_the_current_period():
    decision = decide("Revenue of $11.3 billion, up 11% Y/Y", "revenue_growth", 11.0)

    assert (decision.period_end, decision.reference) == ("2026-07-31", "current")


def test_the_example_from_the_review_a_prior_year_amount_is_not_a_current_claim():
    quote = "Revenue increased compared to $10.2 billion last year"

    decision = decide(quote, "revenue", 10.2e9)

    assert decision.period_end == "2025-07-31"
    assert decision.reference == "prior_year" and decision.source == "derived_prior_year"


def test_only_the_comparison_figure_is_historical_not_the_headline_figure():
    quote = "Revenue of $11.3 billion, compared to $10.2 billion last year"

    headline = decide(quote, "revenue", 11.3e9)
    comparison = decide(quote, "revenue", 10.2e9)

    assert (headline.period_end, headline.reference) == ("2026-07-31", "current")
    assert (comparison.period_end, comparison.reference) == ("2025-07-31", "prior_year")


@pytest.mark.parametrize("cue", [
    "last year", "a year ago", "in the year-ago quarter", "in the prior-year period", "in the previous year",
])
def test_every_prior_year_phrasing_is_recognised(cue):
    decision = decide(f"Revenue was $10.2 billion {cue}", "revenue", 10.2e9)

    assert decision.period_end == "2025-07-31"


def test_a_year_over_year_comparison_in_a_growth_claim_is_historical_when_the_figure_is_last_years():
    decision = decide("Growth was 9% last year", "revenue_growth", 9.0)

    assert (decision.period_end, decision.reference) == ("2025-07-31", "prior_year")


def test_a_quarter_over_quarter_figure_is_the_prior_quarter():
    decision = decide("Revenue grew from $11.1 billion last quarter", "revenue", 11.1e9)

    assert (decision.period_end, decision.reference, decision.source) == ("2026-04-30", "prior_quarter", "derived_prior_quarter")


def test_sequentially_marks_a_quarter_over_quarter_figure():
    decision = decide("up from $11.1 billion sequentially", "revenue", 11.1e9)

    assert decision.reference == "prior_quarter"


def test_a_comparison_that_names_no_period_is_ambiguous_not_current():
    decision = decide("Revenue rose to $11.3 billion from $10.2 billion", "revenue", 10.2e9)

    assert decision.period_end is None
    assert decision.reference == "prior_unspecified"
    assert "does not say which period" in decision.note


def test_a_fiscal_label_earlier_than_the_releases_is_historical():
    decision = decide("Fiscal 2025 revenue of $37.9 billion", "revenue", 37.9e9, context=Q4)

    assert (decision.period_end, decision.reference) == ("2025-01-31", "prior_year")


def test_a_fiscal_label_two_years_back_moves_two_years():
    decision = decide("FY24 revenue of $34.9 billion", "revenue", 34.9e9, context=Q4)

    assert (decision.period_end, decision.source) == ("2024-01-31", "derived_fiscal_label")


def test_a_fiscal_label_matching_the_release_is_current():
    decision = decide("FY26 revenue of $41.5 billion, up 10% Y/Y", "revenue", 41.5e9, context=Q4)

    assert (decision.period_end, decision.reference) == ("2026-01-31", "current")


def test_a_fiscal_label_later_than_the_release_is_unresolved_for_a_reported_claim():
    decision = decide("FY28 revenue of $50 billion", "revenue", 50e9, context=Q4)

    assert decision.period_end is None


def test_a_quarter_that_is_not_the_releases_quarter_is_not_guessed():
    decision = decide("First quarter revenue of $11.1 billion", "revenue", 11.1e9)

    assert decision.period_end is None and decision.reference == "unresolved"


def test_the_releases_own_quarter_is_current():
    decision = decide("Second quarter revenue of $11.3 billion", "revenue", 11.3e9)

    assert decision.period_end == "2026-07-31"


def test_a_model_period_that_matches_the_release_is_accepted():
    decision = decide("Revenue of $11.3 billion", "revenue", 11.3e9, model="2026-07-31")

    assert decision.period_end == "2026-07-31"


def test_a_model_period_a_day_off_is_treated_as_the_same_period():
    decision = decide("Revenue of $11.3 billion", "revenue", 11.3e9, model="2026-07-30")

    assert decision.period_end == "2026-07-31"


def test_an_uncorroborated_historical_model_period_makes_the_claim_ambiguous_instead_of_being_overwritten():
    decision = decide("Revenue of $11.3 billion", "revenue", 11.3e9, model="2025-07-31")

    assert decision.period_end is None
    assert "ambiguous" in decision.note


def test_a_corroborated_historical_model_period_is_kept():
    decision = decide("Revenue was $10.2 billion last year", "revenue", 10.2e9, model="2025-07-31")

    assert decision.period_end == "2025-07-31"


def test_a_future_model_period_on_a_reported_claim_is_ignored():
    decision = decide("Revenue of $11.3 billion", "revenue", 11.3e9, model="2027-01-31")

    assert decision.period_end == "2026-07-31"


def test_no_readable_release_period_means_no_claim_period():
    decision = decide("Revenue of $11.3 billion", "revenue", 11.3e9, context=release_context("Revenue of $11.3 billion"), model="2026-07-31")

    assert decision.period_end is None
    assert "could not be read" in decision.note


def test_a_claim_with_no_matched_number_cannot_be_placed_in_a_period():
    tokens = parse_numbers("Revenue of $11.3 billion")

    reference = classify_reference("Revenue of $11.3 billion", None, tokens, Q2)

    assert reference.kind == "unresolved"
