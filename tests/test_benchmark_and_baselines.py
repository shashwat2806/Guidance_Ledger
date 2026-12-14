import csv
import json
import sys
import types

import pytest
import typing_extensions

typing_extensions.Sentinel = getattr(typing_extensions, "Sentinel", lambda name: object())
typing_extensions.TypeForm = getattr(typing_extensions, "TypeForm", typing_extensions.Any)
if "litellm" not in sys.modules:
    try:
        import litellm  # noqa: F401
    except ImportError:
        stub = types.ModuleType("litellm")
        stub.exceptions = types.SimpleNamespace(
            **{
                k: Exception
                for k in (
                    "RateLimitError",
                    "Timeout",
                    "APIConnectionError",
                    "ServiceUnavailableError",
                    "InternalServerError",
                    "AuthenticationError",
                    "BadRequestError",
                    "NotFoundError",
                    "PermissionDeniedError",
                )
            }
        )
        sys.modules["litellm"] = stub

from evaluation.baselines import run_ablation, run_b1_llm_judge, run_b2_regex_exact, run_b3_flat_two_percent, run_suite
from evaluation.benchmark import (
    BENCHMARK_COMPANIES,
    CSV_FIELDS,
    build_dataset_from_csv,
    cohens_kappa,
    compute_csv_kappa,
    extract_candidate_quotes,
)
from evaluation.dataset import load_dataset


def test_benchmark_companies_are_diverse_and_pre_registered():
    tickers = [c["ticker"] for c in BENCHMARK_COMPANIES]
    fy_months = {c["fy_end_month"] for c in BENCHMARK_COMPANIES}
    assert len(tickers) >= 10
    assert len(fy_months) >= 5


def test_extract_candidate_quotes_finds_revenue_and_eps_candidates():
    text = (
        "Salesforce announced Q2 FY27 results ended July 31, 2026. "
        "Total revenue was $11.3 billion, up 11% Y/Y. "
        "Non-GAAP EPS was $3.44. "
        "The weather was sunny today."
    )
    quotes = extract_candidate_quotes(text)
    assert "Total revenue was $11.3 billion, up 11% Y/Y." in quotes
    assert "Non-GAAP EPS was $3.44." in quotes
    assert all("weather" not in q for q in quotes)


def test_cohens_kappa_matches_hand_computed_agreement():
    assert cohens_kappa(["supported", "contradicted"], ["supported", "contradicted"])["cohens_kappa"] == pytest.approx(1.0)
    # 3/4 agree; p_a = [0.75, 0.25], p_b = [0.5, 0.5] -> p_e = 0.375 + 0.125 = 0.5 -> kappa = (0.75 - 0.5)/0.5 = 0.5
    res = cohens_kappa(["a", "a", "a", "b"], ["a", "a", "b", "b"])
    assert res["observed_agreement"] == pytest.approx(0.75)
    assert res["expected_agreement"] == pytest.approx(0.5)
    assert res["cohens_kappa"] == pytest.approx(0.5)


def test_build_dataset_from_csv_and_compute_kappa(tmp_path):
    raw_path = tmp_path / "raw.jsonl"
    raw_record = {
        "id": "crm-001",
        "ticker": "CRM",
        "cik": "0001108524",
        "accession_number": "0001108524-26-000187",
        "filing_date": "2026-08-26",
        "document_url": "https://sec.gov/example",
        "release_period_end": "2026-07-31",
        "release_text": "Salesforce announced Q2 FY27 ended July 31, 2026. Revenue of $11.3 billion. Non-GAAP EPS of $3.44.",
        "facts": [{"canonical_concept": "revenue", "gaap_basis": "GAAP", "unit": "USD", "start_date": "2026-05-01", "end_date": "2026-07-31", "value": 11345000000}],
    }
    raw_path.write_text(json.dumps(raw_record) + "\n", encoding="utf-8")

    csv_a = tmp_path / "a.csv"
    csv_b = tmp_path / "b.csv"
    rows_a = [
        {"example_id": "crm-001", "ticker": "CRM", "filing_date": "2026-08-26", "accession_number": "0001108524-26-000187", "release_period_end": "2026-07-31",
         "quote": "Revenue of $11.3 billion", "claim_type": "reported", "metric": "revenue", "value_low": "11300000000", "value_high": "11300000000",
         "in_scope": "true", "expected": "supported", "categories": "revenue,supported", "filed_facts_reference": "", "notes": ""},
        {"example_id": "crm-001", "ticker": "CRM", "filing_date": "2026-08-26", "accession_number": "0001108524-26-000187", "release_period_end": "2026-07-31",
         "quote": "Non-GAAP EPS of $3.44", "claim_type": "reported", "metric": "revenue", "value_low": "", "value_high": "",
         "in_scope": "false", "expected": "", "categories": "scope_eps", "filed_facts_reference": "", "notes": ""},
    ]
    rows_b = list(rows_a)
    for path, rows in ((csv_a, rows_a), (csv_b, rows_b)):
        with path.open("w", encoding="utf-8", newline="") as h:
            w = csv.DictWriter(h, fieldnames=CSV_FIELDS)
            w.writeheader()
            w.writerows(rows)

    out_jsonl = tmp_path / "benchmark.jsonl"
    built = build_dataset_from_csv(raw_path, csv_a, out_jsonl)
    assert built["examples"] == 1 and built["claims"] == 2
    examples, _ = load_dataset(out_jsonl)
    assert examples[0]["provenance"] == "real"

    kappa = compute_csv_kappa(csv_a, csv_b)
    assert kappa["overall_verdict"]["cohens_kappa"] == pytest.approx(1.0)
    assert kappa["in_scope"]["cohens_kappa"] == pytest.approx(1.0)


def test_b2_b3_b1_and_ablations_run_on_seed_set():
    examples, _ = load_dataset()
    b2 = run_b2_regex_exact(examples)
    b3 = run_b3_flat_two_percent(examples)
    assert b2["reported"]["accuracy"] < 0.6
    assert b3["reported"]["accuracy"] < 0.85
    assert len(b3["reported"]["false_accepts"]) > 0

    b1 = run_b1_llm_judge(examples, requester=lambda prompt, ctype: "supported" if ctype == "reported" else "met")
    assert len(b1["rows"]) == 41
    assert len(b1["reported"]["false_accepts"]) > 0

    assert run_ablation(examples, "numbers")["reported"]["accuracy"] < 1.0
    assert run_ablation(examples, "basis")["reported"]["accuracy"] < 1.0
    assert run_ablation(examples, "period")["reported"]["accuracy"] < 1.0

    suite = run_suite()
    assert suite["systems"]["full_guidanceledger"]["reported"]["accuracy"] == 1.0
