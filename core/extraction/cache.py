import hashlib
import json
import os
from pathlib import Path

from core.extraction.claims import EXTRACTION_PROMPT, ExtractedClaim, extract_claims

CACHE_DIR = Path("cache/claims")


def cached_claims(accession, text, extractor=extract_claims, variant="", cache_dir=CACHE_DIR):
    path = Path(cache_dir) / f"{_key(accession, variant)}.json"
    if path.exists():
        return [ExtractedClaim(**item) for item in json.loads(path.read_text(encoding="utf-8"))]

    claims = extractor(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([claim.model_dump() for claim in claims]), encoding="utf-8")
    return claims


def _key(accession, variant):
    model = os.environ.get("LLM_MODEL", "default").replace("/", "-")
    prompt = hashlib.sha256(EXTRACTION_PROMPT.encode()).hexdigest()[:10]
    return f"{accession}_{model}_{prompt}_{variant}"
