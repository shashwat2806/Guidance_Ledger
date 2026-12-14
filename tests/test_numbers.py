from decimal import Decimal

import pytest

from core.extraction.numbers import find_ranges, match_claim_numbers, number_from_dict, number_to_dict, parse_numbers


def only(text):
    tokens = parse_numbers(text)
    assert len(tokens) == 1, tokens
    return tokens[0]


@pytest.mark.parametrize("text, kind, value, decimals", [
    ("revenue of $11.3 billion", "money", Decimal("11300000000"), 1),
    ("revenue of $11.3B", "money", Decimal("11300000000"), 1),
    ("revenue of $11.3b", "money", Decimal("11300000000"), 1),
    ("revenue of $11.3 B", "money", Decimal("11300000000"), 1),
    ("revenue of $11.3bn", "money", Decimal("11300000000"), 1),
    ("a $450 million contribution", "money", Decimal("450000000"), 0),
    ("a $450M contribution", "money", Decimal("450000000"), 0),
    ("a $450m contribution", "money", Decimal("450000000"), 0),
    ("$1.25 trillion in assets", "money", Decimal("1250000000000"), 2),
    ("$1.25T in assets", "money", Decimal("1250000000000"), 2),
    ("$11,345 million of revenue", "money", Decimal("11345000000"), 0),
    ("$1,250,000,000 of revenue", "money", Decimal("1250000000"), 0),
    ("$5 thousand", "money", Decimal("5000"), 0),
    ("revenue grew 11.3%", "percent", Decimal("11.3"), 1),
    ("revenue grew 11 percent", "percent", Decimal("11"), 0),
    ("revenue of 1,250,000,000 dollars", "plain", Decimal("1250000000"), 0),
])
def test_common_financial_formats_are_parsed_and_normalized(text, kind, value, decimals):
    token = only(text)

    assert token.kind == kind
    assert token.value == value
    assert token.decimals == decimals


def test_a_money_amount_with_no_unit_stays_in_dollars():
    assert only("a fee of $450").value == Decimal("450")


def test_years_dates_quarters_and_footnote_markers_are_not_numbers():
    assert parse_numbers("third quarter FY27 ended July 31, 2026 (1) see note (2)") == []


def test_a_single_comma_group_without_a_dollar_sign_is_not_an_amount():
    assert parse_numbers("Total revenues 11,345 10,236") == []


def test_a_plain_figure_inside_a_dollar_amount_is_not_counted_twice():
    assert len(parse_numbers("$1,250,000,000")) == 1


@pytest.mark.parametrize("text, expected", [
    ("down 3%", Decimal("-3")),
    ("a decline of 3%", Decimal("-3")),
    ("revenue fell 3%", Decimal("-3")),
    ("a 3% decrease", Decimal("-3")),
    ("up 3%", Decimal("3")),
    ("growth of 3%", Decimal("3")),
    ("-3%", Decimal("-3")),
    ("\u22123%", Decimal("-3")),
    ("(3)%", Decimal("-3")),
    ("(3%)", Decimal("-3")),
])
def test_direction_words_minus_signs_and_accounting_parentheses_give_negative_values(text, expected):
    assert only(text).value == expected


def test_a_parenthesized_dollar_amount_is_negative():
    token = only("a loss of ($450 million)")

    assert token.value == Decimal("-450000000")
    assert token.parenthesized and token.negative


def test_a_dash_between_two_numbers_is_a_range_separator_not_a_minus_sign():
    low, high = parse_numbers("up 11% - 12% Y/Y")

    assert (low.value, high.value) == (Decimal("11"), Decimal("12"))
    assert not low.negative and not high.negative


def test_a_percentage_without_direction_words_is_positive():
    assert only("11%").value == Decimal("11")


@pytest.mark.parametrize("text", [
    "guidance of $11.42 billion to $11.5 billion",
    "guidance of $11.42 billion - $11.5 billion",
    "guidance of $11.42 billion \u2013 $11.5 billion",
    "guidance of $11.42 billion through $11.5 billion",
    "guidance between $11.42 billion and $11.5 billion",
])
def test_ranges_are_detected_in_every_common_form(text):
    low, high = find_ranges(text, parse_numbers(text))[0]

    assert (low.value, high.value) == (Decimal("11420000000"), Decimal("11500000000"))


def test_a_range_shares_the_unit_stated_once_at_the_end():
    low, high = parse_numbers("guidance of $46.1 - $46.4 billion")

    assert low.value == Decimal("46100000000")
    assert low.decimals == 1 and high.decimals == 1


def test_two_numbers_joined_by_and_without_between_are_not_a_range():
    text = "up 11% Y/Y and 10% in CC"

    assert find_ranges(text, parse_numbers(text)) == []


def test_each_end_of_a_range_keeps_its_own_precision():
    low, high = parse_numbers("$11.42 billion to $11.5 billion")

    assert low.decimals == 2 and high.decimals == 1


@pytest.mark.parametrize("text, qualifier", [
    ("approximately 14% growth", "approximate"),
    ("about $11 billion", "approximate"),
    ("at least $46 billion", "lower_bound"),
    ("more than $11 billion", "lower_bound"),
    ("up to 11%", "upper_bound"),
    ("no more than $12 billion", "upper_bound"),
])
def test_qualifier_words_next_to_a_number_are_recorded(text, qualifier):
    assert parse_numbers(text)[0].qualifier == qualifier


def test_year_over_year_is_not_mistaken_for_an_over_qualifier():
    assert only("year over year growth of 11%").qualifier is None


def test_matching_accepts_a_value_that_appears_in_the_quote():
    match = match_claim_numbers("Revenue of $11.3 billion, up 11% Y/Y", "revenue", 11300000000.0, 11300000000.0)

    assert match.status == "matched"
    assert match.low is match.high
    assert match.low.text == "$11.3 billion"


def test_matching_rejects_a_value_the_model_invented():
    match = match_claim_numbers("Revenue of $11.3 billion", "revenue", 12000000000.0, 12000000000.0)

    assert match.status == "mismatch"
    assert "does not appear" in match.reason


def test_a_scale_error_is_a_mismatch_even_when_the_digits_agree():
    match = match_claim_numbers("Revenue of $11.3 billion", "revenue", 11.3, 11.3)

    assert match.status == "mismatch"


def test_the_correct_amount_is_picked_from_a_quote_with_several():
    quote = "Revenue of $11.3 billion, including $456 million Informatica contribution"

    match = match_claim_numbers(quote, "revenue", 456000000.0, 456000000.0)

    assert match.status == "matched" and match.low.text == "$456 million"


def test_percentages_are_matched_against_percent_figures_only():
    quote = "Revenue of $11.3 billion, up 11% Y/Y"

    assert match_claim_numbers(quote, "revenue_growth", 11.0, 11.0).status == "matched"
    assert match_claim_numbers(quote, "revenue_growth", 11300000000.0, 11300000000.0).status == "mismatch"


def test_a_range_claim_matches_a_range_in_the_quote():
    quote = "Initiates revenue guidance of $11.42 billion to $11.5 billion"

    match = match_claim_numbers(quote, "revenue", 11420000000.0, 11500000000.0)

    assert match.status == "matched"
    assert (match.low.decimals, match.high.decimals) == (2, 1)


def test_a_range_claim_with_one_wrong_bound_is_a_mismatch():
    quote = "Initiates revenue guidance of $11.42 billion to $11.5 billion"

    assert match_claim_numbers(quote, "revenue", 11420000000.0, 11600000000.0).status == "mismatch"


def test_a_shared_unit_range_matches():
    quote = "guidance of $46.1 - $46.4 billion"

    assert match_claim_numbers(quote, "revenue", 46100000000.0, 46400000000.0).status == "matched"


def test_a_sign_error_is_a_mismatch_with_a_specific_reason():
    match = match_claim_numbers("Revenue was down 5% Y/Y", "revenue_growth", 5.0, 5.0)

    assert match.status == "mismatch"
    assert "opposite sign" in match.reason
    assert match_claim_numbers("Revenue was down 5% Y/Y", "revenue_growth", -5.0, -5.0).status == "matched"


def test_a_quote_with_no_amount_cannot_support_a_value():
    match = match_claim_numbers("Revenue grew strongly", "revenue", 1e9, 1e9)

    assert match.status == "no_numbers"


def test_a_floor_only_claim_matches_one_bound():
    match = match_claim_numbers("expects revenue of at least $46 billion", "revenue", 46000000000.0, None)

    assert match.status == "matched"
    assert match.low.qualifier == "lower_bound" and match.high is None


def test_float_representation_noise_does_not_cause_false_mismatches():
    match = match_claim_numbers("up 10.83% Y/Y", "revenue_growth", 10.83, 10.83)

    assert match.status == "matched"


def test_parsed_numbers_survive_a_json_round_trip():
    token = only("approximately $11.30 billion")

    assert number_from_dict(number_to_dict(token)) == token


def test_no_less_than_is_a_lower_bound_and_no_more_than_an_upper_bound():
    assert only("no less than $12 billion").qualifier == "lower_bound"
    assert only("no more than $12 billion").qualifier == "upper_bound"
