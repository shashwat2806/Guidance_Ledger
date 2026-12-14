import json

import pytest

from core.extraction import cache as cache_module
from core.extraction.cache import SCHEMA_VERSION, cached_raw_extraction, purge_legacy_entries
from core.extraction.claims import RawExtraction

RAW = json.dumps([{
    "claim_quote": "Revenue of $11.3 billion", "claim_type": "reported", "metric": "revenue",
    "value_low": 11300000000, "value_high": 11300000000, "period_end": None, "extraction_confidence": 0.9,
}])


class CountingRequester:
    def __init__(self, raw=RAW, model="test-model", attempts=1):
        self.raw, self.model, self.attempts = raw, model, attempts
        self.texts = []

    def __call__(self, text):
        self.texts.append(text)
        return RawExtraction(raw=self.raw, model=self.model, attempts=self.attempts)


@pytest.fixture(autouse=True)
def stable_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)


def test_the_second_call_comes_from_disk_without_asking_the_model(tmp_path):
    requester = CountingRequester()

    first = cached_raw_extraction("0001-26-1", "full-0-100", "passage text", requester, tmp_path)
    second = cached_raw_extraction("0001-26-1", "full-0-100", "passage text", requester, tmp_path)

    assert len(requester.texts) == 1
    assert (first.from_cache, second.from_cache) == (False, True)
    assert first.raw == second.raw == RAW


def test_only_the_raw_model_reply_is_stored_not_processed_claims(tmp_path):
    cached_raw_extraction("0001-26-1", "p", "passage text", CountingRequester(), tmp_path)

    stored = json.loads(next(tmp_path.glob("*.raw.json")).read_text(encoding="utf-8"))

    assert stored["raw"] == RAW
    assert stored["schema"] == SCHEMA_VERSION
    assert "claims" not in stored and "source_start" not in stored["raw"]


def test_the_entry_records_what_produced_it(tmp_path):
    cached_raw_extraction("0001-26-1", "p", "passage text", CountingRequester(attempts=2), tmp_path)

    stored = json.loads(next(tmp_path.glob("*.raw.json")).read_text(encoding="utf-8"))

    assert stored["model"] == "test-model" and stored["attempts"] == 2
    assert len(stored["prompt_sha256"]) == 64 and len(stored["text_sha256"]) == 64
    assert stored["accession"] == "0001-26-1" and stored["created_at"]


def test_changed_input_text_is_extracted_again(tmp_path):
    requester = CountingRequester()

    cached_raw_extraction("a", "p", "text one", requester, tmp_path)
    cached_raw_extraction("a", "p", "text two", requester, tmp_path)

    assert len(requester.texts) == 2


def test_a_different_model_is_extracted_again(tmp_path, monkeypatch):
    requester = CountingRequester()

    monkeypatch.setenv("LLM_MODEL", "model-a")
    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    monkeypatch.setenv("LLM_MODEL", "model-b")
    cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert len(requester.texts) == 2


def test_a_changed_prompt_invalidates_old_entries(tmp_path, monkeypatch):
    requester = CountingRequester()

    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    monkeypatch.setattr(cache_module, "EXTRACTION_PROMPT", cache_module.EXTRACTION_PROMPT + " changed")
    cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert len(requester.texts) == 2


def test_changed_temperature_settings_invalidate_old_entries(tmp_path, monkeypatch):
    requester = CountingRequester()

    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    monkeypatch.setenv("LLM_TEMPERATURE", "0")
    cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert len(requester.texts) == 2


def test_an_entry_from_an_older_schema_is_not_used(tmp_path):
    requester = CountingRequester()
    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    path = next(tmp_path.glob("*.raw.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["schema"] = 1
    path.write_text(json.dumps(entry), encoding="utf-8")

    cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert len(requester.texts) == 2


def test_a_corrupt_cache_file_is_ignored_not_fatal(tmp_path):
    requester = CountingRequester()
    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    next(tmp_path.glob("*.raw.json")).write_text("{not json", encoding="utf-8")

    again = cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert again.from_cache is False and len(requester.texts) == 2


def test_a_cached_reply_that_no_longer_parses_is_not_served(tmp_path):
    requester = CountingRequester()
    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    path = next(tmp_path.glob("*.raw.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["raw"] = "garbage"
    path.write_text(json.dumps(entry), encoding="utf-8")

    cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert len(requester.texts) == 2


def test_different_passages_and_releases_are_stored_separately(tmp_path):
    requester = CountingRequester()

    cached_raw_extraction("a", "p1", "text", requester, tmp_path)
    cached_raw_extraction("a", "p2", "text", requester, tmp_path)
    cached_raw_extraction("b", "p1", "text", requester, tmp_path)

    assert len(requester.texts) == 3 and len(list(tmp_path.glob("*.raw.json"))) == 3


def test_the_cache_folder_is_created_when_missing(tmp_path):
    folder = tmp_path / "does" / "not" / "exist"

    cached_raw_extraction("a", "p", "text", CountingRequester(), folder)

    assert any(folder.iterdir())


def test_a_reply_with_no_claims_is_cached_too(tmp_path):
    requester = CountingRequester(raw="[]")

    cached_raw_extraction("a", "p", "text", requester, tmp_path)
    again = cached_raw_extraction("a", "p", "text", requester, tmp_path)

    assert again.from_cache and len(requester.texts) == 1


def test_a_failed_request_leaves_nothing_behind(tmp_path):
    def failing(text):
        raise RuntimeError("model down")

    with pytest.raises(RuntimeError):
        cached_raw_extraction("a", "p", "text", failing, tmp_path)

    assert list(tmp_path.glob("*")) == []


def test_legacy_entries_are_removed_but_current_ones_are_kept(tmp_path):
    cached_raw_extraction("a", "p", "text", CountingRequester(), tmp_path)
    (tmp_path / "0001-26-000187_groq-model_abc123_first5000.json").write_text("[]", encoding="utf-8")

    removed = purge_legacy_entries(tmp_path)

    assert removed == ["0001-26-000187_groq-model_abc123_first5000.json"]
    assert len(list(tmp_path.glob("*.raw.json"))) == 1


def test_purging_a_missing_folder_is_harmless(tmp_path):
    assert purge_legacy_entries(tmp_path / "nope") == []
