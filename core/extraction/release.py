import logging
from dataclasses import dataclass, field

from core.extraction.cache import CACHE_DIR, cached_raw_extraction
from core.extraction.claims import ExtractionError, parse_claims, postprocess_claims, request_claims
from core.extraction.passages import head_passage, select_passages
from core.extraction.periods import release_context

logger = logging.getLogger(__name__)

HEAD_CHARS = 5000


@dataclass
class ReleaseExtraction:
    claims: list = field(default_factory=list)
    passages: list = field(default_factory=list)
    failures: list = field(default_factory=list)

    @property
    def status(self):
        if not self.passages:
            return "empty"
        failed = sum(1 for p in self.passages if p["status"] == "failed")
        if failed == 0:
            return "ok"
        return "failed" if failed == len(self.passages) else "partial"

    @property
    def cache_hits(self):
        return sum(1 for p in self.passages if p.get("from_cache"))


def extract_release(text, accession, requester=request_claims, cache_dir=CACHE_DIR, mode="full", top_k=None, period_end=None, size=3000, overlap=400):
    context = release_context(text, period_end)
    passages = head_passage(text, HEAD_CHARS) if mode == "head" else select_passages(text, top_k=top_k, size=size, overlap=overlap)

    result = ReleaseExtraction()
    claims = []
    for passage in passages:
        chunk = text[passage.start:passage.end]
        report = {"id": passage.id, "start": passage.start, "end": passage.end, "status": "ok", "from_cache": False, "attempts": 0, "claims": 0}
        try:
            raw, hit = _raw(accession, f"{mode}-{passage.start}-{passage.end}", chunk, requester, cache_dir)
            parsed = parse_claims(raw.raw)
        except ExtractionError as exc:
            logger.error("release %s passage %d failed: %s", accession, passage.id, exc)
            report.update(status="failed", error=str(exc), kind=exc.kind, attempts=exc.attempts)
            result.failures.append({"passage": passage.id, "kind": exc.kind, "message": str(exc), "attempts": exc.attempts, "retryable": exc.retryable})
            result.passages.append(report)
            continue
        processed = [_place(claim, passage) for claim in postprocess_claims(parsed, chunk, context)]
        report.update(from_cache=hit, attempts=raw.attempts, claims=len(processed))
        result.passages.append(report)
        claims.extend(processed)

    result.claims = dedupe_claims(claims)
    return result


def dedupe_claims(claims):
    kept = []
    for claim in sorted(claims, key=lambda c: (c.source_start is None, c.source_start or 0)):
        twin = next((i for i, other in enumerate(kept) if _same_claim(claim, other)), None)
        if twin is None:
            kept.append(claim)
        elif claim.numbers_verified and not kept[twin].numbers_verified:
            kept[twin] = claim
    return kept


def _raw(accession, key, chunk, requester, cache_dir):
    extraction = cached_raw_extraction(accession, key, chunk, requester, cache_dir)
    return extraction, extraction.from_cache


def _place(claim, passage):
    update = {"passage_id": passage.id, "passage_start": passage.start, "passage_end": passage.end}
    if claim.source_start is not None:
        update["source_start"] = claim.source_start + passage.start
        update["source_end"] = claim.source_end + passage.start
    return claim.model_copy(update=update)


def _same_claim(a, b):
    if (a.claim_type, a.metric, a.value_low, a.value_high) != (b.claim_type, b.metric, b.value_low, b.value_high):
        return False
    if a.source_start is None or b.source_start is None:
        return a.claim_quote == b.claim_quote
    return a.source_start < b.source_end and b.source_start < a.source_end
