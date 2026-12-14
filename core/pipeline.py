import json
import logging
import os
from collections import Counter
from pathlib import Path

import httpx

from core.extraction.cache import CACHE_DIR
from core.extraction.claims import request_claims
from core.extraction.periods import release_context
from core.extraction.release import extract_release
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
from core.ingestion.sec_store import SnapshotError, StaleDataError, make_sec_client
from core.ingestion.xbrl import dedupe_facts, extract_revenue_facts, fetch_company_facts
from core.verification.checker import check_claim
from core.verification.evidence import build_evidence_card
from core.verification.matching import match_facts

logger = logging.getLogger(__name__)

RUNS_DIR = Path("cache/runs")
DOWNLOAD_ERRORS = (httpx.HTTPError, RuntimeError, ValueError, StaleDataError, SnapshotError)


def load_company(ticker, releases=4, client=None):
    client = client or make_sec_client()
    cik = resolve_cik(ticker, client=client)
    facts = dedupe_facts(extract_revenue_facts(fetch_company_facts(cik, client=client)))
    filings = [f for f in list_8k_filings(fetch_filings(cik, client=client)) if is_earnings_related(f)][:releases]

    loaded, skipped = [], []
    for filing in filings:
        accession = filing["accession_number"]
        try:
            exhibit = find_press_release_exhibit(fetch_filing_documents(cik, accession, client=client))
            if exhibit is None:
                skipped.append(_skip(filing, "no press release exhibit (EX-99) found in the filing"))
                continue
            url = document_url(cik, accession, exhibit)
            text = fetch_exhibit_text(url, client=client)
        except DOWNLOAD_ERRORS as exc:
            logger.error("skipping release %s: %s", accession, exc)
            skipped.append(_skip(filing, f"could not download the press release: {exc}"))
            continue
        loaded.append({"filing_date": filing["filing_date"], "accession_number": accession, "document_url": url, "text": text})

    return {
        "ticker": ticker.upper(),
        "cik": cik,
        "facts": facts,
        "releases": loaded,
        "skipped": skipped,
        "data": client.data_version() if hasattr(client, "data_version") else {"mode": "unmanaged"},
    }


def analyze_releases(loaded, requester=request_claims, verify=check_claim, cache_dir=CACHE_DIR, mode=None, checkpoint=None):
    mode = mode or os.environ.get("EXTRACTION_MODE", "full")
    facts = loaded["facts"]
    state = {"cards": [], "guidance": [], "releases": [], "failures": [], "claims": 0}

    for release in loaded["releases"]:
        entry = _entry(release, mode)
        try:
            _process(release, entry, state, facts, requester, verify, cache_dir, mode)
        except Exception as exc:
            logger.exception("release %s failed while processing", release["accession_number"])
            entry["status"] = "failed"
            state["failures"].append(_failure(release, "processing", "unexpected", f"{type(exc).__name__}: {exc}", 0, False))
        state["releases"].append(entry)
        if checkpoint is not None:
            checkpoint(_result(loaded, state, mode))

    return _result(loaded, state, mode)


def analyze_company(ticker, releases=4, client=None, requester=request_claims, verify=check_claim, mode=None, checkpoint=None):
    loaded = load_company(ticker, releases=releases, client=client)
    return analyze_releases(loaded, requester=requester, verify=verify, mode=mode, checkpoint=checkpoint)


def summarize(result):
    return {
        "ticker": result["ticker"],
        "releases": len(result["releases"]),
        "reported_claims": dict(Counter(card["verdict"] for card in result["cards"])),
        "guidance": dict(Counter(item["outcome"] for item in result["guidance"])),
    }


def format_run_report(result):
    run = result["run"]
    lines = [
        f"{result['ticker']}: {run['releases_total']} releases found, {run['releases_processed']} processed, "
        f"{run['releases_partial']} partial, {run['releases_failed']} failed, {run['releases_skipped']} skipped",
        f"claims extracted: {run['claims_extracted']}",
        f"reported-claim verdicts: {run['reported_claims'] or 'none'}",
        f"guidance outcomes: {run['guidance'] or 'none'}",
    ]
    for failure in run["failures"]:
        retry = "retry later" if failure["retryable"] else "will not succeed on retry"
        lines.append(f"FAILED {failure['accession_number']} ({failure['stage']}, {failure['kind']}, {failure['attempts']} attempts, {retry}): {failure['message']}")
    for skipped in run["skipped"]:
        lines.append(f"SKIPPED {skipped['accession_number']}: {skipped['reason']}")
    return "\n".join(lines)


def save_run(result, directory=RUNS_DIR):
    path = Path(directory) / f"{result['ticker']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    os.replace(temporary, path)
    return path


def _process(release, entry, state, facts, requester, verify, cache_dir, mode):
    text = release["text"]
    accession = release["accession_number"]
    source = {"document_url": release["document_url"], "accession_number": accession}
    context = release_context(text)
    entry["period_end"] = context.period_end

    extraction = extract_release(text, accession, requester=requester, cache_dir=cache_dir, mode=mode)
    entry.update(
        status=extraction.status,
        claims_found=len(extraction.claims),
        passages=len(extraction.passages),
        passages_failed=sum(1 for p in extraction.passages if p["status"] == "failed"),
        cache_hits=extraction.cache_hits,
        passage_reports=extraction.passages,
    )
    for failure in extraction.failures:
        state["failures"].append(_failure(release, "extraction", failure["kind"], failure["message"], failure["attempts"], failure["retryable"], failure["passage"]))

    for claim in extraction.claims:
        if claim.claim_type == "reported":
            fact, prior = match_facts(claim, facts)
            state["cards"].append(build_evidence_card(claim, text, source, fact, prior_fact=prior, verify=verify))
        else:
            state["guidance"].append(score_guidance(claim, text, source, context.period_end, facts))
    state["claims"] += len(extraction.claims)


def _entry(release, mode):
    return {
        "filing_date": release["filing_date"],
        "accession_number": release["accession_number"],
        "document_url": release["document_url"],
        "period_end": None,
        "status": "pending",
        "claims_found": 0,
        "passages": 0,
        "passages_failed": 0,
        "cache_hits": 0,
        "extraction_mode": mode,
    }


def _failure(release, stage, kind, message, attempts, retryable, passage=None):
    return {
        "accession_number": release["accession_number"],
        "filing_date": release["filing_date"],
        "stage": stage,
        "passage": passage,
        "kind": kind,
        "message": message,
        "attempts": attempts,
        "retryable": retryable,
    }


def _skip(filing, reason):
    return {"accession_number": filing["accession_number"], "filing_date": filing["filing_date"], "reason": reason}


def _result(loaded, state, mode):
    statuses = Counter(entry["status"] for entry in state["releases"])
    skipped = loaded.get("skipped", [])
    guidance = track_guidance(state["guidance"])
    return {
        "ticker": loaded["ticker"],
        "cik": loaded["cik"],
        "releases": list(state["releases"]),
        "cards": list(state["cards"]),
        "guidance": guidance,
        "data": loaded.get("data"),
        "run": {
            "extraction_mode": mode,
            "releases_total": len(loaded["releases"]) + len(skipped),
            "releases_processed": statuses["ok"] + statuses["empty"],
            "releases_partial": statuses["partial"],
            "releases_failed": statuses["failed"],
            "releases_skipped": len(skipped),
            "claims_extracted": state["claims"],
            "reported_claims": dict(Counter(card["verdict"] for card in state["cards"])),
            "guidance": dict(Counter(item["outcome"] for item in guidance)),
            "failures": list(state["failures"]),
            "skipped": list(skipped),
        },
    }
