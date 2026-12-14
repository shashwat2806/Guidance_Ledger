from decimal import Decimal

import pytest

from core.extraction.numbers import parse_numbers
from core.verification.precision import Interval, claim_interval, precision_text


def interval_for(text):
    tokens = parse_numbers(text)
    return claim_interval(tokens[0], tokens[-1])


def test_a_billion_stated_to_one_decimal_covers_half_a_tenth_either_side():
    interval = interval_for("$11.3 billion")

    assert (interval.low, interval.high) == (Decimal("11250000000"), Decimal("11350000000"))


def test_more_stated_digits_mean_a_narrower_range():
    interval = interval_for("$11.30 billion")

    assert (interval.low, interval.high) == (Decimal("11295000000"), Decimal("11305000000"))


def test_a_whole_percentage_covers_half_a_point_either_side():
    interval = interval_for("up 11%")

    assert (interval.low, interval.high) == (Decimal("10.5"), Decimal("11.5"))


def test_a_percentage_with_a_decimal_is_tighter():
    interval = interval_for("up 10.8%")

    assert (interval.low, interval.high) == (Decimal("10.75"), Decimal("10.85"))


def test_the_boundaries_themselves_are_inside():
    interval = interval_for("$11.3 billion")

    assert interval.contains(Decimal("11250000000"))
    assert interval.contains(Decimal("11350000000"))


def test_just_outside_the_boundaries_is_not_inside():
    interval = interval_for("$11.3 billion")

    assert not interval.contains(Decimal("11249999999"))
    assert not interval.contains(Decimal("11350000001"))


def test_the_example_from_the_review_is_no_longer_accepted():
    claimed = interval_for("$11.55 billion")

    assert not claimed.contains(Decimal("11345000000"))


def test_eleven_percent_does_not_accept_ten_or_twelve():
    interval = interval_for("up 11%")

    assert not interval.contains(Decimal("10"))
    assert not interval.contains(Decimal("12"))
    assert interval.contains(Decimal("10.83"))


def test_a_range_uses_each_ends_own_precision():
    interval = interval_for("$11.42 billion to $11.5 billion")

    assert interval.low == Decimal("11415000000")
    assert interval.high == Decimal("11550000000")


def test_a_lower_bound_qualifier_gives_an_open_ended_range():
    interval = interval_for("at least $46 billion")

    assert interval.low == Decimal("46000000000") and interval.high is None
    assert interval.contains(Decimal("50000000000"))
    assert not interval.contains(Decimal("45999999999"))


def test_an_upper_bound_qualifier_gives_a_range_open_below():
    interval = interval_for("up to 11%")

    assert interval.low is None and interval.high == Decimal("11")


def test_approximately_does_not_widen_the_stated_precision():
    assert interval_for("approximately 14%") == interval_for("14%")


def test_a_single_given_bound_is_open_ended():
    token = parse_numbers("$46 billion")[0]

    assert claim_interval(token, None) == Interval(Decimal("46000000000"), None)
    assert claim_interval(None, token) == Interval(None, Decimal("46000000000"))


def test_no_numbers_at_all_is_an_error():
    with pytest.raises(ValueError):
        claim_interval(None, None)


def test_the_gap_outside_a_range_is_measured_to_the_nearest_edge():
    interval = interval_for("$11.3 billion")

    assert interval.gap(Decimal("11400000000")) == Decimal("50000000")
    assert interval.gap(Decimal("11300000000")) == Decimal(0)


@pytest.mark.parametrize("text, expected", [
    ("$11.3 billion", "to the nearest $0.1 billion"),
    ("$11.30 billion", "to the nearest $0.01 billion"),
    ("$450 million", "to the nearest $1 million"),
    ("11%", "to the nearest 1%"),
    ("10.8%", "to the nearest 0.1%"),
])
def test_the_stated_precision_is_described_in_words(text, expected):
    assert precision_text(parse_numbers(text)[0]) == expected


def test_a_single_figure_stored_as_two_equal_copies_is_still_a_single_figure():
    from core.extraction.numbers import number_from_dict, number_to_dict

    token = parse_numbers("at least $46 billion")[0]
    low = number_from_dict(number_to_dict(token))
    high = number_from_dict(number_to_dict(token))

    assert low is not high
    assert claim_interval(low, high) == Interval(Decimal("46000000000"), None)
