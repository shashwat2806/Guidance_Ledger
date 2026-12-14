import re
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Optional

WORD_SCALES = {"trillion": 10**12, "billion": 10**9, "million": 10**6, "thousand": 10**3}
ABBR_SCALES = {"tn": 10**12, "bn": 10**9, "mm": 10**6, "t": 10**12, "b": 10**9, "m": 10**6, "k": 10**3}

MONEY = re.compile(
    r"\$\s*(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<word>trillion|billion|million|thousand)\b"
    r"|\s*(?P<abbr>bn|mm|tn)\b"
    r"|\s?(?P<cap>[BMKT])\b"
    r"|(?P<low>[bmkt])\b)?",
    re.IGNORECASE,
)
PERCENT = re.compile(
    r"\((?P<pnum>\d+(?:\.\d+)?)\)\s*%"
    r"|(?P<num>\d+(?:\.\d+)?)\s*(?:%|percent\b)",
    re.IGNORECASE,
)
PLAIN = re.compile(r"(?<![\d,.$])(?P<num>\d{1,3}(?:,\d{3}){2,})(?:\.\d+)?(?![\d,])")

RANGE_GAP = re.compile(r"\s*(?:-|\u2013|\u2014|to|through)\s*", re.IGNORECASE)
BETWEEN_AND_GAP = re.compile(r"\s*and\s*", re.IGNORECASE)
BETWEEN = re.compile(r"between\s*$", re.IGNORECASE)

QUALIFIERS = (
    ("approximate", re.compile(r"(?:^|\W)(?:approximately|approx\.?|about|around|roughly|nearly|almost|~)\s*$", re.IGNORECASE)),
    ("lower_bound", re.compile(r"(?:^|\W)(?:at\s+least|no\s+less\s+than|(?<!no\s)more\s+than|over|above|exceeding)\s*$", re.IGNORECASE)),
    ("upper_bound", re.compile(r"(?:^|\W)(?:at\s+most|no\s+more\s+than|up\s+to|(?<!no\s)less\s+than|under|below)\s*$", re.IGNORECASE)),
)
POSITIVE_WORDS = re.compile(r"\b(?:up|increase[ds]?|increasing|grew|grow(?:th|s|ing)?|rose|rise[sn]?|higher|gain(?:ed|s)?)\b", re.IGNORECASE)
NEGATIVE_WORDS = re.compile(r"\b(?:down|decrease[ds]?|decreasing|declin\w+|fell|fall(?:s|ing)?|lower|drop(?:ped|s)?|contract(?:ed|ion)?|shrank)\b", re.IGNORECASE)
MINUS_SIGNS = "-\u2212\u2013"
EQUAL_TOLERANCE = Decimal("1E-9")


@dataclass(frozen=True)
class ParsedNumber:
    kind: str
    value: Decimal
    magnitude: Decimal
    text: str
    start: int
    end: int
    decimals: int
    scale: int
    negative: bool
    parenthesized: bool
    qualifier: Optional[str]
    direction: int

    def half_unit(self):
        return Decimal("0.5").scaleb(-self.decimals) * self.scale


@dataclass(frozen=True)
class NumberMatch:
    status: str
    low: Optional[ParsedNumber]
    high: Optional[ParsedNumber]
    reason: str = ""
    note: str = ""


def parse_numbers(text):
    found = []
    for kind, pattern in (("money", MONEY), ("percent", PERCENT), ("plain", PLAIN)):
        for match in pattern.finditer(text):
            found.append((kind, match))
    found.sort(key=lambda item: item[1].start())

    tokens = []
    previous_end = None
    for kind, match in found:
        if previous_end is not None and match.start() < previous_end:
            continue
        token = _build(kind, match, text, previous_end)
        tokens.append(token)
        previous_end = token.end

    for i in range(len(tokens) - 1):
        first, second = tokens[i], tokens[i + 1]
        if first.kind == "money" and second.kind == "money" and first.scale == 1 and second.scale > 1 and _is_range_gap(text, first, second):
            tokens[i] = _rescale(first, second.scale)
    return tokens


def find_ranges(text, tokens):
    pairs = []
    for first, second in zip(tokens, tokens[1:]):
        if first.kind == second.kind and _is_range_gap(text, first, second):
            pairs.append((first, second))
    return pairs


def match_claim_numbers(quote, metric, value_low, value_high):
    tokens = parse_numbers(quote)
    if metric == "revenue":
        candidates = [t for t in tokens if t.kind in ("money", "plain")]
        what = "dollar amount"
    else:
        candidates = [t for t in tokens if t.kind == "percent"]
        what = "percentage"
    if not candidates:
        return NumberMatch("no_numbers", None, None, f"the quote contains no {what}")

    want_low, want_high = _dec(value_low), _dec(value_high)
    if want_low is None and want_high is None:
        return NumberMatch("mismatch", None, None, "the claim has no numeric value")

    if want_low is not None and want_high is not None and not _equal(want_low, want_high):
        for first, second in find_ranges(quote, candidates):
            if _equal(first.value, want_low) and _equal(second.value, want_high):
                return NumberMatch("matched", first, second)
        low = _first_equal(candidates, want_low)
        high = _first_equal(candidates, want_high)
        if low is not None and high is not None:
            return NumberMatch("matched", low, high, note="range bounds were taken from two separate amounts in the quote")
        return NumberMatch("mismatch", None, None, _not_found(want_low if low is None else want_high, candidates))

    want = want_low if want_low is not None else want_high
    token = _first_equal(candidates, want)
    if token is None:
        return NumberMatch("mismatch", None, None, _not_found(want, candidates))
    if want_low is not None and want_high is not None:
        return NumberMatch("matched", token, token)
    if want_low is not None:
        return NumberMatch("matched", token, None)
    return NumberMatch("matched", None, token)


def number_to_dict(token):
    return {
        "kind": token.kind,
        "value": str(token.value),
        "magnitude": str(token.magnitude),
        "text": token.text,
        "start": token.start,
        "end": token.end,
        "decimals": token.decimals,
        "scale": token.scale,
        "negative": token.negative,
        "parenthesized": token.parenthesized,
        "qualifier": token.qualifier,
        "direction": token.direction,
    }


def number_from_dict(data):
    return ParsedNumber(
        kind=data["kind"], value=Decimal(data["value"]), magnitude=Decimal(data["magnitude"]), text=data["text"],
        start=data["start"], end=data["end"], decimals=data["decimals"], scale=data["scale"],
        negative=data["negative"], parenthesized=data["parenthesized"], qualifier=data["qualifier"],
        direction=data["direction"],
    )


def _build(kind, match, text, previous_end):
    groups = match.groupdict()
    start, end = match.start(), match.end()
    scale = 1
    if kind == "money":
        number = groups["num"]
        unit = groups["word"] or groups["abbr"] or groups["cap"] or groups["low"]
        if unit:
            scale = WORD_SCALES.get(unit.lower()) or ABBR_SCALES.get(unit.lower(), 1)
    elif kind == "percent":
        number = groups["pnum"] or groups["num"]
    else:
        number = groups["num"]

    magnitude = Decimal(number.replace(",", ""))
    decimals = len(number.split(".")[1]) if "." in number else 0
    before_char, before_index, after_char = _neighbors(text, start, end)

    accounting = groups.get("pnum") is not None
    parenthesized = accounting or (before_char == "(" and after_char == ")")
    negative = accounting or parenthesized
    if not negative and before_char and before_char in MINUS_SIGNS and not _is_separator(text, before_index, previous_end):
        negative = True

    direction = 0
    if kind == "percent":
        direction = _direction(text, start, end)
        if direction < 0 and not negative:
            negative = True
    sign = -1 if negative else 1
    return ParsedNumber(
        kind=kind, value=sign * magnitude * scale, magnitude=magnitude, text=match.group(0), start=start, end=end,
        decimals=decimals, scale=scale, negative=negative, parenthesized=parenthesized,
        qualifier=_qualifier(text, start), direction=direction,
    )


def _neighbors(text, start, end):
    i = start
    while i > 0 and text[i - 1] == " ":
        i -= 1
    j = end
    while j < len(text) and text[j] == " ":
        j += 1
    return (text[i - 1] if i > 0 else ""), i, (text[j] if j < len(text) else "")


def _is_separator(text, after_dash_index, previous_end):
    dash_index = after_dash_index - 1
    return previous_end is not None and text[previous_end:dash_index].strip() == ""


def _direction(text, start, end):
    window_before = text[max(0, start - 24):start]
    best = 0
    best_end = -1
    for pattern, sign in ((POSITIVE_WORDS, 1), (NEGATIVE_WORDS, -1)):
        for found in pattern.finditer(window_before):
            if found.end() > best_end:
                best, best_end = sign, found.end()
    if best:
        return best
    window_after = text[end:end + 14]
    for pattern, sign in ((NEGATIVE_WORDS, -1), (POSITIVE_WORDS, 1)):
        if pattern.search(window_after):
            return sign
    return 0


def _qualifier(text, start):
    window = text[max(0, start - 24):start]
    for name, pattern in QUALIFIERS:
        if pattern.search(window):
            return name
    return None


def _is_range_gap(text, first, second):
    gap = text[first.end:second.start]
    if RANGE_GAP.fullmatch(gap):
        return True
    return bool(BETWEEN_AND_GAP.fullmatch(gap)) and bool(BETWEEN.search(text[:first.start]))


def _rescale(token, scale):
    sign = -1 if token.negative else 1
    return replace(token, scale=scale, value=sign * token.magnitude * scale)


def _dec(value):
    return None if value is None else Decimal(str(value))


def _equal(a, b):
    return abs(a - b) <= max(abs(a), abs(b)) * EQUAL_TOLERANCE


def _first_equal(candidates, want):
    for token in candidates:
        if _equal(token.value, want):
            return token
    return None


def _not_found(want, candidates):
    for token in candidates:
        if _equal(abs(token.value), abs(want)) and token.value != want:
            return f"the quote states {token.text} but the claim value has the opposite sign"
    listed = ", ".join(t.text.strip() for t in candidates)
    return f"claimed value {want:f} does not appear among the amounts in the quote ({listed})"
