import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Literal, Optional

import litellm
from pydantic import BaseModel, Field, model_validator

from core.extraction.basis import GAAP_COLUMNS, GAAP_WORD, NON_GAAP_PHRASES, resolve_basis  # noqa: F401
from core.extraction.numbers import match_claim_numbers, number_to_dict, parse_numbers
from core.extraction.periods import release_context
from core.extraction.references import resolve_period
from core.extraction.spans import locate_quote

logger = logging.getLogger(__name__)

MIN_REVENUE_DOLLARS = 1_000_000
BACKOFF_SECONDS = 15
BY_BEFORE = re.compile(r"\bby$", re.IGNORECASE)

TRANSIENT_ERRORS = (
    litellm.exceptions.RateLimitError,
    litellm.exceptions.Timeout,
    litellm.exceptions.APIConnectionError,
    litellm.exceptions.ServiceUnavailableError,
    litellm.exceptions.InternalServerError,
)
PERMANENT_ERRORS = (
    litellm.exceptions.AuthenticationError,
    litellm.exceptions.BadRequestError,
    litellm.exceptions.NotFoundError,
    litellm.exceptions.PermissionDeniedError,
)

EXTRACTION_PROMPT = """Extract claims about TOTAL company revenue from this earnings press release excerpt. Ignore subscription and support revenue, remaining performance obligation, cRPO, margins, EPS, and cash flow.

Return a JSON array. For each claim, return an object with:
- claim_quote: the claim copied word for word from the text, with no changes
- claim_type: "reported" if it describes a period that has already ended, or "guidance" if it is a forward-looking outlook, expectation, raise, or initiation
- metric: "revenue" (a dollar amount) or "revenue_growth" (a percentage change)
- value_low, value_high: for revenue, FULL dollars as a plain number (write 11300000000, never 11.3 or 11,300). For revenue_growth, the percentage as a number (write 11.0 for 11%). Use the same number for both if it is a single figure.
- period_end: the period-end date in YYYY-MM-DD format if stated, otherwise null
- extraction_confidence: your confidence this claim was extracted correctly, 0 to 1

Ignore amounts that only describe a change to guidance, such as "raises guidance by $200M". Extract only the guided level or range.

If one sentence states both a dollar amount and a growth rate, return two separate claims, one per metric.

Return ONLY the JSON array, no other text.

Text:
{text}
"""


class ExtractionError(RuntimeError):
    def __init__(self, message, kind="permanent", attempts=0):
        super().__init__(message)
        self.kind = kind
        self.attempts = attempts

    @property
    def retryable(self):
        return self.kind == "transient"


@dataclass(frozen=True)
class RawExtraction:
    raw: str
    model: str
    attempts: int
    from_cache: bool = False


class ExtractedClaim(BaseModel):
    claim_quote: str
    claim_type: Literal["reported", "guidance"] = "reported"
    metric: Literal["revenue", "revenue_growth"]
    value_low: Optional[float] = None
    value_high: Optional[float] = None
    comparison_basis: Optional[Literal["GAAP", "non-GAAP", "adjusted", "unknown"]] = None
    basis_assumed: bool = False
    basis_source: Optional[str] = None
    basis_detail: Optional[str] = None
    period_end: Optional[str] = None
    period_from_release: bool = False
    period_source: Optional[str] = None
    period_reference: Optional[str] = None
    period_note: Optional[str] = None
    model_period_end: Optional[str] = None
    numbers_verified: Optional[bool] = None
    number_check: Optional[str] = None
    number_evidence: Optional[dict] = None
    source_start: Optional[int] = None
    source_end: Optional[int] = None
    passage_id: Optional[int] = None
    passage_start: Optional[int] = None
    passage_end: Optional[int] = None
    extraction_confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def require_at_least_one_value(self):
        if self.value_low is None and self.value_high is None:
            raise ValueError("claim must include at least one of value_low or value_high")
        return self


def configured_model():
    return os.environ.get("LLM_MODEL", "gpt-4o-mini")


def call_settings():
    return {
        "temperature": os.environ.get("LLM_TEMPERATURE") or None,
        "reasoning_effort": os.environ.get("LLM_REASONING_EFFORT") or None,
    }


def request_claims(text, model=None, max_retries=3, sleep=None):
    model = model or configured_model()
    kwargs = _call_kwargs()
    if "temperature" in kwargs and str(model).startswith("gemini/"):
        kwargs["allowed_openai_params"] = ["temperature"]
    prompt = EXTRACTION_PROMPT.format(text=text)
    validation_error = None
    last_error = None
    backoff = BACKOFF_SECONDS

    for attempt in range(1, max_retries + 1):
        message = prompt if validation_error is None else _retry_prompt(prompt, validation_error)
        try:
            response = litellm.completion(model=model, messages=[{"role": "user", "content": message}], **kwargs)
        except TRANSIENT_ERRORS as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            validation_error = None
            logger.warning("transient model error on attempt %d of %d: %s", attempt, max_retries, last_error)
            if attempt < max_retries:
                (sleep or time.sleep)(backoff)
                backoff *= 2
            continue
        except PERMANENT_ERRORS as exc:
            logger.error("permanent model error on attempt %d: %s", attempt, exc)
            raise ExtractionError(f"model request rejected: {type(exc).__name__}: {exc}", kind="permanent", attempts=attempt) from exc

        raw = response.choices[0].message.content
        try:
            parse_claims(raw)
        except (ValueError, TypeError) as exc:
            last_error = validation_error = str(exc)
            logger.warning("model reply failed validation on attempt %d of %d: %s", attempt, max_retries, last_error)
            continue
        return RawExtraction(raw=raw, model=model, attempts=attempt)

    kind = "invalid_response" if validation_error is not None else "transient"
    raise ExtractionError(f"extraction failed after {max_retries} attempts: {last_error}", kind=kind, attempts=max_retries)


def parse_claims(raw):
    items = json.loads(raw)
    if isinstance(items, dict):
        items = items.get("claims", [items])
    claims = [ExtractedClaim(**item) for item in items]
    _check_extraction(items, claims)
    return claims


def postprocess_claims(claims, text, release=None):
    release = release or release_context(text)
    processed = []
    for claim in claims:
        enriched = _enrich(claim, text, release)
        if enriched is not None:
            processed.append(enriched)
    return processed


def extract_claims(text, model=None, max_retries=3, period_end=None):
    raw = request_claims(text, model=model, max_retries=max_retries)
    return postprocess_claims(parse_claims(raw.raw), text, release_context(text, period_end))


def with_source_span(claim, text):
    span = locate_quote(text, claim.claim_quote)
    if span is None:
        return claim
    return claim.model_copy(update={"source_start": span[0], "source_end": span[1]})


def _enrich(claim, text, release):
    claim = with_source_span(claim, text)
    tokens = parse_numbers(claim.claim_quote)
    match = match_claim_numbers(claim.claim_quote, claim.metric, claim.value_low, claim.value_high)
    token = match.low or match.high

    if match.status == "matched":
        if claim.metric == "revenue" and _is_change_amount(claim.claim_quote, token):
            logger.info("dropped a guidance change amount, not a revenue level: %r", claim.claim_quote)
            return None
        claim = claim.model_copy(update={
            "numbers_verified": True,
            "number_check": match.note or None,
            "number_evidence": {
                "low": number_to_dict(match.low) if match.low else None,
                "high": number_to_dict(match.high) if match.high else None,
            },
            "value_low": float(match.low.value) if match.low else None,
            "value_high": float(match.high.value) if match.high else None,
        })
    else:
        logger.info("claimed value not confirmed in the quote (%s): %r", match.reason, claim.claim_quote)
        claim = claim.model_copy(update={"numbers_verified": False, "number_check": match.reason})

    basis = resolve_basis(claim.claim_quote, claim.metric, match.high or match.low, release.text, text, claim.source_start)
    claim = claim.model_copy(update={
        "comparison_basis": basis.basis,
        "basis_assumed": basis.assumed,
        "basis_source": basis.source,
        "basis_detail": basis.detail,
    })

    if claim.claim_type == "reported":
        decision = resolve_period(claim.claim_quote, token, tokens, claim.period_end, release)
        claim = claim.model_copy(update={
            "model_period_end": claim.period_end,
            "period_end": decision.period_end,
            "period_from_release": decision.source == "release_period",
            "period_source": decision.source,
            "period_reference": decision.reference,
            "period_note": decision.note,
        })
    return claim


def _is_change_amount(quote, token):
    return token is not None and bool(BY_BEFORE.search(quote[:token.start].rstrip()))


def _call_kwargs():
    kwargs = {}
    if os.environ.get("LLM_API_KEY"):
        kwargs["api_key"] = os.environ["LLM_API_KEY"]
    if os.environ.get("OLLAMA_HOST"):
        kwargs["api_base"] = os.environ["OLLAMA_HOST"]
    if os.environ.get("LLM_REASONING_EFFORT"):
        kwargs["reasoning_effort"] = os.environ["LLM_REASONING_EFFORT"]
        kwargs["reasoning_format"] = "parsed"
    if os.environ.get("LLM_TEMPERATURE"):
        kwargs["temperature"] = float(os.environ["LLM_TEMPERATURE"])
    return kwargs


def _check_extraction(items, claims):
    for item in items:
        if "claim_type" not in item:
            raise ValueError("every claim must include claim_type: reported or guidance")
    for claim in claims:
        values = [v for v in (claim.value_low, claim.value_high) if v is not None]
        if claim.metric == "revenue" and max(values) < MIN_REVENUE_DOLLARS:
            raise ValueError(
                f"revenue value {max(values)} is not in full dollars; write 11300000000, not 11.3"
            )


def _retry_prompt(original_prompt, error):
    return (
        f"{original_prompt}\n\nYour previous response failed validation: {error}\n"
        "Return ONLY a valid JSON array matching the schema, with no other text."
    )
