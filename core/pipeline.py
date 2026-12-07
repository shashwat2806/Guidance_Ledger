import json
from collections import Counter
from pathlib import Path

from core.extraction.cache import CACHE_DIR, cached_claims
from core.extraction.claims import extract_claims
from core.extraction.periods import release_period_end
from core.guidance.scoring import score_guidance
from core.guidance.tracker import track_guidance
from core.ingestion.company_index import resolve_cik
from core.ingestion.exhibits import document_url, fetch_exhibit_text
from core.ingestion.filings import (
    fetch_filing_documents,
    fetch_filings,
    find_press_release_exhibit,
    is_earnings_related,
    list_8k_filings,
)
from core.ingestion.sec_client import SECClient
from core.ingestion.xbrl import dedupe_facts, extract_revenue_facts, fetch_company_facts
from core.verification.evidence import build_evidence_card
from core.verification.matching import match_facts
from core.verification.verifier import verify_claim

EXTRACTION_CHARS = 5000
RUNS_DIR = Path("cache/runs")


def load_company(ticker, releases=4, client=None):
    client = client or SECClient()
    cik = resolve_cik(ticker, client=client)
    facts = dedupe_facts(extract_revenue_facts(fetch_company_facts(cik, client=client)))
    filings = [f for f in list_8k_filings(fetch_filings(cik, client=client)) if is_earnings_related(f)][:releases]

    loaded = []
    for filing in filings:
        accession = filing["accession_number"]
        exhibit = find_press_release_exhibit(fetch_filing_documents(cik, accession, client=client))
        if exhibit is None:
            continue
        url = document_url(cik, accession, exhibit)
        loaded.append({
            "filing_date": filing["filing_date"],
            "accession_number": accession,
            "document_url": url,
            "text": fetch_exhibit_text(url, client=client),
        })
    return {"ticker": ticker.upper(), "cik": cik, "facts": facts, "releases": loaded}


def analyze_releases(loaded, extractor=extract_claims, verify=verify_claim, cache_dir=CACHE_DIR):
    facts = loaded["facts"]
    cards = []
    guidance = []
    releases = []

    for release in loaded["releases"]:
        text = release["text"]
        accession = release["accession_number"]
        source = {"document_url": release["document_url"], "accession_number": accession}
        release_end = release_period_end(text)
        claims = cached_claims(
            accession, text[:EXTRACTION_CHARS], extractor,
            variant=f"first{EXTRACTION_CHARS}", cache_dir=cache_dir,
        )

        for claim in claims:
            if claim.claim_type == "reported":
                fact, prior = match_facts(claim, facts)
                cards.append(build_evidence_card(claim, text, source, fact, prior_fact=prior, verify=verify))
            else:
                guidance.append(score_guidance(claim, text, source, release_end, facts))

        releases.append({
            "filing_date": release["filing_date"],
            "accession_number": accession,
            "document_url": release["document_url"],
            "period_end": release_end,
            "claims_found": len(claims),
        })

    return {
        "ticker": loaded["ticker"],
        "cik": loaded["cik"],
        "releases": releases,
        "cards": cards,
        "guidance": track_guidance(guidance),
    }


def analyze_company(ticker, releases=4, client=None, extractor=extract_claims, verify=verify_claim):
    return analyze_releases(load_company(ticker, releases=releases, client=client), extractor=extractor, verify=verify)


def summarize(result):
    return {
        "ticker": result["ticker"],
        "releases": len(result["releases"]),
        "reported_claims": dict(Counter(card["verdict"] for card in result["cards"])),
        "guidance": dict(Counter(item["outcome"] for item in result["guidance"])),
    }


def save_run(result, directory=RUNS_DIR):
    path = Path(directory) / f"{result['ticker']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return path
