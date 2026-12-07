from core.extraction.cache import cached_claims
from core.extraction.claims import ExtractedClaim


def make_claim(**overrides):
    values = {
        "claim_quote": "Revenue of $11.3 billion",
        "claim_type": "reported",
        "metric": "revenue",
        "value_low": 11300000000,
        "value_high": 11300000000,
        "comparison_basis": "GAAP",
        "basis_assumed": True,
        "period_end": "2026-07-31",
        "period_from_release": True,
        "source_start": 12,
        "source_end": 36,
        "extraction_confidence": 0.9,
    }
    values.update(overrides)
    return ExtractedClaim(**values)


class CountingExtractor:
    def __init__(self, claims):
        self.claims = claims
        self.texts = []

    def __call__(self, text):
        self.texts.append(text)
        return self.claims


def test_second_call_comes_from_disk_without_extracting_again(tmp_path):
    extractor = CountingExtractor([make_claim()])

    first = cached_claims("0001-26-000001", "press release text", extractor, cache_dir=tmp_path)
    second = cached_claims("0001-26-000001", "press release text", extractor, cache_dir=tmp_path)

    assert len(extractor.texts) == 1
    assert first == second


def test_every_field_survives_the_round_trip(tmp_path):
    original = make_claim()

    cached_claims("0001-26-000001", "text", CountingExtractor([original]), cache_dir=tmp_path)
    loaded = cached_claims("0001-26-000001", "text", CountingExtractor([]), cache_dir=tmp_path)

    assert loaded == [original]
    assert loaded[0].source_start == 12
    assert loaded[0].basis_assumed is True
    assert loaded[0].period_from_release is True


def test_a_different_release_is_extracted_separately(tmp_path):
    extractor = CountingExtractor([make_claim()])

    cached_claims("0001-26-000001", "text", extractor, cache_dir=tmp_path)
    cached_claims("0001-26-000002", "text", extractor, cache_dir=tmp_path)

    assert len(extractor.texts) == 2


def test_a_different_variant_is_extracted_separately(tmp_path):
    extractor = CountingExtractor([make_claim()])

    cached_claims("0001-26-000001", "text", extractor, variant="first5000", cache_dir=tmp_path)
    cached_claims("0001-26-000001", "text", extractor, variant="first9000", cache_dir=tmp_path)

    assert len(extractor.texts) == 2


def test_a_different_model_is_extracted_separately(tmp_path, monkeypatch):
    extractor = CountingExtractor([make_claim()])

    monkeypatch.setenv("LLM_MODEL", "groq/model-a")
    cached_claims("0001-26-000001", "text", extractor, cache_dir=tmp_path)
    monkeypatch.setenv("LLM_MODEL", "groq/model-b")
    cached_claims("0001-26-000001", "text", extractor, cache_dir=tmp_path)

    assert len(extractor.texts) == 2


def test_the_cache_folder_is_created_when_missing(tmp_path):
    folder = tmp_path / "does" / "not" / "exist"

    cached_claims("0001-26-000001", "text", CountingExtractor([make_claim()]), cache_dir=folder)

    assert any(folder.iterdir())


def test_a_release_with_no_claims_is_cached_too(tmp_path):
    extractor = CountingExtractor([])

    cached_claims("0001-26-000001", "text", extractor, cache_dir=tmp_path)
    again = cached_claims("0001-26-000001", "text", extractor, cache_dir=tmp_path)

    assert again == []
    assert len(extractor.texts) == 1
