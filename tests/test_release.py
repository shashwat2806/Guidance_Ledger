import json

import pytest

from core.extraction.claims import ExtractionError, RawExtraction
from core.extraction.release import dedupe_claims, extract_release

FILLER = "The company held a conference call to discuss the results with analysts and investors today. " * 6
OPENING = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "
Q3 = "Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion, up 11% - 12% Y/Y."
FY = "Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion, up 11% - 12% Y/Y."
TEXT = OPENING + FILLER * 15 + Q3 + " " + FILLER * 15 + FY + " " + FILLER * 15


def item(quote, low, high, claim_type="guidance"):
    return {"claim_quote": quote.rstrip("."), "claim_type": claim_type, "metric": "revenue", "value_low": low, "value_high": high,
            "period_end": None, "extraction_confidence": 0.9}


class FindsQuotes:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, chunk):
        self.calls.append(chunk)
        if self.fail_on and self.fail_on in chunk:
            raise ExtractionError("model down", kind="transient", attempts=3)
        items = []
        if Q3.rstrip(".") in chunk:
            items.append(item(Q3, 11420000000, 11500000000))
        if FY.rstrip(".") in chunk:
            items.append(item(FY, 46100000000, 46400000000))
        return RawExtraction(raw=json.dumps(items), model="m", attempts=1)


@pytest.fixture(autouse=True)
def stable_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)


def run(tmp_path, requester=None, **kwargs):
    return extract_release(TEXT, "0001-26-1", requester or FindsQuotes(), tmp_path, size=2000, overlap=300, **kwargs)


def test_claims_far_beyond_the_first_five_thousand_characters_are_found(tmp_path):
    result = run(tmp_path)

    assert {c.value_high for c in result.claims} == {11500000000, 46400000000}
    assert min(c.source_start for c in result.claims) > 5000


def test_every_span_points_at_its_quote_in_the_whole_release(tmp_path):
    result = run(tmp_path)

    for claim in result.claims:
        assert TEXT[claim.source_start:claim.source_end] == claim.claim_quote


def test_every_claim_records_the_passage_it_came_from(tmp_path):
    result = run(tmp_path)

    for claim in result.claims:
        assert claim.passage_start <= claim.source_start and claim.source_end <= claim.passage_end
        assert claim.passage_id is not None
        assert any(p["id"] == claim.passage_id for p in result.passages)


def test_a_sentence_seen_in_overlapping_passages_is_kept_once(tmp_path):
    result = run(tmp_path)

    assert len(result.claims) == 2


def test_the_head_mode_reads_only_the_first_five_thousand_characters(tmp_path):
    result = run(tmp_path, mode="head")

    assert result.claims == []
    assert len(result.passages) == 1 and result.passages[0]["end"] == 5000


def test_a_second_run_is_served_from_the_saved_raw_replies(tmp_path):
    requester = FindsQuotes()
    first = run(tmp_path, requester)
    made = len(requester.calls)

    second = run(tmp_path, requester)

    assert len(requester.calls) == made
    assert second.cache_hits == len(second.passages)
    assert [c.model_dump() for c in first.claims] == [c.model_dump() for c in second.claims]


def test_a_failed_passage_does_not_stop_the_other_passages(tmp_path):
    result = run(tmp_path, FindsQuotes(fail_on="third quarter FY27"))

    assert result.status == "partial"
    assert {c.value_high for c in result.claims} == {46400000000}
    assert len(result.failures) >= 1
    assert result.failures[0]["kind"] == "transient" and result.failures[0]["retryable"]


def test_when_every_passage_fails_the_release_is_failed_and_empty(tmp_path):
    result = run(tmp_path, FindsQuotes(fail_on="company"))

    assert result.status == "failed"
    assert result.claims == []


def test_a_clean_release_reports_ok(tmp_path):
    assert run(tmp_path).status == "ok"


def test_empty_text_gives_an_empty_result(tmp_path):
    result = extract_release("", "a", FindsQuotes(), tmp_path)

    assert result.status == "empty" and result.claims == []


def test_duplicates_keep_the_number_verified_copy():
    from core.extraction.claims import ExtractedClaim

    base = dict(claim_quote="x", claim_type="reported", metric="revenue", value_low=1e9, value_high=1e9,
                source_start=10, source_end=20, extraction_confidence=0.5)
    unverified = ExtractedClaim(**base, numbers_verified=False)
    verified = ExtractedClaim(**base, numbers_verified=True)

    assert dedupe_claims([unverified, verified])[0].numbers_verified is True


def test_distinct_sentences_with_equal_values_are_not_merged():
    from core.extraction.claims import ExtractedClaim

    first = ExtractedClaim(claim_quote="x", claim_type="guidance", metric="revenue_growth", value_low=11, value_high=12,
                           source_start=10, source_end=40, extraction_confidence=0.9)
    second = first.model_copy(update={"claim_quote": "y", "source_start": 9000, "source_end": 9030})

    assert len(dedupe_claims([first, second])) == 2


def test_claims_without_a_span_are_deduplicated_by_their_quote():
    from core.extraction.claims import ExtractedClaim

    unlocated = ExtractedClaim(claim_quote="same words", claim_type="reported", metric="revenue", value_low=1e9, value_high=1e9,
                               extraction_confidence=0.5)

    assert len(dedupe_claims([unlocated, unlocated])) == 1


def test_the_release_period_is_applied_to_claims_from_later_passages(tmp_path):
    reported = "Revenue of $11.3 billion, up 11% Y/Y."
    text = OPENING + FILLER * 15 + reported + " " + FILLER * 5

    def requester(chunk):
        items = [item(reported, 11300000000, 11300000000, "reported")] if reported.rstrip(".") in chunk else []
        return RawExtraction(raw=json.dumps(items), model="m", attempts=1)

    result = extract_release(text, "a", requester, tmp_path, size=1000, overlap=200)

    assert result.claims[0].period_end == "2026-07-31"
    assert result.claims[0].passage_id > 0
