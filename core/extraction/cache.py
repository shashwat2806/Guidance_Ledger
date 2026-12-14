import hashlib
import json
import logging
import os
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from core.extraction.claims import (
    EXTRACTION_PROMPT,
    RawExtraction,
    call_settings,
    configured_model,
    parse_claims,
    request_claims,
)

logger = logging.getLogger(__name__)

CACHE_DIR = Path("cache/claims")
SCHEMA_VERSION = 2
SUFFIX = ".raw.json"


def cached_raw_extraction(accession, passage_key, text, requester=request_claims, cache_dir=CACHE_DIR):
    path = Path(cache_dir) / f"{_safe(accession)}__{_safe(passage_key)}{SUFFIX}"
    fingerprint = _fingerprint(text)

    entry = _load(path)
    if entry is not None and _is_current(entry, fingerprint):
        return RawExtraction(raw=entry["raw"], model=entry["model"], attempts=entry["attempts"], from_cache=True)

    extraction = requester(text)
    _save(path, {
        "schema": SCHEMA_VERSION,
        "accession": accession,
        "passage": passage_key,
        "model": extraction.model,
        "prompt_sha256": _prompt_sha(),
        "settings": call_settings(),
        "text_sha256": fingerprint,
        "attempts": extraction.attempts,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "raw": extraction.raw,
    })
    return replace(extraction, from_cache=False)


def purge_legacy_entries(cache_dir=CACHE_DIR):
    removed = []
    folder = Path(cache_dir)
    if not folder.exists():
        return removed
    for path in sorted(folder.glob("*.json")):
        if path.name.endswith(SUFFIX):
            continue
        path.unlink()
        removed.append(path.name)
    return removed


def _is_current(entry, fingerprint):
    try:
        if entry.get("schema") != SCHEMA_VERSION:
            return False
        if entry.get("prompt_sha256") != _prompt_sha():
            return False
        if entry.get("model") != configured_model() or entry.get("settings") != call_settings():
            return False
        if entry.get("text_sha256") != fingerprint:
            return False
        parse_claims(entry["raw"])
        return True
    except (KeyError, ValueError, TypeError):
        logger.warning("ignoring an unusable cache entry for %s", entry.get("accession"))
        return False


def _load(path):
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("ignoring a corrupt cache file: %s", path.name)
        return None
    return data if isinstance(data, dict) else None


def _save(path, entry):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(entry), encoding="utf-8")
    os.replace(temporary, path)


def _fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _prompt_sha():
    return hashlib.sha256(EXTRACTION_PROMPT.encode("utf-8")).hexdigest()


def _safe(part):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(part)).strip("-")
