import logging
import re
from collections import Counter
from datetime import date
from decimal import Decimal

from core.dates import add_months, fiscal_quarter, month_end  # noqa: F401
from core.extraction.numbers import number_from_dict
from core.verification.matching import QUARTER_WORDS, YEAR_DAYS, YEAR_WORDS, find_facts, period_kind

logger = logging.getLogger(__name__)

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
QUARTER_NUMBER = re.compile(r"\b(first|second|third|fourth)\s+quarter\b|\bq([1-4])\b", re.IGNORECASE)
NEXT_QUARTER = re.compile(r"\b(?:next|coming|following)\s+quarter\b", re.IGNORECASE)
FISCAL_YEAR_LABEL = re.compile(r"\bfy\s?(\d{2,4})\b|\bfiscal\s+(?:year\s+)?(\d{4})\b", re.IGNORECASE)
PERIOD_HEADER = re.compile(
    r"\b(?:Q[1-4]|(?:first|second|third|fourth)\s+quarter)\s+(?:fiscal\s+(?:year\s+)?|FY\s?)\d{2,4}\s+guidance\b"
    r"|\b(?:full[\s-]year|fiscal\s+year)\s+(?:(?:fiscal\s+(?:year\s+)?|FY\s?)\d{2,4}\s+)?guidance\b",
    re.IGNORECASE,
)
HEADER_WINDOW = 400
BOUND_QUALIFIERS = ("lower_bound", "upper_bound")


def fiscal_year_end_month(facts):
    months = Counter()
    for fact in facts:
        if fact.get("canonical_concept") != "revenue" or not fact.get("start_date") or not fact.get("end_date"):
            continue
        end = date.fromisoformat(fact["end_date"])
        length = (end - date.fromisoformat(fact["start_date"])).days
        if YEAR_DAYS[0] <= length <= YEAR_DAYS[1]:
            months[end.month] += 1
    return months.most_common(1)[0][0] if months else None


def nearest_period_header(context):
    matches = list(PERIOD_HEADER.finditer(context or ""))
    return matches[-1].group(0) if matches else None


def guided_period(claim, release_end, fy_end_month):
    kind = period_kind(claim)
    if kind is None or fy_end_month is None:
        return None
    try:
        release = date.fromisoformat(release_end)
    except (TypeError, ValueError):
        return None

    quote = claim.claim_quote
    label = _fiscal_year_label(quote)

    if kind == "year":
        if label is not None:
            return "year", month_end(label, fy_end_month).isoformat()
        end = month_end(release.year, fy_end_month)
        while end <= release:
            end = month_end(end.year + 1, fy_end_month)
        return "year", end.isoformat()

    if NEXT_QUARTER.search(quote):
        return "quarter", add_months(release, 3).isoformat()
    number = _quarter_number(quote)
    if number is None:
        return None
    if label is not None:
        year_end = month_end(label, fy_end_month)
        return "quarter", add_months(year_end, -(4 - number) * 3).isoformat()
    for k in range(1, 5):
        end = add_months(release, 3 * k)
        if fiscal_quarter(end, fy_end_month) == number:
            return "quarter", end.isoformat()
    return None


def classify_outcome(low, high, actual, metric, low_tol=None, high_tol=None):
    low = None if low is None else Decimal(str(low))
    high = None if high is None else Decimal(str(high))
    if low is None and high is None:
        return None
    if low is not None and high is not None and low > high:
        return None

    actual = Decimal(str(actual))
    low_tol = Decimal(0) if low_tol is None else Decimal(str(low_tol))
    high_tol = Decimal(0) if high_tol is None else Decimal(str(high_tol))
    if low is not None and actual < low - low_tol:
        outcome, bound = "missed", low
    elif high is not None and actual > high + high_tol:
        outcome, bound = "exceeded", high
    else:
        return "met", 0.0

    gap = actual - bound
    if metric == "revenue" and bound != 0:
        gap = gap / abs(bound)
    return outcome, float(gap)


def score_guidance(claim, text, source, release_end, facts):
    if claim.claim_type != "guidance":
        raise ValueError("only guidance claims are scored here; reported claims are verified separately")

    record = {
        "guidance": {
            "quote": claim.claim_quote,
            "metric": claim.metric,
            "low": claim.value_low,
            "high": claim.value_high,
            "basis": claim.comparison_basis,
            "issued_in_period_ending": release_end,
            "guided_period_kind": None,
            "guided_period_end": None,
            "accepted_low": None,
            "accepted_high": None,
        },
        "guidance_source": None,
        "actual": None,
        "rules_applied": [],
    }
    if claim.basis_assumed:
        record["rules_applied"].append("basis not stated in the quote; assumed GAAP")
    if getattr(claim, "basis_detail", None) and getattr(claim, "basis_source", None) not in (None, "quote"):
        record["rules_applied"].append(f"basis {claim.comparison_basis}: {claim.basis_detail}")

    if claim.source_start is None or claim.source_end is None:
        return {**_insufficient("guidance quote not found in source text, so there is no citation"), **record}
    record["guidance_source"] = {
        "document_url": source["document_url"],
        "accession_number": source["accession_number"],
        "start": claim.source_start,
        "end": claim.source_end,
        "excerpt": text[claim.source_start:claim.source_end],
    }

    if getattr(claim, "numbers_verified", None) is not True:
        detail = getattr(claim, "number_check", None) or "the numbers in the quote were not checked"
        return {**_insufficient(f"the guided values could not be confirmed in the quote: {detail}"), **record}

    if claim.comparison_basis != "GAAP":
        basis = claim.comparison_basis or "unknown"
        return {**_insufficient(f"guidance basis is {basis}, so it cannot be compared with filed GAAP results"), **record}

    period = guided_period(_with_header(claim, text), release_end, fiscal_year_end_month(facts))
    if period is None:
        return {**_insufficient("could not tell which fiscal period the guidance covers"), **record}
    kind, end = period
    record["guidance"]["guided_period_kind"] = kind
    record["guidance"]["guided_period_end"] = end

    fact, prior = find_facts(facts, end, kind)
    if fact is None:
        return {**_insufficient(f"no filed {kind} revenue figure for the period ending {end} yet"), **record}

    if claim.metric == "revenue":
        actual = Decimal(str(fact["value"]))
    else:
        if prior is None or not prior.get("value"):
            return {**_insufficient("no prior-year figure to compute the actual growth rate"), **record}
        prior_value = Decimal(str(prior["value"]))
        actual = (Decimal(str(fact["value"])) - prior_value) / prior_value * 100

    evidence = claim.number_evidence or {}
    low_tol, high_tol = _tolerance(evidence.get("low")), _tolerance(evidence.get("high"))
    result = classify_outcome(claim.value_low, claim.value_high, actual, claim.metric, low_tol, high_tol)
    if result is None:
        return {**_insufficient("guided range is missing or inverted"), **record}
    outcome, difference = result

    if claim.value_low is not None:
        record["guidance"]["accepted_low"] = float(Decimal(str(claim.value_low)) - low_tol)
    if claim.value_high is not None:
        record["guidance"]["accepted_high"] = float(Decimal(str(claim.value_high)) + high_tol)
    record["actual"] = {
        "value": float(actual),
        "fact": _fact_summary(fact),
        "prior_fact": _fact_summary(prior) if claim.metric == "revenue_growth" else None,
    }
    return {"outcome": outcome, "difference": difference, "reason": None, **record}


def _tolerance(data):
    if not data:
        return Decimal(0)
    token = number_from_dict(data)
    return Decimal(0) if token.qualifier in BOUND_QUALIFIERS else token.half_unit()


def _with_header(claim, text):
    quote = claim.claim_quote
    if QUARTER_WORDS.search(quote) or YEAR_WORDS.search(quote) or FISCAL_YEAR_LABEL.search(quote):
        return claim
    header = nearest_period_header(text[max(0, claim.source_start - HEADER_WINDOW):claim.source_start])
    if header is None:
        return claim
    return claim.model_copy(update={"claim_quote": f"{header} {quote}"})


def _fiscal_year_label(quote):
    match = FISCAL_YEAR_LABEL.search(quote)
    if match is None:
        return None
    year = int(match.group(1) or match.group(2))
    return year + 2000 if year < 100 else year


def _quarter_number(quote):
    match = QUARTER_NUMBER.search(quote)
    if match is None:
        return None
    word, digit = match.groups()
    return ORDINALS[word.lower()] if word else int(digit)


def _insufficient(reason):
    return {"outcome": "insufficient_evidence", "difference": None, "reason": reason}


def _fact_summary(fact):
    keys = ("accession_number", "form", "raw_tag", "value", "unit", "start_date", "end_date", "filed_date")
    return {key: fact.get(key) for key in keys}
