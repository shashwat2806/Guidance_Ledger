import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

OPENING_CHARS = 3000
ENDED_DATE = re.compile(
    r"ended\s+(January|February|March|April|May|June|July|August|September|October|November|December)"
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
    month, day, year = match.groups()
    try:
        return datetime.strptime(f"{month} {day} {year}", "%B %d %Y").date().isoformat()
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
