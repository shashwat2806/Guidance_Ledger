"""Baseline (B1, B2, B3) and ablation evaluation runner for GuidanceLedger.

Implements Steps 5 and 6 of the evaluation protocol:
  - Full          : GuidanceLedger deterministic verification & guidance scoring
  - B1 (LLM Judge): Direct LLM verdict from release text + XBRL facts (no guards)
  - B2 (Regex)    : Regex number extraction + naive release-period exact match
  - B3 (Flat ±2%) : Flat ±2% tolerance replacing stated-precision intervals
  - Ablations     : Disable number check, basis guard, or period resolution
                    (and optional EXTRACTION_MODE=head vs full extraction check)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

from core.extraction import claims as claims_mod
from core.extraction.basis import GAAP, BasisDecision
from core.extraction.numbers import NumberMatch, parse_numbers
from core.extraction.periods import release_context
from core.extraction.references import PeriodDecision
from core.guidance import scoring as scoring_mod
from core.verification.matching import find_facts
from evaluation.dataset import DEFAULT_DATASET, GUIDANCE_LABELS, REPORTED_LABELS, load_dataset
from evaluation.metrics import classification_report, per_category_accuracy
from evaluation.verify_eval import evaluate_verification

B1_PROMPT = """You are a financial auditor. Given the earnings press release excerpt, the SEC XBRL GAAP revenue facts, and one extracted claim, determine the verdict.

For claim_type="reported", return one of: "supported", "contradicted", "insufficient_evidence".
For claim_type="guidance", return one of: "met", "exceeded", "missed", "insufficient_evidence".

Return ONLY a JSON object: {{"verdict": "<label>", "reason": "<short reason>"}}.

Release period end: {release_period_end}
Claim type: {claim_type}
Metric: {metric}
Quote: {quote}

XBRL GAAP Revenue Facts:
{facts}

Press release text:
{release_text}
"""


def run_b3_flat_two_percent(examples: list[dict]) -> dict:
    """B3: Replace precision-aware intervals with a flat ±2% revenue tolerance (±1 pp growth)."""
    import evaluation.verify_eval as ve

    orig_check = ve.check_claim
    orig_tol = scoring_mod._tolerance

    def flat_check(claim, fact, prior_fact=None):
        actual = Decimal(str(fact["value"]))
        if claim.metric == "revenue":
            val = Decimal(str(claim.value_low if claim.value_low is not None else claim.value_high))
            gap = Decimal(0) if actual == 0 else abs(val - actual) / abs(actual)
            verdict = "supported" if gap <= Decimal("0.02") else "contradicted"
            return {"verdict": verdict, "difference": float(gap), "abstention_reason": None}
        # Growth: legacy ±1.0 pp or prior-fact calc
        if prior_fact is None or not prior_fact.get("value"):
            return {"verdict": "insufficient_evidence", "difference": None, "abstention_reason": "no prior-year fact"}
        prior = Decimal(str(prior_fact["value"]))
        actual_g = (actual - prior) / prior * 100
        val = Decimal(str(claim.value_low if claim.value_low is not None else claim.value_high))
        gap = abs(val - actual_g)
        return {"verdict": "supported" if gap <= Decimal("1.0") else "contradicted", "difference": float(gap), "abstention_reason": None}

    def flat_tol(data):
        if not data:
            return Decimal(0)
        if data.get("kind") == "percent":
            return Decimal("1.0")
        return Decimal(str(data["value"])) * Decimal("0.02")

    ve.check_claim = flat_check
    scoring_mod._tolerance = flat_tol
    try:
        return evaluate_verification(examples)
    finally:
        ve.check_claim = orig_check
        scoring_mod._tolerance = orig_tol


def run_b2_regex_exact(examples: list[dict]) -> dict:
    """B2: Pure regex number parsing + release-period exact match (no guards or precision band)."""
    rows = []
    for example in examples:
        text = example["release_text"]
        ctx = release_context(text, example.get("release_period_end"))
        period_end = ctx.period_end or example.get("release_period_end")
        facts = example["facts"]

        for index, gold in enumerate(example["claims"]):
            if not gold.get("in_scope", True):
                continue
            quote = gold["quote"]
            metric = gold["metric"]
            claim_type = gold["claim_type"]
            tokens = parse_numbers(quote)
            nums = [t for t in tokens if (t.kind in ("money", "plain") if metric == "revenue" else t.kind == "percent")]

            pred = "insufficient_evidence"
            reason = None
            if not nums:
                reason = "no matching regex number in quote"
            elif not period_end:
                reason = "no release period_end"
            else:
                kind = "year" if ("full year" in quote.lower() or "fiscal" in quote.lower() or "fy" in quote.lower()) else "quarter"
                fact, prior = find_facts(facts, period_end, kind)
                if fact is None:
                    reason = "no fact for release period"
                elif metric == "revenue":
                    actual = Decimal(str(fact["value"]))
                    if claim_type == "reported":
                        pred = "supported" if nums[0].value == actual else "contradicted"
                    else:
                        lo = nums[0].value
                        hi = nums[1].value if len(nums) > 1 else lo
                        if actual < lo:
                            pred = "missed"
                        elif actual > hi:
                            pred = "exceeded"
                        else:
                            pred = "met"
                else:
                    if prior is None or not prior.get("value"):
                        reason = "no prior-year fact"
                    else:
                        prior_v = Decimal(str(prior["value"]))
                        actual_g = (Decimal(str(fact["value"])) - prior_v) / prior_v * 100
                        if claim_type == "reported":
                            pred = "supported" if nums[0].value == actual_g else "contradicted"
                        else:
                            lo = nums[0].value
                            hi = nums[1].value if len(nums) > 1 else lo
                            if actual_g < lo:
                                pred = "missed"
                            elif actual_g > hi:
                                pred = "exceeded"
                            else:
                                pred = "met"

            rows.append(
                {
                    "id": f"{example['id']}#{index}",
                    "claim_type": claim_type,
                    "quote": quote,
                    "categories": gold["categories"],
                    "provenance": example["provenance"],
                    "expected": gold["expected"],
                    "predicted": pred,
                    "reason": reason,
                }
            )

    reported = [r for r in rows if r["claim_type"] == "reported"]
    guidance = [r for r in rows if r["claim_type"] == "guidance"]
    return {
        "rows": rows,
        "reported": _section(reported, REPORTED_LABELS),
        "guidance": _section(guidance, GUIDANCE_LABELS),
    }


def run_b1_llm_judge(
    examples: list[dict],
    predictions: dict[str, str] | None = None,
    requester=None,
    save_path: Path | None = None,
) -> dict:
    """B1: Direct LLM verdict from release text + XBRL facts without deterministic guards."""
    saved: dict[str, str] = dict(predictions or {})
    if save_path is not None and save_path.exists() and predictions is None:
        saved.update(json.loads(save_path.read_text(encoding="utf-8")))
    if predictions is None:
        if requester is None:
            requester = _default_b1_requester
        for example in examples:
            facts_summary = _format_facts(example["facts"])
            for index, gold in enumerate(example["claims"]):
                if not gold.get("in_scope", True):
                    continue
                claim_id = f"{example['id']}#{index}"
                if claim_id in saved:
                    continue
                prompt = B1_PROMPT.format(
                    release_period_end=example.get("release_period_end") or "unknown",
                    claim_type=gold["claim_type"],
                    metric=gold["metric"],
                    quote=gold["quote"],
                    facts=facts_summary,
                    release_text=example["release_text"][:12000],
                )
                saved[claim_id] = requester(prompt, gold["claim_type"])
                if save_path is not None:
                    save_path.parent.mkdir(parents=True, exist_ok=True)
                    save_path.write_text(json.dumps(saved, indent=2, sort_keys=True), encoding="utf-8")

    rows = []
    for example in examples:
        for index, gold in enumerate(example["claims"]):
            if not gold.get("in_scope", True):
                continue
            claim_id = f"{example['id']}#{index}"
            allowed = REPORTED_LABELS if gold["claim_type"] == "reported" else GUIDANCE_LABELS
            verdict = saved.get(claim_id, "insufficient_evidence")
            if verdict not in allowed:
                verdict = "insufficient_evidence"
            rows.append(
                {
                    "id": claim_id,
                    "claim_type": gold["claim_type"],
                    "quote": gold["quote"],
                    "categories": gold["categories"],
                    "provenance": example["provenance"],
                    "expected": gold["expected"],
                    "predicted": verdict,
                    "reason": None,
                }
            )
    reported = [r for r in rows if r["claim_type"] == "reported"]
    guidance = [r for r in rows if r["claim_type"] == "guidance"]
    return {
        "rows": rows,
        "reported": _section(reported, REPORTED_LABELS),
        "guidance": _section(guidance, GUIDANCE_LABELS),
        "raw_verdicts": saved,
    }


def run_ablation(examples: list[dict], disable: str) -> dict:
    """Step 6: Disable one deterministic guard ('numbers', 'basis', or 'period') and evaluate."""
    orig_period = claims_mod.resolve_period
    orig_match = claims_mod.match_claim_numbers
    orig_basis = claims_mod.resolve_basis

    def trusting(quote, metric, low, high):
        match = orig_match(quote, metric, low, high)
        if match.status == "matched":
            return match
        toks = parse_numbers(quote)
        return NumberMatch("matched", toks[0], toks[0]) if toks else match

    try:
        if disable == "numbers":
            claims_mod.match_claim_numbers = trusting
        elif disable == "basis":
            claims_mod.resolve_basis = lambda q, m, n, rt, pt=None, ss=None: BasisDecision(GAAP, "assumed", True, "forced GAAP")
        elif disable == "period":
            claims_mod.resolve_period = lambda q, n, t, mpe, ctx: PeriodDecision(ctx.period_end, "release_period", "current", None)
        else:
            raise ValueError(f"unknown ablation target: {disable!r}")
        return evaluate_verification(examples)
    finally:
        claims_mod.resolve_period = orig_period
        claims_mod.match_claim_numbers = orig_match
        claims_mod.resolve_basis = orig_basis


def run_suite(
    dataset_path: Path = DEFAULT_DATASET,
    b1_live: bool = False,
    b1_predictions: Path | None = None,
    b1_save: Path | None = None,
) -> dict:
    """Run Full GuidanceLedger, B2, B3, all verification ablations, and optionally B1."""
    examples, digest = load_dataset(dataset_path)
    results = {
        "dataset": {"path": str(dataset_path), "sha256": digest, "examples": len(examples)},
        "systems": {
            "full_guidanceledger": _summarize(evaluate_verification(examples)),
            "b2_regex_exact": _summarize(run_b2_regex_exact(examples)),
            "b3_flat_2pct": _summarize(run_b3_flat_two_percent(examples)),
            "ablate_no_numbers": _summarize(run_ablation(examples, "numbers")),
            "ablate_no_basis": _summarize(run_ablation(examples, "basis")),
            "ablate_no_period": _summarize(run_ablation(examples, "period")),
        },
    }
    if b1_predictions is not None:
        preds = json.loads(b1_predictions.read_text(encoding="utf-8"))
        results["systems"]["b1_llm_judge"] = _summarize(run_b1_llm_judge(examples, predictions=preds))
    elif b1_live:
        results["systems"]["b1_llm_judge"] = _summarize(run_b1_llm_judge(examples, save_path=b1_save))
    return results


def render_table(suite: dict) -> str:
    lines = [
        f"Dataset: {suite['dataset']['path']} (sha256 {suite['dataset']['sha256'][:12]}, {suite['dataset']['examples']} examples)",
        "",
        f"{'System':<24} | {'Rep Acc':>8} | {'Rep F1':>8} | {'Rep FA':>6} | {'Rep FC':>6} | {'Gui Acc':>8} | {'Gui F1':>8}",
        "-" * 86,
    ]
    for name, s in suite["systems"].items():
        rep = s["reported"] or {}
        gui = s["guidance"] or {}
        lines.append(
            f"{name:<24} | {_pct(rep.get('accuracy')):>8} | {_pct(rep.get('macro_f1')):>8} | "
            f"{str(rep.get('false_accepts', '-')):>6} | {str(rep.get('false_contradictions', '-')):>6} | "
            f"{_pct(gui.get('accuracy')):>8} | {_pct(gui.get('macro_f1')):>8}"
        )
    return "\n".join(lines)


def _default_b1_requester(prompt: str, claim_type: str) -> str:
    import litellm

    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    kwargs = {}
    if os.environ.get("LLM_API_KEY"):
        kwargs["api_key"] = os.environ["LLM_API_KEY"]
    if os.environ.get("LLM_TEMPERATURE"):
        kwargs["temperature"] = float(os.environ["LLM_TEMPERATURE"])
        if str(model).startswith("gemini/"):
            kwargs["allowed_openai_params"] = ["temperature"]

    transient = (
        litellm.exceptions.RateLimitError,
        litellm.exceptions.Timeout,
        litellm.exceptions.APIConnectionError,
        litellm.exceptions.ServiceUnavailableError,
        litellm.exceptions.InternalServerError,
    )
    backoff = 15
    for attempt in range(1, 5):
        try:
            time.sleep(4.2)  # Stay within free-tier RPM while pacing smoothly
            resp = litellm.completion(model=model, messages=[{"role": "user", "content": prompt}], **kwargs)
            raw = resp.choices[0].message.content.strip()
            if raw.startswith("```"):
                raw = raw.strip("`").lstrip("json").strip()
            data = json.loads(raw)
            return str(data.get("verdict", "insufficient_evidence")).strip()
        except transient:
            if attempt < 4:
                time.sleep(backoff)
                backoff *= 2
                continue
            return "insufficient_evidence"
        except ValueError:
            return "insufficient_evidence"
    return "insufficient_evidence"


def _format_facts(facts: list[dict], limit: int = 16) -> str:
    lines = []
    for f in facts[:limit]:
        lines.append(f"- {f.get('start_date')} to {f.get('end_date')} ({f.get('gaap_basis', 'GAAP')}): ${f.get('value'):,}")
    return "\n".join(lines)


def _section(rows, labels):
    if not rows:
        return None
    report = classification_report([(r["expected"], r["predicted"]) for r in rows], labels)
    report["per_category"] = per_category_accuracy(rows)
    report["errors"] = [r for r in rows if r["expected"] != r["predicted"]]
    report["false_accepts"] = [r for r in report["errors"] if r["predicted"] in ("supported", "met") and r["expected"] != r["predicted"]]
    report["false_contradictions"] = [r for r in report["errors"] if r["predicted"] == "contradicted"]
    return report


def _summarize(eval_res: dict) -> dict:
    out = {}
    for key in ("reported", "guidance"):
        sec = eval_res.get(key)
        if sec is None:
            out[key] = None
            continue
        out[key] = {
            "total": sec["total"],
            "accuracy": sec["accuracy"],
            "macro_f1": sec["macro_f1"],
            "false_accepts": len(sec["false_accepts"]),
            "false_contradictions": len(sec["false_contradictions"]),
            "confusion_matrix": sec["confusion_matrix"],
            "per_class": sec["per_class"],
            "per_category": sec["per_category"],
        }
    return out


def _pct(val):
    return "n/a" if val is None else f"{val * 100:.1f}%"


def main(argv=None):
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m evaluation.baselines")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--b1-live", action="store_true", help="Run live LLM-judge baseline (B1)")
    parser.add_argument("--b1-predictions", default=None, help="Saved B1 verdict JSON file")
    parser.add_argument("--b1-save", default=None, help="Where to save live B1 verdicts JSON")
    parser.add_argument("--out", default=None, help="Write full results JSON here")
    args = parser.parse_args(argv)

    suite = run_suite(
        Path(args.dataset),
        b1_live=args.b1_live,
        b1_predictions=Path(args.b1_predictions) if args.b1_predictions else None,
        b1_save=Path(args.b1_save) if args.b1_save else None,
    )
    print(render_table(suite))
    if args.out:
        Path(args.out).write_text(json.dumps(suite, indent=2, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
