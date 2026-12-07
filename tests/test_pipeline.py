import json

from core.pipeline import analyze_releases, load_company, save_run, summarize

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
    return {
        "claim_quote": quote, "claim_type": claim_type, "metric": metric,
        "value_low": low, "value_high": high, "period_end": None, "extraction_confidence": 0.9,
    }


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
        "canonical_concept": "revenue", "start_date": start, "end_date": end, "value": value,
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

LOADED = {
    "ticker": "CRM",
    "cik": "0001108524",
    "facts": FACTS,
    "releases": [
        {"filing_date": "2026-08-26", "accession_number": Q2_ACCESSION, "document_url": "https://example.com/q2.htm", "text": Q2_TEXT},
        {"filing_date": "2026-05-27", "accession_number": Q1_ACCESSION, "document_url": "https://example.com/q1.htm", "text": Q1_TEXT},
    ],
}


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]


def patch_model(monkeypatch):
    calls = []

    def fake_completion(**kwargs):
        calls.append(1)
        prompt = kwargs["messages"][0]["content"]
        items = Q2_ITEMS if "ended July 31, 2026" in prompt else Q1_ITEMS
        return FakeResponse(json.dumps(items))

    monkeypatch.setattr("core.extraction.claims.litellm.completion", fake_completion)
    return calls


def fake_verify(claim, fact, prior_fact=None):
    return {"verdict": "supported", "difference": 0.0, "abstention_reason": None}


def run(monkeypatch, tmp_path, loaded=LOADED):
    patch_model(monkeypatch)
    return analyze_releases(loaded, verify=fake_verify, cache_dir=tmp_path)


def test_each_reported_claim_gets_a_card_with_its_citation(monkeypatch, tmp_path):
    result = run(monkeypatch, tmp_path)

    assert len(result["cards"]) == 3
    assert {card["verdict"] for card in result["cards"]} == {"supported"}
    sources = {card["claim_source"]["accession_number"] for card in result["cards"]}
    assert sources == {Q1_ACCESSION, Q2_ACCESSION}


def test_guidance_is_scored_and_tracked_across_releases(monkeypatch, tmp_path):
    result = run(monkeypatch, tmp_path)
    by_key = {}
    for entry in result["guidance"]:
        g = entry["guidance"]
        by_key.setdefault((g["guided_period_end"], g["metric"]), []).append(entry)

    second_quarter = by_key[("2026-07-31", "revenue")][0]
    assert second_quarter["outcome"] == "met"
    assert second_quarter["is_final"] is True

    third_quarter = by_key[("2026-10-31", "revenue")][0]
    assert third_quarter["outcome"] == "insufficient_evidence"

    full_year = by_key[("2027-01-31", "revenue")]
    assert [e["outcome"] for e in full_year] == ["withdrawn_superseded", "insufficient_evidence"]
    assert full_year[0]["superseded_by"] == Q2_ACCESSION
    assert full_year[1]["is_final"] is True


def test_release_details_are_reported(monkeypatch, tmp_path):
    result = run(monkeypatch, tmp_path)

    by_accession = {r["accession_number"]: r for r in result["releases"]}
    assert by_accession[Q2_ACCESSION]["period_end"] == "2026-07-31"
    assert by_accession[Q2_ACCESSION]["claims_found"] == 4
    assert by_accession[Q1_ACCESSION]["period_end"] == "2026-04-30"
    assert by_accession[Q1_ACCESSION]["claims_found"] == 3


def test_a_second_run_uses_the_saved_claims_and_makes_no_model_calls(monkeypatch, tmp_path):
    calls = patch_model(monkeypatch)

    first = analyze_releases(LOADED, verify=fake_verify, cache_dir=tmp_path)
    made_on_first_run = len(calls)
    second = analyze_releases(LOADED, verify=fake_verify, cache_dir=tmp_path)

    assert made_on_first_run == 2
    assert len(calls) == made_on_first_run
    assert first == second


def test_summary_counts_verdicts_and_guidance_outcomes(monkeypatch, tmp_path):
    summary = summarize(run(monkeypatch, tmp_path))

    assert summary == {
        "ticker": "CRM",
        "releases": 2,
        "reported_claims": {"supported": 3},
        "guidance": {"met": 1, "withdrawn_superseded": 1, "insufficient_evidence": 2},
    }


def test_no_releases_gives_empty_results(monkeypatch, tmp_path):
    empty = {**LOADED, "releases": []}

    result = run(monkeypatch, tmp_path, loaded=empty)

    assert result["cards"] == [] and result["guidance"] == [] and result["releases"] == []


def test_a_saved_run_is_readable_json(monkeypatch, tmp_path):
    result = run(monkeypatch, tmp_path)

    path = save_run(result, directory=tmp_path / "runs")

    assert path.name == "CRM.json"
    assert json.loads(path.read_text(encoding="utf-8"))["ticker"] == "CRM"


class FakeClient:
    def __init__(self, json_by_url, text_by_url):
        self.json_by_url = json_by_url
        self.text_by_url = text_by_url

    def get(self, url, use_cache=True):
        return self.json_by_url[url]

    def get_text(self, url, use_cache=True):
        return self.text_by_url[url]


def sec_fixture():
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
            "form": ["8-K", "8-K", "8-K"],
            "accessionNumber": [Q2_ACCESSION, Q1_ACCESSION, "0001108524-26-000100"],
            "filingDate": ["2026-08-26", "2026-05-27", "2026-04-01"],
            "primaryDocument": ["a.htm", "b.htm", "c.htm"],
            "items": ["2.02,9.01", "2.02,9.01", "5.02"],
        }}},
        f"{archive}/000110852426000187/index.json": {"directory": {"item": [
            {"name": "a.htm", "size": "29105"}, {"name": "crm-q2fy27xexhibit991.htm", "size": "594133"},
        ]}},
        f"{archive}/000110852426000125/index.json": {"directory": {"item": [{"name": "b.htm", "size": "28000"}]}},
    }
    text_by_url = {
        f"{archive}/000110852426000187/crm-q2fy27xexhibit991.htm":
            "<html><body><p>Revenue of $11.3 billion, up 11% Y/Y</p></body></html>",
    }
    return FakeClient(json_by_url, text_by_url)


def test_loading_a_company_follows_the_sec_chain_and_skips_releases_without_an_exhibit():
    loaded = load_company("crm", releases=4, client=sec_fixture())

    assert loaded["ticker"] == "CRM"
    assert loaded["cik"] == "0001108524"
    assert [r["accession_number"] for r in loaded["releases"]] == [Q2_ACCESSION]
    assert loaded["releases"][0]["text"] == "Revenue of $11.3 billion, up 11% Y/Y"
    assert loaded["releases"][0]["document_url"].endswith("crm-q2fy27xexhibit991.htm")


def test_loading_a_company_dedupes_repeated_facts_keeping_the_earliest_filing():
    loaded = load_company("CRM", client=sec_fixture())

    assert len(loaded["facts"]) == 1
    assert loaded["facts"][0]["accession_number"] == "0001108524-26-000190"
