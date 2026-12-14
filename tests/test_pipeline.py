import json

import httpx
import pytest

from core.extraction.claims import ExtractionError, RawExtraction
from core.pipeline import analyze_releases, format_run_report, load_company, save_run, summarize

Q2_ACCESSION = "0001108524-26-000187"
Q1_ACCESSION = "0001108524-26-000125"

Q2_TEXT = (
    "Salesforce Delivers Record Second Quarter Fiscal 2027 Results. "
    "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "
    "Second Quarter Financial Highlights \u2022 Revenue of $11.3 billion, up 11% Y/Y "
    "Guidance \u2022 Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion "
    "\u2022 Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion "
)
Q1_TEXT = (
    "Salesforce Delivers Record First Quarter Fiscal 2027 Results. "
    "Salesforce today announced results for its first quarter fiscal 2027 ended April 30, 2026. "
    "First Quarter Financial Highlights \u2022 Revenue of $11.1 billion, up 13% Y/Y "
    "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion "
    "\u2022 Initiates full year FY27 revenue guidance of $45.9 billion to $46.2 billion "
)


def item(quote, claim_type, metric, low, high):
    return {"claim_quote": quote, "claim_type": claim_type, "metric": metric, "value_low": low, "value_high": high,
            "period_end": None, "extraction_confidence": 0.9}


Q2_ITEMS = [
    item("Revenue of $11.3 billion, up 11% Y/Y", "reported", "revenue", 11.3e9, 11.3e9),
    item("Revenue of $11.3 billion, up 11% Y/Y", "reported", "revenue_growth", 11, 11),
    item("Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion", "guidance", "revenue", 46.1e9, 46.4e9),
    item("Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion", "guidance", "revenue", 11.42e9, 11.5e9),
]
Q1_ITEMS = [
    item("Revenue of $11.1 billion, up 13% Y/Y", "reported", "revenue", 11.1e9, 11.1e9),
    item("Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion", "guidance", "revenue", 11.27e9, 11.35e9),
    item("Initiates full year FY27 revenue guidance of $45.9 billion to $46.2 billion", "guidance", "revenue", 45.9e9, 46.2e9),
]


def make_fact(start, end, value):
    return {
        "canonical_concept": "revenue", "start_date": start, "end_date": end, "value": value, "gaap_basis": "GAAP",
        "filed_date": "2026-08-27", "accession_number": "0001108524-26-000190", "form": "10-Q",
        "raw_tag": "Revenues", "unit": "USD",
    }


FACTS = [
    make_fact("2026-05-01", "2026-07-31", 11345000000),
    make_fact("2025-05-01", "2025-07-31", 10236000000),
    make_fact("2026-02-01", "2026-04-30", 11133000000),
    make_fact("2025-02-01", "2025-04-30", 9829000000),
    make_fact("2025-02-01", "2026-01-31", 41525000000),
    make_fact("2024-02-01", "2025-01-31", 37895000000),
]


def release(accession, date, text):
    return {"filing_date": date, "accession_number": accession, "document_url": f"https://example.com/{accession}.htm", "text": text}


def loaded(*releases, skipped=()):
    return {"ticker": "CRM", "cik": "0001108524", "facts": FACTS, "releases": list(releases), "skipped": list(skipped), "data": {"mode": "live"}}


BOTH = loaded(release(Q2_ACCESSION, "2026-08-26", Q2_TEXT), release(Q1_ACCESSION, "2026-05-27", Q1_TEXT))


class Model:
    def __init__(self, fail_for=None, error=None):
        self.calls = []
        self.fail_for = fail_for
        self.error = error or ExtractionError("model down", kind="transient", attempts=3)

    def __call__(self, chunk):
        self.calls.append(chunk)
        if self.fail_for and self.fail_for in chunk:
            raise self.error
        items = Q2_ITEMS if "ended July 31, 2026" in chunk else Q1_ITEMS
        return RawExtraction(raw=json.dumps(items), model="m", attempts=1)


@pytest.fixture(autouse=True)
def stable_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("EXTRACTION_MODE", raising=False)


def run(tmp_path, data=BOTH, requester=None, **kwargs):
    return analyze_releases(data, requester=requester or Model(), cache_dir=tmp_path, **kwargs)


def test_each_reported_claim_gets_a_checked_card_with_its_citation(tmp_path):
    result = run(tmp_path)

    assert len(result["cards"]) == 3
    assert {card["verdict"] for card in result["cards"]} == {"supported"}
    assert {card["claim_source"]["accession_number"] for card in result["cards"]} == {Q1_ACCESSION, Q2_ACCESSION}
    assert all(card["claim_checks"]["numbers_verified"] for card in result["cards"])
    assert all(card["accepted_range"]["low"] is not None for card in result["cards"])


def test_guidance_is_scored_and_tracked_across_releases(tmp_path):
    result = run(tmp_path)
    by_key = {}
    for entry in result["guidance"]:
        g = entry["guidance"]
        by_key.setdefault((g["guided_period_end"], g["metric"]), []).append(entry)

    assert by_key[("2026-07-31", "revenue")][0]["outcome"] == "met"
    assert by_key[("2026-10-31", "revenue")][0]["outcome"] == "insufficient_evidence"
    full_year = by_key[("2027-01-31", "revenue")]
    assert [e["outcome"] for e in full_year] == ["withdrawn_superseded", "insufficient_evidence"]
    assert full_year[0]["superseded_by"] == Q2_ACCESSION


def test_the_summary_keeps_its_original_shape(tmp_path):
    assert summarize(run(tmp_path)) == {
        "ticker": "CRM", "releases": 2, "reported_claims": {"supported": 3},
        "guidance": {"met": 1, "withdrawn_superseded": 1, "insufficient_evidence": 2},
    }


def test_the_run_summary_counts_releases_claims_and_verdicts(tmp_path):
    run_summary = run(tmp_path)["run"]

    assert run_summary["releases_total"] == 2 and run_summary["releases_processed"] == 2
    assert (run_summary["releases_partial"], run_summary["releases_failed"], run_summary["releases_skipped"]) == (0, 0, 0)
    assert run_summary["claims_extracted"] == 7
    assert run_summary["reported_claims"] == {"supported": 3}
    assert run_summary["failures"] == [] and run_summary["skipped"] == []


def test_each_release_reports_its_period_and_passages(tmp_path):
    by_accession = {r["accession_number"]: r for r in run(tmp_path)["releases"]}

    assert by_accession[Q2_ACCESSION]["period_end"] == "2026-07-31"
    assert by_accession[Q2_ACCESSION]["claims_found"] == 4
    assert by_accession[Q1_ACCESSION]["claims_found"] == 3
    assert by_accession[Q2_ACCESSION]["status"] == "ok" and by_accession[Q2_ACCESSION]["passages"] >= 1


def test_a_failed_release_does_not_stop_the_others_and_is_recorded(tmp_path):
    result = run(tmp_path, requester=Model(fail_for="second quarter fiscal 2027"))

    run_summary = result["run"]
    assert run_summary["releases_failed"] == 1 and run_summary["releases_processed"] == 1
    assert {card["claim_source"]["accession_number"] for card in result["cards"]} == {Q1_ACCESSION}
    failure = run_summary["failures"][0]
    assert failure["accession_number"] == Q2_ACCESSION
    assert (failure["stage"], failure["kind"], failure["attempts"], failure["retryable"]) == ("extraction", "transient", 3, True)
    assert "model down" in failure["message"]


def test_a_permanent_failure_is_marked_not_retryable(tmp_path):
    error = ExtractionError("bad key", kind="permanent", attempts=1)

    result = run(tmp_path, requester=Model(fail_for="second quarter fiscal 2027", error=error))

    assert result["run"]["failures"][0]["retryable"] is False
    assert result["run"]["failures"][0]["kind"] == "permanent"


def test_when_every_release_fails_the_run_still_completes_with_an_empty_result(tmp_path):
    result = run(tmp_path, requester=Model(fail_for="Salesforce"))

    assert result["run"]["releases_failed"] == 2 and result["cards"] == [] and result["guidance"] == []
    assert len(result["run"]["failures"]) == 2


def test_a_programming_error_in_one_release_is_isolated_too(tmp_path, monkeypatch):
    from core import pipeline

    real = pipeline.match_facts

    def explode(claim, facts):
        if claim.period_end == "2026-07-31":
            raise KeyError("bad fact")
        return real(claim, facts)

    monkeypatch.setattr(pipeline, "match_facts", explode)

    result = run(tmp_path)

    assert result["run"]["releases_failed"] == 1
    assert result["run"]["failures"][0]["kind"] == "unexpected" and result["run"]["failures"][0]["stage"] == "processing"
    assert any(card["claim_source"]["accession_number"] == Q1_ACCESSION for card in result["cards"])


def test_a_user_interrupt_is_not_swallowed(tmp_path):
    class Interrupt:
        def __call__(self, chunk):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, requester=Interrupt())


def test_partial_results_are_checkpointed_after_every_release(tmp_path):
    seen = []

    run(tmp_path, checkpoint=lambda partial: seen.append((len(partial["releases"]), len(partial["cards"]))))

    assert [count for count, _ in seen] == [1, 2]
    assert seen[0][1] < seen[1][1]


def test_a_partial_checkpoint_survives_a_later_crash(tmp_path):
    saved = []

    def checkpoint(partial):
        saved.append(partial)
        if len(partial["releases"]) == 1:
            return

    class CrashSecond:
        def __init__(self):
            self.inner = Model()

        def __call__(self, chunk):
            if "first quarter fiscal 2027" in chunk:
                raise KeyboardInterrupt
            return self.inner(chunk)

    with pytest.raises(KeyboardInterrupt):
        run(tmp_path, requester=CrashSecond(), checkpoint=checkpoint)

    assert len(saved) == 1 and len(saved[0]["cards"]) == 2


def test_skipped_releases_from_loading_appear_in_the_run_summary(tmp_path):
    skipped = [{"accession_number": "0001-26-9", "filing_date": "2026-02-25", "reason": "no press release exhibit (EX-99) found in the filing"}]

    result = run(tmp_path, data=loaded(release(Q2_ACCESSION, "2026-08-26", Q2_TEXT), skipped=skipped))

    assert result["run"]["releases_total"] == 2 and result["run"]["releases_skipped"] == 1
    assert result["run"]["skipped"] == skipped


def test_the_run_report_is_readable(tmp_path):
    result = run(tmp_path, requester=Model(fail_for="second quarter fiscal 2027"))
    result["run"]["skipped"] = [{"accession_number": "0001-26-9", "filing_date": "x", "reason": "no exhibit"}]
    result["run"]["releases_skipped"] = 1

    report = format_run_report(result)

    assert "1 failed" in report and "1 skipped" in report
    assert f"FAILED {Q2_ACCESSION}" in report and "retry later" in report
    assert "SKIPPED 0001-26-9: no exhibit" in report


def test_a_second_run_uses_the_saved_raw_replies_and_makes_no_model_calls(tmp_path):
    model = Model()
    first = run(tmp_path, requester=model)
    made = len(model.calls)

    second = run(tmp_path, requester=model)

    assert made >= 2 and len(model.calls) == made
    assert second["cards"] == first["cards"] and second["guidance"] == first["guidance"]
    assert all(r["cache_hits"] == r["passages"] for r in second["releases"])


def test_changing_the_post_processing_takes_effect_on_the_next_run_without_the_model(tmp_path, monkeypatch):
    from core.extraction import claims as claims_module
    from core.extraction.basis import BasisDecision

    model = Model()
    first = run(tmp_path, requester=model)
    made = len(model.calls)
    monkeypatch.setattr(claims_module, "resolve_basis", lambda *a, **k: BasisDecision("non-GAAP", "quote", False, "patched"))

    second = run(tmp_path, requester=model)

    assert len(model.calls) == made
    assert {c["verdict"] for c in first["cards"]} == {"supported"}
    assert {c["verdict"] for c in second["cards"]} == {"insufficient_evidence"}


def test_the_whole_release_is_read_not_just_the_first_five_thousand_characters(tmp_path):
    filler = "The company held a conference call to discuss the results with analysts and investors today. " * 80
    cut = Q1_TEXT.index("Guidance")
    text = Q1_TEXT[:cut] + filler + Q1_TEXT[cut:]
    seen = []

    class Records(Model):
        def __call__(self, chunk):
            seen.append(chunk)
            return super().__call__(chunk)

    result = run(tmp_path, data=loaded(release(Q1_ACCESSION, "2026-05-27", text)), requester=Records())

    assert len(text) > 5000
    assert any("Initiates second quarter FY27" in chunk for chunk in seen)
    assert any(g["outcome"] == "met" for g in result["guidance"])
    assert result["releases"][0]["extraction_mode"] == "full"


def test_the_head_mode_can_still_be_chosen(tmp_path):
    result = run(tmp_path, mode="head")

    assert result["run"]["extraction_mode"] == "head" and all(r["passages"] == 1 for r in result["releases"])


def test_the_mode_can_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("EXTRACTION_MODE", "head")

    assert run(tmp_path)["run"]["extraction_mode"] == "head"


def test_a_saved_run_is_readable_json_and_includes_the_run_summary(tmp_path):
    result = run(tmp_path)

    path = save_run(result, directory=tmp_path / "runs")

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == "CRM.json" and saved["run"]["claims_extracted"] == 7


class FakeClient:
    def __init__(self, json_by_url, text_by_url, fail_text_for=()):
        self.json_by_url, self.text_by_url, self.fail_text_for = json_by_url, text_by_url, fail_text_for

    def get(self, url, use_cache=True):
        return self.json_by_url[url]

    def get_text(self, url, use_cache=True):
        if any(part in url for part in self.fail_text_for):
            raise httpx.ConnectError("network down")
        return self.text_by_url[url]


def sec_fixture(fail_text_for=()):
    archive = "https://www.sec.gov/Archives/edgar/data/1108524"
    entry = {"val": 11345000000, "start": "2026-05-01", "end": "2026-07-31", "fy": 2027, "fp": "Q2", "form": "10-Q"}
    json_by_url = {
        "https://www.sec.gov/files/company_tickers.json": {"0": {"cik_str": 1108524, "ticker": "CRM", "title": "SALESFORCE INC"}},
        "https://data.sec.gov/api/xbrl/companyfacts/CIK0001108524.json": {"facts": {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                {**entry, "accn": "0001108524-26-000190", "filed": "2026-08-27"},
                {**entry, "accn": "0001108524-26-000250", "filed": "2026-11-27"},
            ]}},
        }}},
        "https://data.sec.gov/submissions/CIK0001108524.json": {"filings": {"recent": {
            "form": ["8-K"] * 4,
            "accessionNumber": [Q2_ACCESSION, Q1_ACCESSION, "0001108524-26-000056", "0001108524-26-000100"],
            "filingDate": ["2026-08-26", "2026-05-27", "2026-02-25", "2026-04-01"],
            "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm"],
            "items": ["2.02,9.01", "2.02,9.01", "2.02,9.01", "5.02"],
        }}},
        f"{archive}/000110852426000187/index.json": {"directory": {"item": [{"name": "crm-q2xexhibit991.htm", "size": "594133"}]}},
        f"{archive}/000110852426000125/index.json": {"directory": {"item": [{"name": "b.htm", "size": "28000"}]}},
        f"{archive}/000110852426000056/index.json": {"directory": {"item": [{"name": "crm-q4xexhibit991.htm", "size": "500000"}]}},
    }
    text_by_url = {
        f"{archive}/000110852426000187/crm-q2xexhibit991.htm": "<html><body><p>Revenue of $11.3 billion, up 11% Y/Y</p></body></html>",
        f"{archive}/000110852426000056/crm-q4xexhibit991.htm": "<html><body><p>fourth quarter</p></body></html>",
    }
    return FakeClient(json_by_url, text_by_url, fail_text_for)


def test_loading_a_company_follows_the_sec_chain_and_records_what_it_skipped():
    data = load_company("crm", releases=4, client=sec_fixture(fail_text_for=("q4xexhibit",)))

    assert data["ticker"] == "CRM" and data["cik"] == "0001108524"
    assert [r["accession_number"] for r in data["releases"]] == [Q2_ACCESSION]
    assert data["releases"][0]["text"] == "Revenue of $11.3 billion, up 11% Y/Y"
    reasons = {s["accession_number"]: s["reason"] for s in data["skipped"]}
    assert "no press release exhibit" in reasons[Q1_ACCESSION]
    assert "could not download" in reasons["0001108524-26-000056"] and "network down" in reasons["0001108524-26-000056"]
    assert data["data"] == {"mode": "unmanaged"}


def test_loading_a_company_dedupes_repeated_facts_keeping_the_earliest_filing():
    data = load_company("CRM", client=sec_fixture())

    assert len(data["facts"]) == 1 and data["facts"][0]["accession_number"] == "0001108524-26-000190"
    assert data["facts"][0]["gaap_basis"] == "GAAP"


def test_loading_reports_the_sec_data_version_when_the_client_tracks_it():
    class Tracking(FakeClient):
        def data_version(self):
            return {"mode": "snapshot", "snapshot_id": "s1", "sources": []}

    client = sec_fixture()
    tracking = Tracking(client.json_by_url, client.text_by_url)

    assert load_company("CRM", client=tracking)["data"]["snapshot_id"] == "s1"
