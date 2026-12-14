import pytest

from core.extraction.periods import release_context, release_period_end

Q2 = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. " + "x " * 20
Q4 = "Salesforce announced fourth quarter and fiscal 2026 results for the period ended January 31, 2026."


def test_the_period_end_is_read_from_the_opening_paragraph():
    assert release_period_end(Q2) == "2026-07-31"


def test_other_date_formats_around_the_word_ended_are_read():
    assert release_period_end("results for the quarter ended March 31 2026") == "2026-03-31"
    assert release_period_end("results for the year ended December 31, 2025") == "2025-12-31"


def test_a_date_after_the_opening_is_ignored():
    assert release_period_end("x" * 3100 + " ended July 31, 2026") is None


def test_an_impossible_date_is_rejected():
    assert release_period_end("for the quarter ended February 30, 2026") is None


def test_no_ended_date_means_no_period():
    assert release_period_end("Revenue of $11.3 billion") is None


def test_the_release_context_reads_the_quarter_and_fiscal_year():
    context = release_context(Q2)

    assert (context.period_end, context.fiscal_label, context.quarter) == ("2026-07-31", 2027, 2)


def test_a_fourth_quarter_release_is_recognised():
    context = release_context(Q4)

    assert (context.period_end, context.fiscal_label, context.quarter) == ("2026-01-31", 2026, 4)


def test_a_short_fiscal_label_is_expanded():
    assert release_context("first quarter FY27 results for the quarter ended April 30, 2026").fiscal_label == 2027


def test_an_explicit_period_end_overrides_the_text():
    assert release_context(Q2, period_end="2026-01-31").period_end == "2026-01-31"


def test_a_release_with_nothing_readable_has_an_empty_context():
    context = release_context("Revenue of $11.3 billion")

    assert (context.period_end, context.fiscal_label, context.quarter) == (None, None, None)


@pytest.mark.parametrize("opening", ["", "   "])
def test_empty_text_has_an_empty_context(opening):
    assert release_context(opening).period_end is None
