import pytest

from core.extraction.passages import head_passage, score_passage, select_passages, split_passages

NARRATIVE = "Salesforce initiates third quarter revenue guidance of $11.42 billion to $11.5 billion, up 11% Y/Y. " * 3
TABLE = "Revenues: Subscription and support $ 10,812 $ 9,654 Professional services 533 582 Total revenues 11,345 10,236 " * 5
FILLER = "The company held a conference call to discuss the results with analysts and investors today. " * 6


def covered(text, passages):
    seen = [False] * len(text)
    for p in passages:
        for i in range(p.start, p.end):
            seen[i] = True
    return all(seen)


def test_the_passages_cover_the_whole_text_and_overlap():
    text = FILLER * 12

    passages = split_passages(text, size=1000, overlap=200)

    assert covered(text, passages)
    assert passages[0].start == 0 and passages[-1].end == len(text)
    assert all(b.start < a.end for a, b in zip(passages, passages[1:]))


def test_passage_ids_are_sequential_and_positions_are_original_offsets():
    text = FILLER * 12

    passages = split_passages(text, size=1000, overlap=200)

    assert [p.id for p in passages] == list(range(len(passages)))
    assert all(0 <= p.start < p.end <= len(text) for p in passages)


def test_windows_end_at_sentence_boundaries_when_one_is_available():
    text = FILLER * 12

    passages = split_passages(text, size=1000, overlap=200)

    for passage in passages[:-1]:
        assert text[passage.end - 2:passage.end] == ". "


def test_windows_after_the_first_start_at_the_beginning_of_a_sentence():
    text = FILLER * 12

    passages = split_passages(text, size=1000, overlap=200)

    for passage in passages[1:]:
        assert text[passage.start - 2:passage.start] == ". "


def test_a_claim_sentence_is_never_cut_in_half_by_every_window():
    sentence = "Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion, up 11% - 12% Y/Y."
    text = FILLER * 9 + sentence + " " + FILLER * 9

    passages = split_passages(text, size=1000, overlap=250)
    start = text.index(sentence)

    assert any(p.start <= start and start + len(sentence) <= p.end for p in passages)


def test_text_with_no_sentence_boundaries_still_terminates_and_is_covered():
    text = "x" * 7000

    passages = split_passages(text, size=1000, overlap=200)

    assert covered(text, passages) and len(passages) < 20


def test_short_text_is_a_single_passage():
    passages = split_passages("short text", size=3000, overlap=400)

    assert [(p.start, p.end) for p in passages] == [(0, 10)]


def test_empty_text_has_no_passages():
    assert split_passages("") == []
    assert select_passages("") == []
    assert head_passage("") == []


def test_an_overlap_as_large_as_the_window_is_rejected():
    with pytest.raises(ValueError):
        split_passages("text", size=100, overlap=100)


def test_narrative_about_revenue_guidance_scores_above_filler():
    assert score_passage(NARRATIVE) > score_passage(FILLER)
    assert score_passage(FILLER) == 0


def test_number_heavy_tables_score_zero_even_when_they_say_revenue():
    assert score_passage(TABLE) == 0


def test_the_first_passage_is_always_selected():
    text = FILLER * 20 + NARRATIVE + FILLER * 20

    assert select_passages(text, size=1000, overlap=100)[0].start == 0


def test_every_relevant_passage_is_selected_when_no_limit_is_given():
    text = FILLER * 20 + NARRATIVE + FILLER * 20 + NARRATIVE + FILLER * 5
    positions = [text.index("Salesforce initiates"), text.rindex("Salesforce initiates")]

    chosen = select_passages(text, size=1000, overlap=100)

    for position in positions:
        assert any(p.start <= position < p.end for p in chosen)


def test_zero_scoring_passages_are_not_selected():
    chosen = select_passages(FILLER * 20, size=1000, overlap=100)

    assert len(chosen) == 1


def test_an_explicit_limit_keeps_only_the_best_extra_passages():
    text = (NARRATIVE + FILLER * 5) * 8

    chosen = select_passages(text, top_k=2, size=1000, overlap=100)

    assert len(chosen) <= 3
    assert chosen == sorted(chosen, key=lambda p: p.start)


def test_the_head_passage_is_the_first_characters_only():
    passage = head_passage("x" * 9000, chars=5000)[0]

    assert (passage.start, passage.end) == (0, 5000)
