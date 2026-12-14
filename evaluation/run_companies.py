"""Run GuidanceLedger end-to-end across all fetched companies using cached SEC data."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from core.pipeline import RUNS_DIR, analyze_releases, format_run_report, save_run


def load_grouped_releases(raw_path: Path) -> dict[str, dict]:
    by_ticker: dict[str, dict] = {}
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        t = rec["ticker"]
        if t not in by_ticker:
            by_ticker[t] = {
                "ticker": t,
                "cik": rec["cik"],
                "facts": rec["facts"],
                "releases": [],
                "skipped": [],
                "data": {"mode": "snapshot", "snapshot_id": "benchmark-2026-12-v3"},
            }
        by_ticker[t]["releases"].append(
            {
                "filing_date": rec["filing_date"],
                "accession_number": rec["accession_number"],
                "document_url": rec["document_url"],
                "text": rec["release_text"],
            }
        )
    return by_ticker


def main(argv=None):
    from dotenv import load_dotenv

    load_dotenv(override=True)
    parser = argparse.ArgumentParser(prog="python -m evaluation.run_companies")
    parser.add_argument("--raw", default="evaluation/data/releases_raw.jsonl")
    parser.add_argument("--out-dir", default=str(RUNS_DIR))
    parser.add_argument("--tickers", nargs="*", default=None)
    args = parser.parse_args(argv)

    grouped = load_grouped_releases(Path(args.raw))
    targets = [t.upper() for t in args.tickers] if args.tickers else sorted(grouped)
    out_dir = Path(args.out_dir)

    for ticker in targets:
        if ticker not in grouped:
            print(f"Skipping unknown ticker: {ticker}")
            continue
        result = analyze_releases(
            grouped[ticker],
            checkpoint=lambda res, d=out_dir: save_run(res, directory=d),
        )
        path = save_run(result, directory=out_dir)
        print(format_run_report(result))
        print(f"Saved: {path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
