import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from tests.ui_fixture import OLD_FORMAT_RESULT, RESULT, RESULT_WITH_PROBLEMS, SNAPSHOT_RESULT

APP = str(Path(__file__).resolve().parent.parent / "ui" / "app.py")


def save(directory, result=RESULT):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{result['ticker']}.json").write_text(json.dumps(result), encoding="utf-8")


def open_page(monkeypatch, directory):
    monkeypatch.setenv("RUNS_DIR", str(directory))
    return AppTest.from_file(APP, default_timeout=60).run()


def test_the_page_shows_a_saved_run(monkeypatch, tmp_path):
    save(tmp_path / "runs")

    page = open_page(monkeypatch, tmp_path / "runs")

    assert not page.exception
    assert page.title[0].value == "GuidanceLedger"
    assert [m.value for m in page.metric] == ["2", "3", "0", "1", "1", "1", "2"]
    assert len(page.dataframe) == 2


def test_opening_another_evidence_card_shows_its_details_and_accepted_range(monkeypatch, tmp_path):
    save(tmp_path / "runs")
    page = open_page(monkeypatch, tmp_path / "runs")

    page.selectbox(key="claim_card").select_index(2).run()

    assert not page.exception
    assert page.subheader[0].value.startswith("Supported")
    assert any("11.1" in block.value for block in page.markdown if block.value.startswith("> "))
    assert any("are consistent with it" in block.value for block in page.markdown)


def test_an_abstained_claim_shows_its_reason_as_a_warning(monkeypatch, tmp_path):
    save(tmp_path / "runs")
    page = open_page(monkeypatch, tmp_path / "runs")

    page.selectbox(key="claim_card").select_index(3).run()

    assert not page.exception
    assert "no filed quarter revenue figure" in page.warning[0].value


def test_a_guidance_statement_can_be_opened(monkeypatch, tmp_path):
    save(tmp_path / "runs")
    page = open_page(monkeypatch, tmp_path / "runs")

    page.selectbox(key="guidance_card").select_index(2).run()

    assert not page.exception
    assert any("Superseded" in s.value for s in page.subheader)


def test_every_saved_company_appears_in_the_picker(monkeypatch, tmp_path):
    save(tmp_path / "runs")
    save(tmp_path / "runs", {**RESULT, "ticker": "NOW"})

    page = open_page(monkeypatch, tmp_path / "runs")

    assert page.sidebar.selectbox[0].options == ["CRM", "NOW"]


def test_with_no_saved_runs_the_page_explains_what_to_do(monkeypatch, tmp_path):
    (tmp_path / "empty").mkdir()

    page = open_page(monkeypatch, tmp_path / "empty")

    assert not page.exception
    assert "No saved analysis" in page.info[0].value


def test_the_sidebar_summarizes_the_run_and_the_sec_data_used(monkeypatch, tmp_path):
    save(tmp_path / "runs")

    page = open_page(monkeypatch, tmp_path / "runs")

    sidebar_text = " ".join(block.value for block in page.sidebar.markdown)
    assert "2 of 2 releases fully processed" in sidebar_text
    assert [c.value for c in page.sidebar.caption] == ["SEC data: live, refreshed after 24 hours"]
    assert len(page.sidebar.warning) == 0


def test_failed_and_skipped_releases_are_shown_as_warnings(monkeypatch, tmp_path):
    save(tmp_path / "runs", RESULT_WITH_PROBLEMS)

    page = open_page(monkeypatch, tmp_path / "runs")

    assert not page.exception
    warnings = [w.value for w in page.sidebar.warning]
    assert len(warnings) == 2
    assert "failed during extraction" in warnings[0] and "was skipped" in warnings[1]


def test_a_frozen_snapshot_is_named(monkeypatch, tmp_path):
    save(tmp_path / "runs", SNAPSHOT_RESULT)

    page = open_page(monkeypatch, tmp_path / "runs")

    assert [c.value for c in page.sidebar.caption] == ["SEC data: frozen snapshot run-2026-12-01"]


def test_a_run_saved_before_the_new_fields_existed_still_renders(monkeypatch, tmp_path):
    save(tmp_path / "runs", OLD_FORMAT_RESULT)

    page = open_page(monkeypatch, tmp_path / "runs")
    page.selectbox(key="claim_card").select_index(0).run()

    assert not page.exception
    assert not any("are consistent with it" in block.value for block in page.markdown)
