"""Real-world benchmark preparation, blind annotation templates, and Cohen's kappa.

Supports Steps 2 and 3 of the benchmark protocol:
  1. fetch-releases : Download SEC 8-K EX-99.1 releases + XBRL facts for a
                      pre-registered multi-sector company list and emit a blind
                      CSV annotation template (plus a 25% Annotator-B subset).
  2. build-dataset  : Convert completed CSV annotations + raw releases into a
                      validated JSONL dataset (`provenance="real"`).
  3. kappa          : Compute Cohen's kappa between Annotator A and B CSVs.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

from core.extraction.numbers import parse_numbers
from core.extraction.periods import release_context
from evaluation.dataset import load_dataset

# Pre-registered 12-company, multi-sector, multi-fiscal-year-end list (target: 5 releases each = 60 releases)
BENCHMARK_COMPANIES = (
    {"ticker": "CRM", "name": "Salesforce", "sector": "Enterprise SaaS", "fy_end_month": "Jan"},
    {"ticker": "NOW", "name": "ServiceNow", "sector": "Enterprise SaaS", "fy_end_month": "Dec"},
    {"ticker": "WDAY", "name": "Workday", "sector": "Enterprise SaaS", "fy_end_month": "Jan"},
    {"ticker": "ADBE", "name": "Adobe", "sector": "Software", "fy_end_month": "Nov"},
    {"ticker": "ORCL", "name": "Oracle", "sector": "Cloud / Database", "fy_end_month": "May"},
    {"ticker": "MSFT", "name": "Microsoft", "sector": "Big Tech / Cloud", "fy_end_month": "Jun"},
    {"ticker": "AAPL", "name": "Apple", "sector": "Hardware / Services", "fy_end_month": "Sep"},
    {"ticker": "CSCO", "name": "Cisco", "sector": "Networking", "fy_end_month": "Jul"},
    {"ticker": "NKE", "name": "Nike", "sector": "Consumer Apparel", "fy_end_month": "May"},
    {"ticker": "WMT", "name": "Walmart", "sector": "Retail", "fy_end_month": "Jan"},
    {"ticker": "COST", "name": "Costco", "sector": "Retail", "fy_end_month": "Aug"},
    {"ticker": "NVDA", "name": "NVIDIA", "sector": "Semiconductors", "fy_end_month": "Jan"},
)

CSV_FIELDS = (
    "example_id",
    "ticker",
    "filing_date",
    "accession_number",
    "release_period_end",
    "quote",
    "claim_type",
    "metric",
    "value_low",
    "value_high",
    "in_scope",
    "expected",
    "categories",
    "filed_facts_reference",
    "notes",
)

CANDIDATE_SIGNAL = re.compile(
    r"(?:revenues?|sales|guidance|outlook|expects?|initiates?|raises?|eps|earnings per share|margin)",
    re.IGNORECASE,
)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\s*\u2022\s*|\n+")


def extract_candidate_quotes(text: str, max_quotes: int = 25) -> list[str]:
    """Find candidate sentences containing financial signals and at least one figure."""
    seen = set()
    candidates = []
    for raw in SENTENCE_SPLIT.split(text or ""):
        sentence = raw.strip()
        if len(sentence) < 12 or len(sentence) > 420 or sentence in seen:
            continue
        if not CANDIDATE_SIGNAL.search(sentence):
            continue
        if not parse_numbers(sentence):
            continue
        # Ensure exact substring match in release_text
        if sentence not in text:
            continue
        seen.add(sentence)
        candidates.append(sentence)
        if len(candidates) >= max_quotes:
            break
    return candidates


def format_facts_reference(facts: list[dict], limit: int = 8) -> str:
    """Compact summary of recent GAAP revenue XBRL facts for human annotators."""
    gaap = [f for f in facts if f.get("gaap_basis", "GAAP") == "GAAP" and f.get("canonical_concept") == "revenue"]
    recent = sorted(gaap, key=lambda f: f.get("end_date") or "", reverse=True)[:limit]
    parts = []
    for f in recent:
        val_b = f["value"] / 1e9 if f.get("value") is not None else 0.0
        parts.append(f"{f.get('start_date')}..{f.get('end_date')}=${val_b:.3f}B({f.get('form') or ''})")
    return " | ".join(parts)


def fetch_releases_and_templates(
    tickers: list[str],
    releases_per_company: int,
    raw_out: Path,
    csv_out: Path,
    annotator_b_csv: Path,
    snapshot_id: str | None = None,
    annotator_b_fraction: float = 0.25,
) -> dict:
    """Download SEC releases + XBRL facts and create blind annotation CSVs."""
    from core.ingestion.sec_store import make_sec_client
    from core.pipeline import load_company

    client = make_sec_client()
    records = []
    rows = []

    for ticker in tickers:
        loaded = load_company(ticker, releases=releases_per_company, client=client)
        fact_ref = format_facts_reference(loaded["facts"])
        for rel in loaded["releases"]:
            ctx = release_context(rel["text"])
            ex_id = f"{loaded['ticker'].lower()}-{rel['accession_number']}"
            rec = {
                "id": ex_id,
                "ticker": loaded["ticker"],
                "cik": loaded["cik"],
                "accession_number": rel["accession_number"],
                "filing_date": rel["filing_date"],
                "document_url": rel["document_url"],
                "release_period_end": ctx.period_end,
                "release_text": rel["text"],
                "facts": loaded["facts"],
            }
            records.append(rec)
            for quote in extract_candidate_quotes(rel["text"]):
                rows.append(
                    {
                        "example_id": ex_id,
                        "ticker": loaded["ticker"],
                        "filing_date": rel["filing_date"],
                        "accession_number": rel["accession_number"],
                        "release_period_end": ctx.period_end or "",
                        "quote": quote,
                        "claim_type": "",
                        "metric": "",
                        "value_low": "",
                        "value_high": "",
                        "in_scope": "",
                        "expected": "",
                        "categories": "",
                        "filed_facts_reference": fact_ref,
                        "notes": "",
                    }
                )

    if snapshot_id:
        client.freeze(snapshot_id)

    raw_out.parent.mkdir(parents=True, exist_ok=True)
    raw_out.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    _write_csv(csv_out, rows)
    # Deterministic ~25% sample of releases for Annotator B
    b_ids = {rec["id"] for i, rec in enumerate(records) if (i % max(1, round(1 / annotator_b_fraction))) == 0}
    b_rows = [r for r in rows if r["example_id"] in b_ids]
    _write_csv(annotator_b_csv, b_rows)

    return {
        "companies": len(tickers),
        "releases": len(records),
        "candidate_rows": len(rows),
        "annotator_b_rows": len(b_rows),
        "raw_out": str(raw_out),
        "csv_out": str(csv_out),
        "annotator_b_csv": str(annotator_b_csv),
    }


def build_dataset_from_csv(raw_path: Path, csv_path: Path, out_jsonl: Path) -> dict:
    """Convert completed human annotation CSV + raw releases into a validated JSONL dataset."""
    raw_by_id = {}
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            raw_by_id[rec["id"]] = rec

    grouped: dict[str, list[dict]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            expected = (row.get("expected") or "").strip()
            in_scope_raw = (row.get("in_scope") or "true").strip().lower()
            if not expected and in_scope_raw not in ("false", "0", "no"):
                continue
            in_scope = in_scope_raw not in ("false", "0", "no")
            claim = {
                "quote": row["quote"],
                "claim_type": (row.get("claim_type") or "reported").strip(),
                "metric": (row.get("metric") or "revenue").strip(),
                "value_low": _opt_float(row.get("value_low")),
                "value_high": _opt_float(row.get("value_high")),
                "expected": expected if in_scope else (expected or "n/a"),
                "categories": [c.strip() for c in (row.get("categories") or "real").split(",") if c.strip()],
                "in_scope": in_scope,
            }
            grouped.setdefault(row["example_id"], []).append(claim)

    records = []
    for ex_id, claims in grouped.items():
        base = raw_by_id[ex_id]
        record = {
            "id": ex_id,
            "provenance": "real",
            "release_text": base["release_text"],
            "facts": base["facts"],
            "claims": claims,
        }
        if base.get("release_period_end"):
            record["release_period_end"] = base["release_period_end"]
        records.append(record)

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    out_jsonl.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    examples, digest = load_dataset(out_jsonl)
    return {
        "examples": len(examples),
        "claims": sum(len(e["claims"]) for e in examples),
        "sha256": digest,
        "out": str(out_jsonl),
    }


def cohens_kappa(labels_a: list[str], labels_b: list[str]) -> dict:
    """Compute observed agreement, expected chance agreement, and Cohen's kappa."""
    if len(labels_a) != len(labels_b):
        raise ValueError("annotator label lists must have identical length")
    n = len(labels_a)
    if n == 0:
        raise ValueError("cannot compute Cohen's kappa on 0 overlapping items")

    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    all_labels = sorted(set(counts_a) | set(counts_b))

    agree = sum(1 for a, b in zip(labels_a, labels_b) if a == b)
    p_o = agree / n
    p_e = sum((counts_a[lbl] / n) * (counts_b[lbl] / n) for lbl in all_labels)
    kappa = 1.0 if p_e == 1.0 else (p_o - p_e) / (1.0 - p_e)
    return {
        "n": n,
        "agreements": agree,
        "observed_agreement": p_o,
        "expected_agreement": p_e,
        "cohens_kappa": kappa,
        "labels": all_labels,
    }


def compute_csv_kappa(csv_a: Path, csv_b: Path) -> dict:
    """Compute Cohen's kappa across overlapping (example_id, quote) rows in two CSVs."""
    def _index(path: Path) -> dict[tuple[str, str], dict]:
        out = {}
        with path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                in_scope_raw = (row.get("in_scope") or "").strip().lower()
                expected = (row.get("expected") or "").strip()
                if not in_scope_raw and not expected:
                    continue
                label = "out_of_scope" if in_scope_raw in ("false", "0", "no") else expected
                if label:
                    out[(row["example_id"], row["quote"])] = {
                        "label": label,
                        "in_scope": "false" if in_scope_raw in ("false", "0", "no") else "true",
                    }
        return out

    idx_a = _index(csv_a)
    idx_b = _index(csv_b)
    overlap = sorted(set(idx_a) & set(idx_b))
    if not overlap:
        raise ValueError("no overlapping labelled rows found between the two CSV files")

    labels_a = [idx_a[k]["label"] for k in overlap]
    labels_b = [idx_b[k]["label"] for k in overlap]
    scope_a = [idx_a[k]["in_scope"] for k in overlap]
    scope_b = [idx_b[k]["in_scope"] for k in overlap]
    disagreements = [
        {"example_id": k[0], "quote": k[1], "annotator_a": idx_a[k]["label"], "annotator_b": idx_b[k]["label"]}
        for k in overlap
        if idx_a[k]["label"] != idx_b[k]["label"]
    ]
    return {
        "overall_verdict": cohens_kappa(labels_a, labels_b),
        "in_scope": cohens_kappa(scope_a, scope_b),
        "disagreements": disagreements,
    }


BOILERPLATE_PATTERNS = re.compile(
    r"^(?:EX-99\.1|Exhibit\s+99\.1|FOR IMMEDIATE RELEASE)"
    r"|dividends|share repurchase|\bASR\b|new logos|terabytes|Zero Copy",
    re.IGNORECASE,
)
OUT_OF_SCOPE_PATTERNS = re.compile(
    r"\b(?:eps|earnings per share|margin|cash flow|rpo|crpo|remaining performance obligation|arr|"
    r"subscription and support|cloud infra|services revenue|hardware revenue|comparable|same-store|"
    r"edge computing|gaming|automotive|professional visualization|oem|license mix|billings|backlog|"
    r"subscribers?|customers?)\b",
    re.IGNORECASE,
)
GUIDANCE_PATTERNS = re.compile(r"\b(?:guidance|outlook|expects?|initiates?|raises?|targets?)\b", re.IGNORECASE)
NON_GAAP_DOLLAR = re.compile(r"(?:non[\s-]?gaap|adjusted|constant[\s-]currency)\s+(?:total\s+)?revenues?\b|\brevenues?\s+(?:in|at)\s+(?:constant[\s-]currency|cc)\b", re.IGNORECASE)
CHANGE_BY_DOLLAR = re.compile(r"\bby\s*$", re.IGNORECASE)


def prepare_draft_csv(
    raw_path: Path,
    csv_in: Path,
    draft_out: Path,
    annotator_b_in: Path | None = None,
    annotator_b_out: Path | None = None,
) -> dict:
    """Filter boilerplate and pre-fill draft values/labels for rapid human review."""
    from core.verification.matching import find_facts

    raw_by_id = {}
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            raw_by_id[rec["id"]] = rec

    with csv_in.open("r", encoding="utf-8", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    b_keys = set()
    if annotator_b_in and annotator_b_in.exists():
        with annotator_b_in.open("r", encoding="utf-8", newline="") as handle:
            b_keys = {(r["example_id"], r["quote"]) for r in csv.DictReader(handle)}

    draft_rows = []
    b_clean_rows = []
    stats = {"input_rows": len(raw_rows), "filtered_boilerplate": 0, "in_scope": 0, "out_of_scope": 0}

    for row in raw_rows:
        quote = row["quote"]
        if BOILERPLATE_PATTERNS.search(quote):
            stats["filtered_boilerplate"] += 1
            continue

        clean_blank = {**row}
        ex_id = row["example_id"]
        facts = raw_by_id.get(ex_id, {}).get("facts", [])
        period_end = row.get("release_period_end") or ""

        is_oos = bool(OUT_OF_SCOPE_PATTERNS.search(quote))
        tokens = parse_numbers(quote)
        # Skip guidance change-by amounts like "by $75M" when extracting revenue levels
        money_toks = [
            t for t in tokens
            if t.kind in ("money", "plain")
            and float(t.value) >= 1_000_000
            and not CHANGE_BY_DOLLAR.search(quote[:t.start].rstrip())
            and "contribution" not in quote[t.end:t.end + 35].lower()
        ]
        # Prefer explicit level range over small delta tokens ($75M, $175M) if larger level ($1B+) exists
        if any(float(t.value) >= 1_000_000_000 for t in money_toks):
            money_toks = [t for t in money_toks if float(t.value) >= 1_000_000_000]
        pct_toks = [t for t in tokens if t.kind == "percent"]

        # Pure guidance-change sentence with no level figure -> out_of_scope / dropped
        if not is_oos and not money_toks and not pct_toks:
            is_oos = True

        filled = dict(row)
        if is_oos:
            stats["out_of_scope"] += 1
            filled.update(
                claim_type="reported",
                metric="revenue",
                value_low="",
                value_high="",
                in_scope="false",
                expected="n/a",
                categories="out_of_scope",
                notes="DRAFT: out-of-scope or change-only amount (verify)",
            )
        else:
            stats["in_scope"] += 1
            is_guidance = bool(GUIDANCE_PATTERNS.search(quote))
            ctype = "guidance" if is_guidance else "reported"
            if money_toks:
                metric = "revenue"
                lo = float(money_toks[0].value)
                hi = float(money_toks[1].value) if len(money_toks) > 1 and is_guidance else lo
            else:
                metric = "revenue_growth"
                lo = float(pct_toks[0].value)
                hi = float(pct_toks[1].value) if len(pct_toks) > 1 and is_guidance else lo

            kind = "year" if re.search(r"full[\s-]year|fiscal\s+year|\bfy\s?\d{2,4}", quote, re.IGNORECASE) else "quarter"
            fact, prior = find_facts(facts, period_end, kind) if period_end else (None, None)

            if NON_GAAP_DOLLAR.search(quote):
                draft_exp = "insufficient_evidence"
                note = "DRAFT: non-GAAP / constant-currency revenue (verify basis)"
            elif is_guidance:
                draft_exp = "insufficient_evidence"
                note = "DRAFT: future guidance or verify against subsequent period fact"
            elif fact is None:
                draft_exp = "insufficient_evidence"
                note = f"DRAFT: no matching {kind} GAAP fact for period_end={period_end or 'missing'}"
            elif metric == "revenue":
                actual = float(fact["value"])
                rel_diff = abs(lo - actual) / actual if actual else 1.0
                draft_exp = "supported" if rel_diff <= 0.015 else "contradicted"
                note = f"DRAFT: filed=${actual/1e9:.3f}B ({fact.get('start_date')}..{fact.get('end_date')}), diff={rel_diff*100:.2f}%"
            else:
                if prior and prior.get("value"):
                    act_g = (float(fact["value"]) - float(prior["value"])) / float(prior["value"]) * 100.0
                    draft_exp = "supported" if abs(lo - act_g) <= 0.6 else "contradicted"
                    note = f"DRAFT: filed_yoy={act_g:.2f}% vs claimed={lo:.1f}%"
                else:
                    draft_exp = "insufficient_evidence"
                    note = "DRAFT: missing prior-year fact for YoY growth"

            filled.update(
                claim_type=ctype,
                metric=metric,
                value_low=str(lo),
                value_high=str(hi),
                in_scope="true",
                expected=draft_exp,
                categories=f"{metric},{draft_exp}",
                notes=note,
            )

        draft_rows.append(filled)
        if (ex_id, quote) in b_keys:
            b_clean_rows.append(clean_blank)

    _write_csv(draft_out, draft_rows)
    if annotator_b_out is not None:
        _write_csv(annotator_b_out, b_clean_rows)

    return {**stats, "draft_rows": len(draft_rows), "draft_out": str(draft_out), "annotator_b_clean_rows": len(b_clean_rows)}


def _write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _opt_float(text: str | None) -> float | None:
    if text is None or not str(text).strip():
        return None
    return float(str(text).strip())


def main(argv=None):
    from dotenv import load_dotenv

    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m evaluation.benchmark")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch-releases", help="Fetch SEC filings/XBRL and build blind CSV templates")
    p_fetch.add_argument("--tickers", nargs="+", default=[c["ticker"] for c in BENCHMARK_COMPANIES])
    p_fetch.add_argument("--releases", type=int, default=5)
    p_fetch.add_argument("--raw-out", default="evaluation/data/releases_raw.jsonl")
    p_fetch.add_argument("--csv-out", default="evaluation/data/annotation_template.csv")
    p_fetch.add_argument("--annotator-b-csv", default="evaluation/data/annotator_b_template.csv")
    p_fetch.add_argument("--snapshot-id", default=None)

    p_draft = sub.add_parser("prepare-draft", help="Clean raw CSV and pre-fill draft values/labels for rapid human audit")
    p_draft.add_argument("--raw", default="evaluation/data/releases_raw.jsonl")
    p_draft.add_argument("--csv-in", default="evaluation/data/annotation_template.csv")
    p_draft.add_argument("--draft-out", default="evaluation/data/annotation_draft.csv")
    p_draft.add_argument("--annotator-b-in", default="evaluation/data/annotator_b_template.csv")
    p_draft.add_argument("--annotator-b-out", default="evaluation/data/annotator_b_clean.csv")

    p_build = sub.add_parser("build-dataset", help="Convert completed CSV annotations to validated JSONL")
    p_build.add_argument("--raw", default="evaluation/data/releases_raw.jsonl")
    p_build.add_argument("--csv", required=True)
    p_build.add_argument("--out", default="evaluation/data/benchmark.jsonl")

    p_kappa = sub.add_parser("kappa", help="Compute Cohen's kappa between two annotator CSVs")
    p_kappa.add_argument("--csv-a", required=True)
    p_kappa.add_argument("--csv-b", required=True)
    p_kappa.add_argument("--out", default=None)

    args = parser.parse_args(argv)
    if args.command == "fetch-releases":
        res = fetch_releases_and_templates(
            args.tickers, args.releases, Path(args.raw_out), Path(args.csv_out), Path(args.annotator_b_csv), args.snapshot_id
        )
        print(json.dumps(res, indent=2))
    elif args.command == "prepare-draft":
        res = prepare_draft_csv(
            Path(args.raw), Path(args.csv_in), Path(args.draft_out), Path(args.annotator_b_in), Path(args.annotator_b_out)
        )
        print(json.dumps(res, indent=2))
    elif args.command == "build-dataset":
        res = build_dataset_from_csv(Path(args.raw), Path(args.csv), Path(args.out))
        print(json.dumps(res, indent=2))
    elif args.command == "kappa":
        res = compute_csv_kappa(Path(args.csv_a), Path(args.csv_b))
        print(json.dumps(res, indent=2))
        if args.out:
            Path(args.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
