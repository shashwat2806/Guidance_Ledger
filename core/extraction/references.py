import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from core.dates import add_months
from core.extraction.periods import FISCAL_LABEL, ORDINALS, QUARTER_WORD, fiscal_label_year

CALENDAR_SLOP_DAYS = 10

PRIOR_YEAR = (
    r"(?:last\s+year|a\s+year\s+ago|year[- ]ago|prior[- ]year|previous\s+year|year[- ]earlier"
    r"|same\s+(?:quarter|period)\s+(?:last|a)\s+year)"
)
PRIOR_QUARTER = r"(?:last\s+quarter|(?:the\s+)?(?:prior|previous|preceding)\s+quarter|sequentially)"
LEAD_IN = r"^[\s,]*(?:in\s+|for\s+|during\s+|of\s+)?(?:the\s+)?"
AFTER_PRIOR_YEAR = re.compile(LEAD_IN + PRIOR_YEAR, re.IGNORECASE)
AFTER_PRIOR_QUARTER = re.compile(LEAD_IN + PRIOR_QUARTER, re.IGNORECASE)
COMPARATIVE_BEFORE = re.compile(
    r"(?:compared\s+(?:to|with)|versus|vs\.?|against|from|than)\s*(?:approximately\s+|about\s+|roughly\s+)?$",
    re.IGNORECASE,
)
LABEL_WORDS = 4


@dataclass(frozen=True)
class Reference:
    kind: str
    years_back: int = 0
    cue: Optional[str] = None


@dataclass(frozen=True)
class PeriodDecision:
    period_end: Optional[str]
    source: Optional[str]
    reference: str
    note: Optional[str]


def classify_reference(quote, number, tokens, context):
    if number is None:
        return Reference("unresolved", cue="no number in the quote could be tied to the claim")

    before = quote[max(0, number.start - 60):number.start]
    next_start = min((t.start for t in tokens if t.start >= number.end), default=len(quote))
    after = quote[number.end:next_start][:60]

    if AFTER_PRIOR_YEAR.match(after):
        return Reference("prior_year", 1, "followed by a prior-year cue")
    if AFTER_PRIOR_QUARTER.match(after):
        return Reference("prior_quarter", 0, "followed by a prior-quarter cue")

    label = _nearby(FISCAL_LABEL, before)
    if label is not None and context.fiscal_label is not None:
        year = fiscal_label_year(label)
        if year == context.fiscal_label:
            return Reference("current", 0, "fiscal label matches the release")
        if year < context.fiscal_label:
            return Reference("prior_year", context.fiscal_label - year, f"fiscal label {year} is earlier than the release's {context.fiscal_label}")
        return Reference("unresolved", cue=f"fiscal label {year} is later than the release's {context.fiscal_label}")

    quarter = _nearby(QUARTER_WORD, before)
    if quarter is not None and context.quarter is not None and ORDINALS[quarter.group(1).lower()] != context.quarter:
        return Reference("unresolved", cue="quarter named in the quote differs from the release's quarter")

    if COMPARATIVE_BEFORE.search(before):
        return Reference("prior_unspecified", cue="introduced as a comparison with an earlier figure")
    return Reference("current")


def resolve_period(quote, number, tokens, model_period_end, context):
    reference = classify_reference(quote, number, tokens, context)
    release_end = _parse(context.period_end)
    if release_end is None:
        return PeriodDecision(None, None, reference.kind, "the release's own period could not be read, so the claim's period cannot be established")

    if reference.kind == "current":
        candidate, source = release_end, "release_period"
    elif reference.kind == "prior_year":
        candidate = add_months(release_end, -12 * max(reference.years_back, 1))
        source = "derived_prior_year" if reference.years_back <= 1 else "derived_fiscal_label"
    elif reference.kind == "prior_quarter":
        candidate, source = add_months(release_end, -3), "derived_prior_quarter"
    elif reference.kind == "prior_unspecified":
        return PeriodDecision(None, None, reference.kind, f"{reference.cue}, but the quote does not say which period")
    else:
        return PeriodDecision(None, None, reference.kind, reference.cue)

    model = _parse(model_period_end)
    if model is not None and abs((model - candidate).days) > CALENDAR_SLOP_DAYS:
        reported_future = reference.kind == "current" and model > release_end
        if not reported_future:
            return PeriodDecision(
                None, None, reference.kind,
                f"the model gave a period ending {model} but the quote and release indicate {candidate}, so the period is ambiguous",
            )
    return PeriodDecision(candidate.isoformat(), source, reference.kind, None)


def _nearby(pattern, before):
    matches = list(pattern.finditer(before))
    if not matches:
        return None
    last = matches[-1]
    between = before[last.end():]
    if re.search(r"\d", between) or len(between.split()) > LABEL_WORDS:
        return None
    return last


def _parse(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
