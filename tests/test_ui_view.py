import json
import re

from tests.ui_fixture import (
    GUIDANCE, OLD_FORMAT_RESULT, Q2_ACCESSION, RESULT, RESULT_WITH_PROBLEMS, SNAPSHOT_RESULT,
)
from ui import view

UNESCAPED_DOLLAR = re.compile(r"(?<!\\)\$")


def test_values_are_formatted_for_reading():
    assert view.format_value("revenue", 11.3e9) == "$11.30B"
    assert view.format_value("revenue", 11.345e9, precise=True) == "$11.345B"
    assert view.format_value("revenue", 456e6) == "$456M"
    assert view.format_value("revenue_growth", 11.0) == "11%"
    assert view.format_value("revenue_growth", 10.834, precise=True) == "10.83%"
    assert view.format_value("revenue", None) == "\u2014"


def test_ranges_collapse_when_there_is_one_number():
    assert view.format_range("revenue", 11.27e9, 11.35e9) == "$11.27B \u2013 $11.35B"
    assert view.format_range("revenue_growth", 10, 11) == "10% \u2013 11%"
    assert view.format_range("revenue", 11.3e9, 11.3e9) == "$11.30B"
    assert view.format_range("revenue", None, 11.3e9) == "$11.30B"
    assert view.format_range("revenue", None, None) == "\u2014"


def test_gaps_are_percent_for_dollars_and_points_for_growth():
    assert view.format_gap("revenue", 0.00397) == "0.40%"
    assert view.format_gap("revenue_growth", 0.1657) == "0.17 pts"
    assert view.format_gap("revenue", None) == "\u2014"


def test_markdown_special_characters_are_escaped():
    assert view.escape_markdown("Revenue of $11.3 billion") == "Revenue of \\$11.3 billion"
    assert view.escape_markdown("a*b_c`d") == "a\\*b\\_c\\`d"


def test_saved_runs_are_loaded_by_ticker_and_bad_files_are_skipped(tmp_path):
    (tmp_path / "CRM.json").write_text(json.dumps({"ticker": "CRM"}), encoding="utf-8")
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "list.json").write_text("[1, 2]", encoding="utf-8")
    (tmp_path / "no_ticker.json").write_text("{}", encoding="utf-8")

    assert list(view.load_runs(tmp_path)) == ["CRM"]


def test_a_missing_folder_gives_no_runs(tmp_path):
    assert view.load_runs(tmp_path / "nope") == {}


def test_summary_counts():
    assert view.summary_counts(RESULT) == {
        "releases": 2, "supported": 3, "contradicted": 0, "abstained": 1,
        "guidance_scored": 1, "guidance_superseded": 1, "guidance_pending": 2,
    }


def test_claim_rows_are_readable():
    rows = view.card_rows(RESULT)

    assert len(rows) == 4
    assert (rows[0]["Verdict"], rows[0]["Metric"], rows[0]["Claimed"], rows[0]["Gap"]) == ("Supported", "Revenue", "$11.30B", "0.40%")
    assert rows[0]["Period ending"] == "2026-07-31"
    assert (rows[1]["Metric"], rows[1]["Claimed"], rows[1]["Gap"]) == ("Revenue growth", "11%", "0.17 pts")
    assert (rows[3]["Verdict"], rows[3]["Gap"]) == ("Insufficient evidence", "\u2014")


def test_long_claim_quotes_are_shortened():
    result = {"cards": [{
        "verdict": "supported", "difference": 0.0, "claim": {
            "quote": "word " * 40, "metric": "revenue", "value_low": 1e9, "value_high": 1e9, "period_end": None,
        },
    }]}

    claim = view.card_rows(result)[0]["Claim"]

    assert len(claim) == 80 and claim.endswith("\u2026")


def test_guidance_rows_describe_each_outcome():
    rows = view.guidance_rows(RESULT)
    by_outcome = {}
    for row in rows:
        by_outcome.setdefault(row["Outcome"], []).append(row)

    met = by_outcome["Met"][0]
    assert (met["Covers"], met["Guided"], met["Result"], met["Latest statement"]) == (
        "Quarter ending 2026-07-31", "$11.27B \u2013 $11.35B", "Actual $11.345B, within the range", "Yes")
    superseded = by_outcome["Superseded"][0]
    assert (superseded["Result"], superseded["Latest statement"]) == ("Replaced by a later statement", "No")
    assert "yet" in by_outcome["Insufficient evidence"][0]["Result"]
    assert [r["Outcome"] for r in rows].count("Long-term target") == 1


def test_a_miss_or_beat_says_how_far_and_in_which_direction():
    base = {
        "guidance": {"metric": "revenue", "low": 11.2e9, "high": 11.3e9, "guided_period_kind": "quarter",
                     "guided_period_end": "2026-07-31", "issued_in_period_ending": "2026-04-30"},
        "actual": {"value": 11.5e9}, "reason": None, "is_final": True,
    }
    beat = view.guidance_rows({"guidance": [{**base, "outcome": "exceeded", "difference": 0.0177}]})[0]
    miss = view.guidance_rows({"guidance": [{**base, "outcome": "missed", "difference": -0.0177}]})[0]

    assert beat["Result"] == "Actual $11.500B, 1.77% above the range"
    assert miss["Result"] == "Actual $11.500B, 1.77% below the range"


def test_a_target_years_away_is_labelled_long_term_and_left_out_of_the_counts():
    long_term = GUIDANCE[-1]

    assert view.guidance_label(long_term) == "Long-term target"
    assert view.summary_counts({"cards": [], "releases": [], "guidance": [long_term]})["guidance_pending"] == 0


def test_next_years_guidance_is_not_a_long_term_target():
    assert view.guidance_label(GUIDANCE[3]) == "Insufficient evidence"


def test_an_evidence_card_shows_the_excerpt_the_source_and_the_filed_figure():
    sections = view.card_sections(RESULT["cards"][0], RESULT["cik"])

    assert sections["headline"] == "Supported \u2014 0.40% from the filed figure"
    assert sections["excerpt"] == "Revenue of \\$11.3 billion, up 11% Y/Y"
    assert Q2_ACCESSION in sections["source_line"] and "crm-q2fy27xexhibit991.htm" in sections["source_line"]
    assert sections["filed_lines"][0].startswith("Filed: \\$11.345B for 2026-05-01 to 2026-07-31, 10-Q filed 2026-08-27")
    assert "https://www.sec.gov/Archives/edgar/data/1108524/000110852426000190/" in sections["filed_lines"][0]
    assert "basis not stated in the quote; assumed GAAP" in sections["notes"]


def test_a_growth_card_also_shows_the_prior_year_figure():
    sections = view.card_sections(RESULT["cards"][1], RESULT["cik"])

    assert len(sections["filed_lines"]) == 2
    assert sections["filed_lines"][1].startswith("Prior year: \\$10.236B for 2025-05-01 to 2025-07-31")


def test_without_a_company_id_the_filing_is_named_instead_of_linked():
    assert view.card_sections(RESULT["cards"][0])["filed_lines"][0].endswith("(0001108524-26-000190)")


def test_an_abstained_card_gives_its_reason():
    sections = view.card_sections(RESULT["cards"][3], RESULT["cik"])

    assert sections["headline"] == "Insufficient evidence"
    assert "no filed quarter revenue figure" in sections["reason"]
    assert sections["filed_lines"] == ["No filed figure was matched for this statement."]
    assert sections["range_line"] is None


def test_a_claim_with_no_citation_says_so_and_shows_the_models_quote():
    card = {
        "verdict": "insufficient_evidence", "difference": None,
        "abstention_reason": "claim quote not found in source text, so there is no citation",
        "claim": {"quote": "Revenue of $99 billion", "metric": "revenue", "value_low": 99e9, "value_high": 99e9},
        "claim_source": None, "filed_fact": None, "prior_fact": None, "rules_applied": [],
    }

    sections = view.card_sections(card)

    assert sections["source_line"].startswith("No citation")
    assert sections["excerpt"] == "Revenue of \\$99 billion"
    assert "no citation" in sections["reason"]


def test_a_scored_statement_shows_the_actual_it_was_scored_against():
    sections = view.guidance_sections(GUIDANCE[0], RESULT["cik"])

    assert sections["headline"] == "Met \u2014 Quarter ending 2026-07-31"
    assert sections["filed_lines"][0].startswith("Filed: \\$11.345B")


def test_a_superseded_statement_names_its_replacement():
    sections = view.guidance_sections(GUIDANCE[2], RESULT["cik"])

    assert sections["headline"] == "Superseded \u2014 Year ending 2027-01-31"
    assert any(Q2_ACCESSION in note for note in sections["notes"])


def test_a_revenue_card_explains_the_range_its_stated_precision_allows():
    line = view.card_sections(RESULT["cards"][0], RESULT["cik"])["range_line"]

    assert line == "The claim is stated to the nearest \\$0.1 billion, so filed figures from \\$11.250B to \\$11.350B are consistent with it."


def test_a_growth_card_explains_its_range_in_percent():
    line = view.card_sections(RESULT["cards"][1], RESULT["cik"])["range_line"]

    assert "to the nearest 1%" in line and "10.50% to 11.50%" in line


def test_a_scored_guidance_statement_shows_its_accepted_range():
    line = view.guidance_sections(GUIDANCE[0], RESULT["cik"])["range_line"]

    assert "\\$11.265B to \\$11.355B" in line


def test_a_guidance_statement_with_no_actual_has_no_range_line():
    assert view.guidance_sections(GUIDANCE[1], RESULT["cik"])["range_line"] is None


def test_an_open_ended_range_reads_naturally():
    card = {**RESULT["cards"][0], "accepted_range": {"low": 46e9, "high": None}, "stated_precision": None}

    assert "at least \\$46.000B" in view.card_sections(card)["range_line"]
    assert "up to" in view.card_sections({**card, "accepted_range": {"low": None, "high": 46e9}})["range_line"]


def test_runs_saved_before_these_fields_existed_still_display():
    sections = view.card_sections(OLD_FORMAT_RESULT["cards"][0], "0001108524")

    assert sections["range_line"] is None
    assert view.run_lines(OLD_FORMAT_RESULT) == [] and view.problem_lines(OLD_FORMAT_RESULT) == []
    assert view.data_line(OLD_FORMAT_RESULT) is None
    assert len(view.card_rows(OLD_FORMAT_RESULT)) == 4


def test_the_run_summary_lines_count_releases_and_claims():
    assert view.run_lines(RESULT) == ["2 of 2 releases fully processed", "9 claims extracted"]


def test_failed_and_skipped_releases_are_called_out():
    lines = view.run_lines(RESULT_WITH_PROBLEMS)

    assert "1 failed" in lines and "1 skipped" in lines


def test_each_problem_names_the_release_the_stage_and_whether_a_retry_could_help():
    problems = view.problem_lines(RESULT_WITH_PROBLEMS)

    assert "0001108524-26-000056 failed during extraction" in problems[0]
    assert "3 attempts" in problems[0] and "can be retried later" in problems[0] and "model down" in problems[0]
    assert "0001108524-25-000300 was skipped: no press release exhibit" in problems[1]


def test_the_sec_data_version_is_named():
    assert view.data_line(RESULT) == "SEC data: live, refreshed after 24 hours"
    assert view.data_line(SNAPSHOT_RESULT) == "SEC data: frozen snapshot run-2026-12-01"


def test_nothing_shown_as_markdown_contains_an_unescaped_dollar_sign():
    shown = []
    for card in RESULT["cards"]:
        s = view.card_sections(card, RESULT["cik"])
        shown += [s["headline"], s["excerpt"], s["reason"] or "", s["range_line"] or "", *s["filed_lines"], *s["notes"]]
    for item in RESULT["guidance"]:
        s = view.guidance_sections(item, RESULT["cik"])
        shown += [s["headline"], s["excerpt"], s["reason"] or "", s["range_line"] or "", *s["filed_lines"], *s["notes"]]
    shown += view.problem_lines(RESULT_WITH_PROBLEMS)

    assert shown and not [text for text in shown if UNESCAPED_DOLLAR.search(text)]
