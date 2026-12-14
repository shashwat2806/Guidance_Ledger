import json

import litellm
import pytest
from pydantic import ValidationError

from core.extraction import claims as claims_module
from core.extraction.basis import BasisDecision
from core.extraction.claims import (
    ExtractedClaim,
    ExtractionError,
    extract_claims,
    parse_claims,
    postprocess_claims,
    request_claims,
)

RELEASE = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeResponse:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]


def claim_json(**overrides):
    base = {
        "claim_quote": "Revenue of $11.3 billion",
        "claim_type": "reported",
        "metric": "revenue",
        "value_low": 11300000000,
        "value_high": 11300000000,
        "comparison_basis": "GAAP",
        "period_end": "2026-07-31",
        "extraction_confidence": 0.95,
    }
    base.update(overrides)
    return base


VALID_CLAIM_JSON = json.dumps([claim_json()])
HEADLINE = "Revenue of $11.3 billion, up 11% Y/Y and in CC, including $456 million Informatica contribution"


def patch_completion(monkeypatch, responses):
    calls = []

    def fake_completion(**kwargs):
        calls.append(kwargs)
        reply = responses[min(len(calls) - 1, len(responses) - 1)]
        if isinstance(reply, Exception):
            raise reply
        return FakeResponse(reply)

    monkeypatch.setattr("core.extraction.claims.litellm.completion", fake_completion)
    return calls


def extract_one(monkeypatch, text="some press release text", **overrides):
    patch_completion(monkeypatch, [json.dumps([claim_json(**overrides)])])
    return extract_claims(text)[0]


def provider_error(kind, message="boom"):
    return getattr(litellm.exceptions, kind)(message=message, llm_provider="groq", model="test-model")


def test_extracted_claim_requires_at_least_one_value():
    with pytest.raises(ValidationError):
        ExtractedClaim(claim_quote="some claim", metric="revenue", extraction_confidence=0.9)


def test_extracted_claim_rejects_unknown_metric():
    with pytest.raises(ValidationError):
        ExtractedClaim(claim_quote="some claim", metric="operating_margin", value_low=1, extraction_confidence=0.9)


def test_extracted_claim_rejects_confidence_out_of_range():
    with pytest.raises(ValidationError):
        ExtractedClaim(claim_quote="some claim", metric="revenue", value_low=1, extraction_confidence=1.5)


def test_extract_claims_succeeds_on_first_valid_response(monkeypatch):
    patch_completion(monkeypatch, [VALID_CLAIM_JSON])

    claims = extract_claims("some press release text")

    assert len(claims) == 1
    assert claims[0].metric == "revenue"
    assert claims[0].value_low == 11300000000


def test_extract_claims_retries_after_malformed_response(monkeypatch):
    calls = patch_completion(monkeypatch, ["not valid json at all", VALID_CLAIM_JSON])

    claims = extract_claims("some press release text")

    assert len(calls) == 2
    assert len(claims) == 1
    assert "failed validation" in calls[1]["messages"][0]["content"]


def test_extract_claims_raises_after_exhausting_retries(monkeypatch):
    patch_completion(monkeypatch, ["still not valid json"])

    with pytest.raises(RuntimeError):
        extract_claims("some press release text", max_retries=2)


def test_extract_claims_waits_and_retries_on_rate_limit(monkeypatch):
    calls = patch_completion(monkeypatch, [provider_error("RateLimitError"), VALID_CLAIM_JSON])
    sleeps = []
    monkeypatch.setattr("core.extraction.claims.time.sleep", lambda s: sleeps.append(s))

    claims = extract_claims("some press release text")

    assert len(calls) == 2
    assert len(sleeps) == 1
    assert len(claims) == 1
    assert "failed validation" not in calls[1]["messages"][0]["content"]


def test_extract_claims_passes_reasoning_effort_when_configured(monkeypatch):
    calls = patch_completion(monkeypatch, [VALID_CLAIM_JSON])
    monkeypatch.setenv("LLM_REASONING_EFFORT", "low")

    extract_claims("some press release text")

    assert calls[0]["reasoning_effort"] == "low"
    assert calls[0]["reasoning_format"] == "parsed"


def test_extract_claims_omits_reasoning_params_when_not_configured(monkeypatch):
    calls = patch_completion(monkeypatch, [VALID_CLAIM_JSON])
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)

    extract_claims("some press release text")

    assert "reasoning_effort" not in calls[0]


def test_extract_claims_rejects_revenue_not_in_full_dollars_and_retries(monkeypatch):
    wrong_scale = json.dumps([claim_json(value_low=11.3, value_high=11.3)])
    calls = patch_completion(monkeypatch, [wrong_scale, VALID_CLAIM_JSON])

    claims = extract_claims("some press release text")

    assert len(calls) == 2
    assert "full dollars" in calls[1]["messages"][0]["content"]
    assert claims[0].value_low == 11300000000


def test_extract_claims_requires_claim_type_and_retries(monkeypatch):
    item = claim_json()
    del item["claim_type"]
    calls = patch_completion(monkeypatch, [json.dumps([item]), VALID_CLAIM_JSON])

    claims = extract_claims("some press release text")

    assert len(calls) == 2
    assert "claim_type" in calls[1]["messages"][0]["content"]
    assert claims[0].claim_type == "reported"


def test_extract_claims_keeps_guidance_separate_from_reported(monkeypatch):
    mixed = json.dumps([
        claim_json(),
        claim_json(
            claim_quote="Raises full year revenue guidance to $46.1 billion to $46.4 billion",
            claim_type="guidance",
            value_low=46100000000,
            value_high=46400000000,
            period_end=None,
        ),
    ])
    patch_completion(monkeypatch, [mixed])

    claims = extract_claims("some press release text")

    assert [c.claim_type for c in claims] == ["reported", "guidance"]


def test_extract_claims_retries_on_pydantic_validation_error(monkeypatch):
    bad_metric = json.dumps([claim_json(metric="operating_margin")])
    calls = patch_completion(monkeypatch, [bad_metric, VALID_CLAIM_JSON])

    claims = extract_claims("some press release text")

    assert len(calls) == 2
    assert len(claims) == 1


def test_growth_claims_are_not_subject_to_the_dollar_check(monkeypatch):
    growth = json.dumps([claim_json(claim_quote="up 11% Y/Y", metric="revenue_growth", value_low=11.0, value_high=11.0)])
    calls = patch_completion(monkeypatch, [growth])

    claims = extract_claims("some press release text")

    assert len(calls) == 1
    assert claims[0].metric == "revenue_growth"
    assert claims[0].value_low == 11.0


def test_basis_is_assumed_gaap_only_when_the_release_has_no_non_gaap_version(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote=HEADLINE, comparison_basis=None)

    assert claim.comparison_basis == "GAAP"
    assert claim.basis_assumed is True
    assert claim.basis_source == "no_non_gaap_variant"


def test_basis_is_gaap_without_assumption_when_quote_says_gaap(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="GAAP revenue of $11.3 billion", comparison_basis=None)

    assert claim.comparison_basis == "GAAP"
    assert claim.basis_assumed is False


@pytest.mark.parametrize("quote", [
    "Non-GAAP revenue of $11.3 billion",
    "Revenue grew 12% in constant currency",
    "Organic revenue growth of 7%",
    "Revenue excluding Informatica grew 7%",
    "Pro forma revenue of $11.3 billion",
])
def test_basis_is_non_gaap_for_qualifier_phrases(monkeypatch, quote):
    claim = extract_one(monkeypatch, claim_quote=quote, comparison_basis=None)

    assert claim.comparison_basis == "non-GAAP"
    assert claim.basis_assumed is False


def test_adjusted_is_its_own_basis(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="Adjusted revenue of $11.3 billion", comparison_basis=None)

    assert claim.comparison_basis == "adjusted"


def test_models_basis_label_is_ignored_in_favor_of_the_quote(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote=HEADLINE, comparison_basis="non-GAAP")

    assert claim.comparison_basis == "GAAP"
    assert claim.basis_assumed is True


def test_basis_is_unknown_when_the_release_also_reports_a_non_gaap_version(monkeypatch):
    release = RELEASE + "Revenue of $11.3 billion. Non-GAAP revenue was $11.4 billion."

    claim = extract_one(monkeypatch, text=release, claim_quote="Revenue of $11.3 billion", comparison_basis="GAAP")

    assert claim.comparison_basis == "unknown"
    assert claim.basis_assumed is False


def test_gaap_and_non_gaap_column_headers_do_not_make_a_claim_non_gaap(monkeypatch):
    quote = "Full Year FY27 Guidance GAAP Non-GAAP (1) Revenue $46.1 - $46.4 billion"

    claim = extract_one(monkeypatch, claim_quote=quote, comparison_basis=None)

    assert claim.comparison_basis == "GAAP"
    assert claim.basis_assumed is True


def test_a_change_to_guidance_is_not_taken_as_a_revenue_level(monkeypatch):
    items = [
        claim_json(claim_quote="Raises FY27 revenue guidance by $200M", claim_type="guidance",
                   value_low=200000000, value_high=200000000),
        claim_json(claim_quote="Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion",
                   claim_type="guidance", value_low=46100000000, value_high=46400000000),
    ]
    patch_completion(monkeypatch, [json.dumps(items)])

    claims = extract_claims("some press release text")

    assert [c.value_high for c in claims] == [46400000000]


def test_a_billion_dollar_change_is_recognized_too(monkeypatch):
    item = claim_json(claim_quote="Lowers revenue guidance by $1.5 billion", claim_type="guidance",
                      value_low=1500000000, value_high=1500000000)
    patch_completion(monkeypatch, [json.dumps([item])])

    assert extract_claims("some press release text") == []


def test_a_level_stated_beside_a_change_is_kept(monkeypatch):
    item = claim_json(
        claim_quote="Raises full year FY27 revenue guidance by $100 million, now expects revenue of $46.1 billion to $46.4 billion",
        claim_type="guidance", value_low=46100000000, value_high=46400000000,
    )
    patch_completion(monkeypatch, [json.dumps([item])])

    assert len(extract_claims("some press release text")) == 1


def test_growth_stated_with_by_is_not_mistaken_for_a_change_amount(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="Revenue grew by 11% Y/Y", metric="revenue_growth", value_low=11.0, value_high=11.0)

    assert claim.numbers_verified is True


def test_temperature_is_passed_when_configured(monkeypatch):
    calls = patch_completion(monkeypatch, [VALID_CLAIM_JSON])
    monkeypatch.setenv("LLM_TEMPERATURE", "0")

    extract_claims("some press release text")

    assert calls[0]["temperature"] == 0.0


def test_temperature_is_left_out_when_not_configured(monkeypatch):
    calls = patch_completion(monkeypatch, [VALID_CLAIM_JSON])
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)

    extract_claims("some press release text")

    assert "temperature" not in calls[0]


def test_a_value_the_model_invented_is_flagged_not_verified(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="Revenue of $11.3 billion", value_low=12000000000, value_high=12000000000)

    assert claim.numbers_verified is False
    assert "does not appear" in claim.number_check
    assert claim.number_evidence is None


def test_a_value_with_the_wrong_scale_is_not_verified_by_a_threshold_alone(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="Revenue of $11.3 billion", value_low=1130000000, value_high=1130000000)

    assert claim.numbers_verified is False


def test_a_value_that_appears_in_the_quote_is_verified_and_replaced_by_the_parsed_figure(monkeypatch):
    claim = extract_one(monkeypatch, claim_quote="Revenue of $11.3 billion", value_low=11300000000.0000001, value_high=11300000000.0000001)

    assert claim.numbers_verified is True
    assert claim.value_low == 11300000000.0 and claim.value_high == 11300000000.0
    assert claim.number_evidence["low"]["decimals"] == 1
    assert claim.number_evidence["low"]["scale"] == 10**9


def test_a_guidance_range_is_verified_with_each_ends_own_precision(monkeypatch):
    claim = extract_one(
        monkeypatch, claim_quote="Initiates revenue guidance of $11.42 billion to $11.5 billion", claim_type="guidance",
        value_low=11420000000, value_high=11500000000, period_end=None,
    )

    assert claim.numbers_verified is True
    assert (claim.number_evidence["low"]["decimals"], claim.number_evidence["high"]["decimals"]) == (2, 1)


def test_a_percentage_figure_is_verified_against_percentages_only(monkeypatch):
    ok = extract_one(monkeypatch, claim_quote="up 11% Y/Y", metric="revenue_growth", value_low=11.0, value_high=11.0)
    bad = extract_one(monkeypatch, claim_quote="up 11% Y/Y", metric="revenue_growth", value_low=12.0, value_high=12.0)

    assert ok.numbers_verified is True and bad.numbers_verified is False


def test_a_current_period_claim_takes_the_release_period(monkeypatch):
    claim = extract_one(monkeypatch, text=RELEASE + "Revenue of $11.3 billion", period_end="2026-07-31")

    assert claim.period_end == "2026-07-31"
    assert claim.period_from_release is True
    assert claim.period_source == "release_period"


def test_a_future_period_from_the_model_is_replaced_for_a_current_claim(monkeypatch):
    claim = extract_one(monkeypatch, text=RELEASE + "Revenue of $11.3 billion", period_end="2027-01-31")

    assert claim.period_end == "2026-07-31"
    assert claim.model_period_end == "2027-01-31"


def test_a_historical_comparison_figure_is_not_given_the_release_period(monkeypatch):
    quote = "Revenue increased compared to $10.2 billion last year"

    claim = extract_one(monkeypatch, text=RELEASE + quote, claim_quote=quote, value_low=10200000000, value_high=10200000000, period_end="2025-07-31")

    assert claim.period_end == "2025-07-31"
    assert claim.period_from_release is False
    assert claim.period_reference == "prior_year"


def test_a_historical_figure_the_model_left_undated_is_dated_from_the_quote(monkeypatch):
    quote = "Revenue increased compared to $10.2 billion last year"

    claim = extract_one(monkeypatch, text=RELEASE + quote, claim_quote=quote, value_low=10200000000, value_high=10200000000, period_end=None)

    assert claim.period_end == "2025-07-31"
    assert claim.period_source == "derived_prior_year"


def test_a_model_period_that_the_quote_does_not_support_is_not_silently_overwritten(monkeypatch):
    claim = extract_one(monkeypatch, text=RELEASE + "Revenue of $11.3 billion", period_end="2025-07-31")

    assert claim.period_end is None
    assert "ambiguous" in claim.period_note


def test_without_a_readable_release_period_no_claim_period_is_invented(monkeypatch):
    claim = extract_one(monkeypatch, text="Revenue of $11.3 billion", period_end="2026-07-31")

    assert claim.period_end is None
    assert "could not be read" in claim.period_note


def test_guidance_keeps_the_period_the_model_stated(monkeypatch):
    claim = extract_one(
        monkeypatch, text=RELEASE + "Raises full year revenue guidance to $46.1 billion", claim_type="guidance",
        claim_quote="Raises full year revenue guidance to $46.1 billion", value_low=46100000000, value_high=46100000000,
        period_end="2027-01-31",
    )

    assert claim.period_end == "2027-01-31"


def test_parsing_only_checks_structure_and_leaves_enrichment_to_the_post_process():
    claims = parse_claims(VALID_CLAIM_JSON)

    assert claims[0].source_start is None
    assert claims[0].comparison_basis == "GAAP"
    assert claims[0].numbers_verified is None


def test_the_post_process_adds_span_numbers_basis_and_period():
    claims = postprocess_claims(parse_claims(VALID_CLAIM_JSON), RELEASE + "Revenue of $11.3 billion")

    claim = claims[0]
    assert (RELEASE + "Revenue of $11.3 billion")[claim.source_start:claim.source_end] == "Revenue of $11.3 billion"
    assert claim.numbers_verified is True
    assert claim.basis_source == "no_non_gaap_variant"
    assert claim.period_end == "2026-07-31"


def test_changing_the_post_processing_does_not_need_the_model_again(monkeypatch):
    calls = patch_completion(monkeypatch, [VALID_CLAIM_JSON])
    raw = request_claims("some press release text")
    text = RELEASE + "Revenue of $11.3 billion"

    before = postprocess_claims(parse_claims(raw.raw), text)[0]
    monkeypatch.setattr(claims_module, "resolve_basis", lambda *args, **kwargs: BasisDecision("non-GAAP", "quote", False, "patched rule"))
    after = postprocess_claims(parse_claims(raw.raw), text)[0]

    assert len(calls) == 1
    assert before.comparison_basis == "GAAP"
    assert after.comparison_basis == "non-GAAP"


def test_a_malformed_item_is_a_value_error_for_the_caller_to_handle():
    with pytest.raises(ValueError):
        parse_claims("[]garbage")


def test_a_reply_that_is_not_a_list_of_objects_is_rejected():
    with pytest.raises((ValueError, TypeError)):
        parse_claims("[1, 2]")


def test_transient_errors_are_retried_with_doubling_backoff(monkeypatch):
    calls = patch_completion(monkeypatch, [provider_error("Timeout"), provider_error("ServiceUnavailableError"), VALID_CLAIM_JSON])
    sleeps = []

    raw = request_claims("text", sleep=sleeps.append)

    assert raw.attempts == 3
    assert sleeps == [15, 30]
    assert len(calls) == 3


def test_exhausted_transient_errors_raise_a_retryable_error_without_a_pointless_final_wait(monkeypatch):
    patch_completion(monkeypatch, [provider_error("APIConnectionError")])
    sleeps = []

    with pytest.raises(ExtractionError) as caught:
        request_claims("text", max_retries=3, sleep=sleeps.append)

    assert caught.value.kind == "transient" and caught.value.retryable
    assert caught.value.attempts == 3
    assert sleeps == [15, 30]


def test_a_permanent_error_is_not_retried(monkeypatch):
    calls = patch_completion(monkeypatch, [provider_error("AuthenticationError")])
    sleeps = []

    with pytest.raises(ExtractionError) as caught:
        request_claims("text", sleep=sleeps.append)

    assert caught.value.kind == "permanent" and not caught.value.retryable
    assert caught.value.attempts == 1
    assert len(calls) == 1 and sleeps == []


def test_a_reply_that_never_validates_is_an_invalid_response_failure(monkeypatch):
    patch_completion(monkeypatch, ["not json"])

    with pytest.raises(ExtractionError) as caught:
        request_claims("text", max_retries=2)

    assert caught.value.kind == "invalid_response"
    assert caught.value.attempts == 2


def test_the_error_is_still_a_runtime_error_for_existing_callers(monkeypatch):
    patch_completion(monkeypatch, ["not json"])

    with pytest.raises(RuntimeError):
        request_claims("text", max_retries=1)


def test_a_growth_range_stated_as_year_over_year_is_reported_growth_even_when_constant_currency_exists(monkeypatch):
    quote = "Initiates third quarter FY27 revenue guidance, up 11% - 12% Y/Y and in CC"
    release = RELEASE + quote + " Growth in constant currency is also given."

    claim = extract_one(monkeypatch, text=release, claim_quote=quote, claim_type="guidance", metric="revenue_growth",
                        value_low=11.0, value_high=12.0, period_end=None)

    assert claim.numbers_verified is True
    assert (claim.comparison_basis, claim.basis_source) == ("GAAP", "number_context")
