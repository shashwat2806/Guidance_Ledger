import json

from core.extraction.claims import parse_claims, postprocess_claims
from core.extraction.periods import release_context
from core.guidance.scoring import score_guidance
from core.verification.checker import check_claim
from core.verification.evidence import build_evidence_card
from core.verification.matching import match_facts
from evaluation.dataset import GUIDANCE_LABELS, REPORTED_LABELS
from evaluation.metrics import classification_report, per_category_accuracy

SOURCE = {"document_url": "https://example.invalid/evaluation", "accession_number": "evaluation"}


def evaluate_verification(examples):
    rows = []
    for example in examples:
        for index, gold in enumerate(example["claims"]):
            if not gold.get("in_scope", True):
                continue
            rows.append(_row(example, index, gold))

    reported = [r for r in rows if r["claim_type"] == "reported"]
    guidance = [r for r in rows if r["claim_type"] == "guidance"]
    return {
        "rows": rows,
        "reported": _section(reported, REPORTED_LABELS),
        "guidance": _section(guidance, GUIDANCE_LABELS),
    }


def _row(example, index, gold):
    text = example["release_text"]
    item = {
        "claim_quote": gold["quote"],
        "claim_type": gold["claim_type"],
        "metric": gold["metric"],
        "value_low": gold.get("value_low"),
        "value_high": gold.get("value_high"),
        "period_end": gold.get("model_period_end"),
        "extraction_confidence": 0.9,
    }
    context = release_context(text, example.get("release_period_end"))
    processed = postprocess_claims(parse_claims(json.dumps([item])), text, context)

    row = {
        "id": f"{example['id']}#{index}",
        "claim_type": gold["claim_type"],
        "quote": gold["quote"],
        "categories": gold["categories"],
        "provenance": example["provenance"],
        "expected": gold["expected"],
        "predicted": None,
        "reason": None,
    }
    if not processed:
        row.update(predicted="dropped", reason="not treated as a revenue level")
        return row

    claim = processed[0]
    facts = example["facts"]
    if gold["claim_type"] == "reported":
        fact, prior = match_facts(claim, facts)
        card = build_evidence_card(claim, text, SOURCE, fact, prior_fact=prior, verify=check_claim)
        row.update(predicted=card["verdict"], reason=card.get("abstention_reason"))
    else:
        result = score_guidance(claim, text, SOURCE, context.period_end or example.get("release_period_end"), facts)
        row.update(predicted=result["outcome"], reason=result.get("reason"))
    return row


def _section(rows, labels):
    if not rows:
        return None
    report = classification_report([(r["expected"], r["predicted"]) for r in rows], labels)
    report["per_category"] = per_category_accuracy(rows)
    report["errors"] = [r for r in rows if r["expected"] != r["predicted"]]
    report["false_accepts"] = [r for r in report["errors"] if r["predicted"] in ("supported", "met") and r["expected"] != r["predicted"]]
    report["false_contradictions"] = [r for r in report["errors"] if r["predicted"] == "contradicted"]
    return report
