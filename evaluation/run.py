import argparse
import json
import os
import sys
from pathlib import Path

from evaluation.dataset import DEFAULT_DATASET, load_dataset
from evaluation.extract_eval import evaluate_extraction
from evaluation.metrics import lower_bound_when_all_correct, render_confusion
from evaluation.verify_eval import evaluate_verification

EVALUATION_VERSION = "1"


def run_verification(dataset_path=DEFAULT_DATASET):
    examples, digest = load_dataset(dataset_path)
    result = evaluate_verification(examples)
    return {
        "kind": "verification",
        "evaluation_version": EVALUATION_VERSION,
        "dataset": {"path": str(dataset_path), "sha256": digest, "examples": len(examples), "claims": len(result["rows"])},
        "reported": result["reported"],
        "guidance": result["guidance"],
        "rows": result["rows"],
    }


def run_extraction(dataset_path=DEFAULT_DATASET, predictions_path=None, live=False, save_predictions=None, mode=None):
    examples, digest = load_dataset(dataset_path)
    if live:
        from core.extraction.release import extract_release

        extraction_mode = mode or os.environ.get("EXTRACTION_MODE", "full")
        predictions = {
            e["id"]: [
                c.model_dump()
                for c in extract_release(
                    e["release_text"],
                    e["id"],
                    mode=extraction_mode,
                    period_end=e.get("release_period_end"),
                ).claims
            ]
            for e in examples
        }
        if save_predictions:
            Path(save_predictions).write_text(
                "\n".join(json.dumps({"id": key, "claims": value}) for key, value in predictions.items()) + "\n", encoding="utf-8"
            )
    else:
        predictions = load_predictions(predictions_path)
    return {
        "kind": "extraction",
        "evaluation_version": EVALUATION_VERSION,
        "dataset": {"path": str(dataset_path), "sha256": digest, "examples": len(examples)},
        "predictions": {"source": f"live model run (mode={mode or os.environ.get('EXTRACTION_MODE', 'full')})" if live else str(predictions_path)},
        **evaluate_extraction(examples, predictions),
    }


def load_predictions(path):
    predictions = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            predictions[record["id"]] = record["claims"]
    return predictions


def render(result):
    lines = [f"evaluation {result['kind']} v{result['evaluation_version']}", f"dataset sha256 {result['dataset']['sha256']}"]
    if result["kind"] == "verification":
        for name in ("reported", "guidance"):
            section = result[name]
            if section is None:
                continue
            lines += ["", f"== {name} claims: {section['total']} scored, accuracy {_pct(section['accuracy'])}, macro F1 {_pct(section['macro_f1'])}"]
            if section["accuracy"] == 1.0:
                lines.append(f"   all {section['total']} correct: the exact 95% lower bound on true accuracy is only {_pct(lower_bound_when_all_correct(section['total']))}")
            lines += [render_confusion(section), ""]
            for label, m in section["per_class"].items():
                lines.append(f"  {label:<24} precision {_pct(m['precision'])}  recall {_pct(m['recall'])}  f1 {_pct(m['f1'])}  support {m['support']}")
            lines.append("  per category accuracy:")
            for category, m in section["per_category"].items():
                lines.append(f"    {category:<22} {m['correct']}/{m['claims']}  {_pct(m['accuracy'])}")
            lines.append(f"  false accepts: {len(section['false_accepts'])}   false contradictions: {len(section['false_contradictions'])}")
            for error in section["errors"]:
                lines.append(f"  ERROR {error['id']}: expected {error['expected']}, got {error['predicted']} ({error['reason']})")
    else:
        overall = result["overall"]
        lines += ["", f"tp {overall['tp']}  fp {overall['fp']}  fn {overall['fn']}  precision {_pct(overall['precision'])}  recall {_pct(overall['recall'])}  f1 {_pct(overall['f1'])}"]
        for category, m in result["per_category"].items():
            lines.append(f"  {category:<22} tp {m['tp']} fp {m['fp']} fn {m['fn']}  f1 {_pct(m['f1'])}")
        for error in result["errors"]:
            lines.append(f"  {error['kind'].upper()} {error['id']}: {error['quote']}")
    return "\n".join(lines)


def _pct(value):
    return "n/a" if value is None else f"{value * 100:.1f}%"


def main(argv=None):
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m evaluation.run")
    parser.add_argument("mode", choices=("verify", "extract"))
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--predictions")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--save-predictions")
    parser.add_argument("--extraction-mode", choices=("full", "head"), default=None)
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if args.mode == "verify":
        result = run_verification(args.dataset)
    else:
        if not args.live and not args.predictions:
            parser.error("extract needs --predictions FILE or --live")
        result = run_extraction(args.dataset, args.predictions, args.live, args.save_predictions, mode=args.extraction_mode)

    print(render(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
