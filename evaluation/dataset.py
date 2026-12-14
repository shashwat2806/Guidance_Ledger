import hashlib
import json
from pathlib import Path

PROVENANCE = ("real", "verbatim_quote_reconstructed_context", "synthetic_perturbation", "synthetic")
CLAIM_TYPES = ("reported", "guidance")
METRICS = ("revenue", "revenue_growth")
REPORTED_LABELS = ("supported", "contradicted", "insufficient_evidence", "dropped")
GUIDANCE_LABELS = ("met", "exceeded", "missed", "insufficient_evidence", "dropped")
DEFAULT_DATASET = Path(__file__).parent / "data" / "seed.jsonl"


class DatasetError(ValueError):
    pass


def load_dataset(path=DEFAULT_DATASET):
    raw = Path(path).read_bytes()
    examples = []
    seen = set()
    for number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            example = json.loads(line)
        except ValueError as exc:
            raise DatasetError(f"line {number}: not valid JSON ({exc})") from exc
        _validate(example, number)
        if example["id"] in seen:
            raise DatasetError(f"line {number}: duplicate example id {example['id']!r}")
        seen.add(example["id"])
        examples.append(example)
    if not examples:
        raise DatasetError("the dataset has no examples")
    return examples, hashlib.sha256(raw).hexdigest()


def _validate(example, number):
    where = f"line {number}"
    for key in ("id", "provenance", "release_text", "facts", "claims"):
        if key not in example:
            raise DatasetError(f"{where}: missing {key!r}")
    if example["provenance"] not in PROVENANCE:
        raise DatasetError(f"{where}: provenance must be one of {PROVENANCE}")
    if not isinstance(example["claims"], list) or not example["claims"]:
        raise DatasetError(f"{where}: an example needs at least one claim")
    for index, claim in enumerate(example["claims"]):
        label = f"{where}, claim {index}"
        for key in ("quote", "claim_type", "metric", "expected", "categories"):
            if key not in claim:
                raise DatasetError(f"{label}: missing {key!r}")
        if claim["claim_type"] not in CLAIM_TYPES:
            raise DatasetError(f"{label}: claim_type must be one of {CLAIM_TYPES}")
        if claim["metric"] not in METRICS:
            raise DatasetError(f"{label}: metric must be one of {METRICS}")
        allowed = REPORTED_LABELS if claim["claim_type"] == "reported" else GUIDANCE_LABELS
        if claim.get("in_scope", True) and claim["expected"] not in allowed:
            raise DatasetError(f"{label}: expected must be one of {allowed}")
        if claim["quote"] not in example["release_text"]:
            raise DatasetError(f"{label}: the quote is not in the release text")
        if claim.get("value_low") is None and claim.get("value_high") is None and claim.get("in_scope", True):
            raise DatasetError(f"{label}: a scored claim needs value_low or value_high")
