import re
from dataclasses import dataclass

GAAP = "GAAP"
NON_GAAP = "non-GAAP"
ADJUSTED = "adjusted"
UNKNOWN = "unknown"

NON_GAAP_PHRASES = re.compile(
    r"non[\s-]?gaap|constant[\s-]currency|organic|adjusted|pro[\s-]?forma|excluding|excl\.",
    re.IGNORECASE,
)
GAAP_WORD = re.compile(r"\bgaap\b", re.IGNORECASE)
GAAP_COLUMNS = re.compile(r"non[\s-]?gaap\s+gaap|gaap\s+non[\s-]?gaap(?:\s*\(\d+\))?", re.IGNORECASE)

CONSTANT_CURRENCY_AFTER = re.compile(r"^\s*(?:in\s+)?(?:CC\b|constant[\s-]currency)", re.IGNORECASE)
REPORTED_AFTER = re.compile(r"^\s*(?:Y/Y|YoY|year[- ]over[- ]year)\b", re.IGNORECASE)

NON_GAAP_SECTION = re.compile(r"non[\s-]?gaap\s+(?:financial\s+)?(?:measures?|results|reconciliations?|information)", re.IGNORECASE)
GAAP_SECTION = re.compile(
    r"consolidated\s+statements?\s+of\s+(?:operations|income)|\bgaap\s+(?:results|financial\s+results|financial\s+statements)",
    re.IGNORECASE,
)
SECTION_WINDOW = 300

REVENUE_VARIANT = re.compile(
    r"(?:non[\s-]?gaap|adjusted|organic|pro[\s-]?forma|constant[\s-]currency)\s+(?:total\s+)?revenues?\b"
    r"|\brevenues?\s+(?:on\s+an?\s+|in\s+|at\s+)?(?:organic|adjusted|non[\s-]?gaap|constant[\s-]currency)\b"
    r"|\brevenues?\s+excluding\b",
    re.IGNORECASE,
)
GROWTH_VARIANT = re.compile(r"\bin\s+CC\b|\bCC\b|constant[\s-]currency|organic\s+growth|growth\s+excluding", re.IGNORECASE)


@dataclass(frozen=True)
class BasisDecision:
    basis: str
    source: str
    assumed: bool
    detail: str


def explicit_basis(quote):
    cleaned = GAAP_COLUMNS.sub(" ", quote)
    match = NON_GAAP_PHRASES.search(cleaned)
    if match:
        word = match.group(0).lower()
        return (ADJUSTED if word == "adjusted" else NON_GAAP), f"the quote says '{match.group(0)}'"
    if GAAP_WORD.search(cleaned):
        return GAAP, "the quote says GAAP"
    return None


def section_basis(text, start):
    if text is None or start is None:
        return None
    window = text[max(0, start - SECTION_WINDOW):start]
    non_gaap = [m for m in NON_GAAP_SECTION.finditer(window)]
    masked = NON_GAAP_SECTION.sub(lambda m: " " * len(m.group(0)), window)
    gaap = [m for m in GAAP_SECTION.finditer(masked)]
    last_non_gaap = max((m.end() for m in non_gaap), default=-1)
    last_gaap = max((m.end() for m in gaap), default=-1)
    if last_non_gaap < 0 and last_gaap < 0:
        return None
    if last_non_gaap > last_gaap:
        return NON_GAAP, "the nearest preceding section label is a non-GAAP section"
    return GAAP, "the nearest preceding section label is a GAAP statement or result"


def variant_in_release(release_text, metric):
    match = REVENUE_VARIANT.search(release_text)
    if match is None and metric == "revenue_growth":
        match = GROWTH_VARIANT.search(release_text)
    return match.group(0) if match else None


def resolve_basis(quote, metric, number, release_text, passage_text=None, span_start=None):
    found = explicit_basis(quote)
    if found:
        return BasisDecision(found[0], "quote", False, found[1])

    if number is not None:
        after = quote[number.end:number.end + 40]
        if CONSTANT_CURRENCY_AFTER.match(after):
            return BasisDecision(NON_GAAP, "number_context", False, "the figure is stated in constant currency")
        if metric == "revenue_growth" and REPORTED_AFTER.match(after):
            return BasisDecision(GAAP, "number_context", True, "the figure is stated as reported year-over-year growth")

    section = section_basis(passage_text, span_start)
    if section:
        return BasisDecision(section[0], "section_label", section[0] == GAAP, section[1])

    variant = variant_in_release(release_text or "", metric)
    if variant is None:
        return BasisDecision(GAAP, "no_non_gaap_variant", True, "no non-GAAP version of this measure appears in the release")
    return BasisDecision(UNKNOWN, "ambiguous", False, f"the release also reports a non-GAAP version ('{variant}') and the quote does not say which this is")
