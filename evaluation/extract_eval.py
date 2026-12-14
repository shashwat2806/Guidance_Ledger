from decimal import Decimal

from core.extraction.spans import locate_quote
from evaluation.metrics import prf


def evaluate_extraction(examples, predictions):
    matched_total = false_positives = false_negatives = 0
    per_category = {}
    errors = []

    for example in examples:
        predicted = list(predictions.get(example["id"], []))
        used = set()
        for index, gold in enumerate(example["claims"]):
            if not gold.get("in_scope", True):
                continue
            hit = _find(example["release_text"], gold, predicted, used)
            categories = gold["categories"]
            if hit is None:
                false_negatives += 1
                errors.append({"id": f"{example['id']}#{index}", "kind": "missed", "quote": gold["quote"]})
                _bump(per_category, categories, "fn")
            else:
                used.add(hit)
                matched_total += 1
                _bump(per_category, categories, "tp")
        for position, claim in enumerate(predicted):
            if position not in used:
                false_positives += 1
                errors.append({"id": example["id"], "kind": "extra", "quote": claim.get("claim_quote", "")})
                _bump(per_category, ["unmatched_prediction"], "fp")

    return {
        "overall": {"tp": matched_total, "fp": false_positives, "fn": false_negatives, **prf(matched_total, false_positives, false_negatives)},
        "per_category": {c: {**counts, **prf(counts["tp"], counts["fp"], counts["fn"])} for c, counts in sorted(per_category.items())},
        "errors": errors,
        "examples": len(examples),
        "predicted_claims": sum(len(v) for v in predictions.values()),
    }


def _find(text, gold, predicted, used):
    for position, claim in enumerate(predicted):
        if position in used:
            continue
        if claim.get("claim_type") != gold["claim_type"] or claim.get("metric") != gold["metric"]:
            continue
        if not _same_value(claim.get("value_low"), gold.get("value_low")) or not _same_value(claim.get("value_high"), gold.get("value_high")):
            continue
        if _overlap(text, claim.get("claim_quote", ""), gold["quote"]):
            return position
    return None


def _same_value(a, b):
    if a is None or b is None:
        return a is None and b is None
    a, b = Decimal(str(a)), Decimal(str(b))
    return abs(a - b) <= max(abs(a), abs(b)) * Decimal("1E-9")


def _overlap(text, quote_a, quote_b):
    span_a, span_b = locate_quote(text, quote_a), locate_quote(text, quote_b)
    if span_a is None or span_b is None:
        return " ".join(quote_a.lower().split()) == " ".join(quote_b.lower().split())
    return span_a[0] < span_b[1] and span_b[0] < span_a[1]


def _bump(table, categories, key):
    for category in categories:
        counts = table.setdefault(category, {"tp": 0, "fp": 0, "fn": 0})
        counts[key] += 1
