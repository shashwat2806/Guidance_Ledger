import logging
from datetime import date
from decimal import Decimal

from core.extraction.numbers import number_from_dict
from core.verification.precision import claim_interval, precision_text

logger = logging.getLogger(__name__)

PERIOD_LENGTH_SLACK_DAYS = 7
YEAR_GAP_DAYS = (350, 380)
NON_COMPARABLE_BASES = ("non-GAAP", "adjusted")


def check_claim(claim, fact, prior_fact=None):
    low, high, problem = _stated_numbers(claim)
    if problem:
        return _abstain(problem)

    basis = claim.comparison_basis or "unknown"
    if basis in NON_COMPARABLE_BASES:
        return _abstain(f"claim is on a {basis} basis; the filings hold only GAAP revenue, so no comparison is made")
    if fact.get("gaap_basis", "GAAP") != "GAAP":
        return _abstain("the filed figure is not a GAAP figure, so it cannot be compared with this claim")

    if claim.metric == "revenue":
        actual = Decimal(str(fact["value"]))
    else:
        outcome = _growth(fact, prior_fact)
        if isinstance(outcome, str):
            return _abstain(outcome)
        actual = outcome

    interval = claim_interval(low, high)
    result = {
        "difference": _difference(claim.metric, low, high, actual),
        "accepted_range": {
            "low": None if interval.low is None else float(interval.low),
            "high": None if interval.high is None else float(interval.high),
        },
        "stated_precision": precision_text(low or high),
        "actual_value": float(actual),
    }
    if interval.contains(actual):
        return {"verdict": "supported", "abstention_reason": None, **result}

    if basis == "unknown":
        return {
            "verdict": "insufficient_evidence",
            "abstention_reason": "the figures differ, but the claim's basis is unknown, so a contradiction cannot be established",
            **result,
        }
    return {"verdict": "contradicted", "abstention_reason": None, **result}


def _stated_numbers(claim):
    if getattr(claim, "numbers_verified", None) is not True:
        detail = getattr(claim, "number_check", None) or "the numbers in the quote were not checked"
        return None, None, f"the claimed value could not be confirmed in the quote: {detail}"
    evidence = claim.number_evidence or {}
    low = number_from_dict(evidence["low"]) if evidence.get("low") else None
    high = number_from_dict(evidence["high"]) if evidence.get("high") else None
    if low is None and high is None:
        return None, None, "the claimed value could not be confirmed in the quote: no parsed number is stored"
    return low, high, None


def _growth(fact, prior_fact):
    if prior_fact is None:
        return "no prior-year figure is available to compute growth"
    reason = _not_comparable(fact, prior_fact)
    if reason:
        return reason
    prior = Decimal(str(prior_fact["value"]))
    if prior == 0:
        return "the prior-year figure is zero, so growth cannot be computed"
    return (Decimal(str(fact["value"])) - prior) / prior * 100


def _not_comparable(fact, prior_fact):
    current_start, current_end = _date(fact.get("start_date")), _date(fact.get("end_date"))
    prior_start, prior_end = _date(prior_fact.get("start_date")), _date(prior_fact.get("end_date"))
    if not all((current_start, current_end, prior_start, prior_end)):
        return "current and prior-year fact periods are required for growth comparison"
    if prior_end >= current_start:
        return "prior-year fact does not precede the current fact period"
    if abs((current_end - current_start).days - (prior_end - prior_start).days) > PERIOD_LENGTH_SLACK_DAYS:
        return "current and prior-year facts cover different period lengths"
    if not YEAR_GAP_DAYS[0] <= (current_end - prior_end).days <= YEAR_GAP_DAYS[1]:
        return "prior-year fact is not from a comparable year-earlier period"
    return None


def _difference(metric, low, high, actual):
    stated_low = low.value if low is not None else None
    stated_high = high.value if high is not None else None
    if stated_low is not None and stated_high is not None and stated_low == stated_high:
        distance = abs(stated_low - actual)
    elif stated_low is not None and actual < stated_low:
        distance = stated_low - actual
    elif stated_high is not None and actual > stated_high:
        distance = actual - stated_high
    else:
        distance = Decimal(0)
    if metric == "revenue":
        return None if actual == 0 else float(distance / abs(actual))
    return float(distance)


def _date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _abstain(reason):
    return {"verdict": "insufficient_evidence", "difference": None, "abstention_reason": reason}
