Q2_ACCESSION = "0001108524-26-000187"
Q1_ACCESSION = "0001108524-26-000125"
Q2_URL = "https://www.sec.gov/Archives/edgar/data/1108524/000110852426000187/crm-q2fy27xexhibit991.htm"
Q1_URL = "https://www.sec.gov/Archives/edgar/data/1108524/000110852426000125/crm-q1fy27xexhibit991.htm"


def fact(accession, start, end, value, filed, form="10-Q"):
    return {
        "accession_number": accession, "form": form,
        "raw_tag": "RevenueFromContractWithCustomerExcludingAssessedTax", "value": value, "unit": "USD",
        "start_date": start, "end_date": end, "filed_date": filed,
    }


FILED_Q2 = fact("0001108524-26-000190", "2026-05-01", "2026-07-31", 11345000000, "2026-08-27")
PRIOR_Q2 = fact("0001108524-25-000090", "2025-05-01", "2025-07-31", 10236000000, "2025-08-27")
FILED_Q1 = fact("0001108524-26-000130", "2026-02-01", "2026-04-30", 11133000000, "2026-05-28")


def source(accession, url, start, end, excerpt):
    return {"document_url": url, "accession_number": accession, "start": start, "end": end, "excerpt": excerpt}


def claim(quote, metric, value, period_end):
    return {
        "quote": quote, "claim_type": "reported", "metric": metric, "value_low": value, "value_high": value,
        "basis": "GAAP", "basis_assumed": True, "period_end": period_end,
    }


RULES = ["basis not stated in the quote; assumed GAAP", "period end read from the release's opening paragraph"]
Q2_QUOTE = "Revenue of $11.3 billion, up 11% Y/Y"
Q1_QUOTE = "First quarter revenue of $11.1 billion"
Q4_QUOTE = "Fourth quarter revenue of $11.2 billion, up 12% Y/Y"

CARDS = [
    {"verdict": "supported", "difference": 0.003966505, "abstention_reason": None,
     "accepted_range": {"low": 11250000000.0, "high": 11350000000.0}, "stated_precision": "to the nearest $0.1 billion",
     "claim": claim(Q2_QUOTE, "revenue", 11.3e9, "2026-07-31"),
     "claim_source": source(Q2_ACCESSION, Q2_URL, 112, 148, Q2_QUOTE),
     "filed_fact": FILED_Q2, "prior_fact": None, "rules_applied": RULES},
    {"verdict": "supported", "difference": 0.1656897, "abstention_reason": None,
     "accepted_range": {"low": 10.5, "high": 11.5}, "stated_precision": "to the nearest 1%",
     "claim": claim(Q2_QUOTE, "revenue_growth", 11.0, "2026-07-31"),
     "claim_source": source(Q2_ACCESSION, Q2_URL, 112, 148, Q2_QUOTE),
     "filed_fact": FILED_Q2, "prior_fact": PRIOR_Q2, "rules_applied": RULES},
    {"verdict": "supported", "difference": 0.0029641, "abstention_reason": None,
     "accepted_range": {"low": 11050000000.0, "high": 11150000000.0}, "stated_precision": "to the nearest $0.1 billion",
     "claim": claim(Q1_QUOTE, "revenue", 11.1e9, "2026-04-30"),
     "claim_source": source(Q1_ACCESSION, Q1_URL, 95, 133, Q1_QUOTE),
     "filed_fact": FILED_Q1, "prior_fact": None, "rules_applied": RULES},
    {"verdict": "insufficient_evidence", "difference": None,
     "abstention_reason": "no filed quarter revenue figure found for the period ending 2026-01-31",
     "claim": claim(Q4_QUOTE, "revenue", 11.2e9, "2026-01-31"),
     "claim_source": source("0001108524-26-000056", Q1_URL, 80, 130, Q4_QUOTE),
     "filed_fact": None, "prior_fact": None, "rules_applied": RULES},
]


def statement(quote, metric, low, high, kind, end, issued, accession, url, outcome, **extra):
    base = {
        "outcome": outcome, "difference": None, "reason": None,
        "guidance": {
            "quote": quote, "metric": metric, "low": low, "high": high, "basis": "GAAP",
            "issued_in_period_ending": issued, "guided_period_kind": kind, "guided_period_end": end,
            "accepted_low": None, "accepted_high": None,
        },
        "guidance_source": source(accession, url, 400, 400 + len(quote), quote),
        "actual": None, "rules_applied": ["basis not stated in the quote; assumed GAAP"],
        "individual_outcome": outcome, "is_final": True, "superseded_by": None,
    }
    base.update(extra)
    return base


MET = statement(
    "Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion", "revenue",
    11.27e9, 11.35e9, "quarter", "2026-07-31", "2026-04-30", Q1_ACCESSION, Q1_URL, "met", difference=0.0,
    actual={"value": 11345000000.0, "fact": FILED_Q2, "prior_fact": None},
)
MET["guidance"].update(accepted_low=11265000000.0, accepted_high=11355000000.0)

GUIDANCE = [
    MET,
    statement("Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion", "revenue",
              11.42e9, 11.5e9, "quarter", "2026-10-31", "2026-07-31", Q2_ACCESSION, Q2_URL, "insufficient_evidence",
              reason="no filed quarter revenue figure for the period ending 2026-10-31 yet"),
    statement("Initiates full year FY27 revenue guidance of $45.9 billion to $46.2 billion", "revenue",
              45.9e9, 46.2e9, "year", "2027-01-31", "2026-04-30", Q1_ACCESSION, Q1_URL, "withdrawn_superseded",
              reason="replaced by later guidance", individual_outcome="insufficient_evidence", is_final=False,
              superseded_by=Q2_ACCESSION),
    statement("Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion", "revenue",
              46.1e9, 46.4e9, "year", "2027-01-31", "2026-07-31", Q2_ACCESSION, Q2_URL, "insufficient_evidence",
              reason="no filed year revenue figure for the period ending 2027-01-31 yet"),
    statement("We are well on our way to $63 billion in revenue in FY30", "revenue",
              63e9, 63e9, "year", "2030-01-31", "2026-01-31", Q1_ACCESSION, Q1_URL, "insufficient_evidence",
              reason="no filed year revenue figure for the period ending 2030-01-31 yet"),
]

CLEAN_RUN = {
    "extraction_mode": "full", "releases_total": 2, "releases_processed": 2, "releases_partial": 0, "releases_failed": 0,
    "releases_skipped": 0, "claims_extracted": 9, "reported_claims": {"supported": 3, "insufficient_evidence": 1},
    "guidance": {"met": 1}, "failures": [], "skipped": [],
}

RESULT = {
    "ticker": "CRM",
    "cik": "0001108524",
    "data": {"mode": "live", "snapshot_id": None, "ttl_hours": 24.0, "sources": []},
    "run": CLEAN_RUN,
    "releases": [
        {"filing_date": "2026-08-26", "accession_number": Q2_ACCESSION, "document_url": Q2_URL,
         "period_end": "2026-07-31", "claims_found": 6, "status": "ok"},
        {"filing_date": "2026-05-27", "accession_number": Q1_ACCESSION, "document_url": Q1_URL,
         "period_end": "2026-04-30", "claims_found": 5, "status": "ok"},
    ],
    "cards": CARDS,
    "guidance": GUIDANCE,
}

PROBLEM_RUN = {
    **CLEAN_RUN, "releases_total": 4, "releases_failed": 1, "releases_skipped": 1,
    "failures": [{"accession_number": "0001108524-26-000056", "filing_date": "2026-02-25", "stage": "extraction", "passage": 2,
                  "kind": "transient", "message": "model down", "attempts": 3, "retryable": True}],
    "skipped": [{"accession_number": "0001108524-25-000300", "filing_date": "2025-11-26", "reason": "no press release exhibit (EX-99) found in the filing"}],
}
RESULT_WITH_PROBLEMS = {**RESULT, "run": PROBLEM_RUN}
SNAPSHOT_RESULT = {**RESULT, "data": {"mode": "snapshot", "snapshot_id": "run-2026-12-01", "ttl_hours": 24.0, "sources": []}}
OLD_FORMAT_RESULT = {key: value for key, value in RESULT.items() if key not in ("run", "data")}
OLD_FORMAT_RESULT["cards"] = [{k: v for k, v in card.items() if k not in ("accepted_range", "stated_precision")} for card in CARDS]
OLD_FORMAT_RESULT["guidance"] = [
    {**item, "guidance": {k: v for k, v in item["guidance"].items() if k not in ("accepted_low", "accepted_high")}} for item in GUIDANCE
]
