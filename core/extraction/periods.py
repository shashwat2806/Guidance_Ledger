import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

OPENING_CHARS = 3000
MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
ENDED_DATE = re.compile(
    r"ended\s+(January|Jan\.?|February|Feb\.?|March|Mar\.?|April|Apr\.?|May|June|Jun\.?|July|Jul\.?|"
    r"August|Aug\.?|September|Sept?\.?|October|Oct\.?|November|Nov\.?|December|Dec\.?)"
    r"\s+(\d{1,2}),?\s+(\d{4})",
    re.IGNORECASE,
)
QUARTER_WORD = re.compile(r"\b(first|second|third|fourth)\s+quarter\b", re.IGNORECASE)
FISCAL_LABEL = re.compile(r"\bfiscal\s+(?:year\s+)?(\d{4})\b|\bFY\s?(\d{2,4})\b", re.IGNORECASE)
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4}


@dataclass(frozen=True)
class ReleaseContext:
    text: str
    period_end: Optional[str]
    fiscal_label: Optional[int]
    quarter: Optional[int]


def release_period_end(text):
    match = ENDED_DATE.search(text[:OPENING_CHARS])
    if match is None:
        return None
    month_raw, day, year = match.groups()
    month = MONTHS.get(month_raw.rstrip(".").lower())
    if month is None:
        return None
    try:
        return datetime(int(year), month, int(day)).date().isoformat()
    except ValueError:
        return None


def release_context(text, period_end=None):
    opening = text[:OPENING_CHARS]
    label = FISCAL_LABEL.search(opening)
    quarter = QUARTER_WORD.search(opening)
    return ReleaseContext(
        text=text,
        period_end=period_end or release_period_end(text),
        fiscal_label=fiscal_label_year(label) if label else None,
        quarter=ORDINALS[quarter.group(1).lower()] if quarter else None,
    )


def fiscal_label_year(match):
    year = int(match.group(1) or match.group(2))
    return year + 2000 if year < 100 else year
