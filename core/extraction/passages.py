import re
from dataclasses import dataclass

SIGNALS = (
    (re.compile(r"revenue[^.]{0,80}\$\s?\d", re.IGNORECASE), 3),
    (re.compile(r"guidance", re.IGNORECASE), 1),
    (re.compile(r"\bY/Y\b|year-over-year", re.IGNORECASE), 1),
    (re.compile(r"\b(?:expects?|initiates|raises)\b", re.IGNORECASE), 1),
)
TABLE_DIGIT_RATIO = 0.2
SENTENCE_END = re.compile(r"[.!?]\s|\u2022")
BACKTRACK_FRACTION = 0.5


@dataclass(frozen=True)
class Passage:
    id: int
    start: int
    end: int


def split_passages(text, size=3000, overlap=400):
    if size <= overlap:
        raise ValueError("the passage size must be larger than the overlap")
    passages = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + size, length)
        if end < length:
            end = _sentence_end(text, start, end, size)
        passages.append(Passage(len(passages), start, end))
        if end >= length:
            break
        start = _next_start(text, start, end, overlap)
    return passages


def score_passage(passage):
    letters = sum(c.isalpha() for c in passage)
    digits = sum(c.isdigit() for c in passage)
    if digits > TABLE_DIGIT_RATIO * max(letters, 1):
        return 0
    return sum(weight * len(pattern.findall(passage)) for pattern, weight in SIGNALS)


def select_passages(text, top_k=None, size=3000, overlap=400, min_score=1):
    passages = split_passages(text, size, overlap)
    if not passages:
        return []
    rest = [p for p in passages[1:] if score_passage(text[p.start:p.end]) >= min_score]
    if top_k is not None:
        rest = sorted(rest, key=lambda p: score_passage(text[p.start:p.end]), reverse=True)[:top_k]
    return sorted([passages[0], *rest], key=lambda p: p.start)


def head_passage(text, chars=5000):
    return [Passage(0, 0, min(chars, len(text)))] if text else []


def _sentence_end(text, start, end, size):
    floor = start + int(size * BACKTRACK_FRACTION)
    last = None
    for match in SENTENCE_END.finditer(text, floor, end):
        last = match
    if last is None:
        return end
    return last.end() if text[last.start()] != "\u2022" else last.start()


def _next_start(text, start, end, overlap):
    wanted = max(end - overlap, start + 1)
    match = SENTENCE_END.search(text, wanted, end)
    if match is not None:
        boundary = match.end() if text[match.start()] != "\u2022" else match.start()
        if start < boundary < end:
            return boundary
    return wanted if wanted > start else end
