import json
from decimal import Decimal

import pytest

from evaluation import make_seed
from evaluation.dataset import DatasetError, load_dataset
from evaluation.extract_eval import evaluate_extraction
from evaluation.metrics import classification_report, lower_bound_when_all_correct, per_category_accuracy, prf
from evaluation.run import main, render, run_extraction, run_verification
from evaluation.verify_eval import evaluate_verification


def example(identifier="e1", text="Salesforce announced results for its second quarter fiscal 2027 ended July 31, 2026. Revenue of $11.3 billion", **overrides):
    record = {
        "id": identifier, "provenance": "synthetic", "release_text": text,
        "facts": [{"canonical_concept": "revenue", "gaap_basis": "GAAP", "start_date": "2026-05-01", "end_date": "2026-07-31", "value": 11345000000}],
        "claims": [{"quote": "Revenue of $11.3 billion", "claim_type": "reported", "metric": "revenue", "value_low": 11.3e9, "value_high": 11.3e9,
                    "expected": "supported", "categories": ["revenue"]}],
    }
    record.update(overrides)
    return record


def write(tmp_path, *records, name="d.jsonl"):
    path = tmp_path / name
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def test_precision_recall_and_f1_follow_their_definitions():
    result = prf(tp=3, fp=1, fn=2)

    assert result["precision"] == pytest.approx(0.75)
    assert result["recall"] == pytest.approx(0.6)
    assert result["f1"] == pytest.approx(2 * 0.75 * 0.6 / 1.35)


def test_undefined_ratios_are_none_not_zero():
    assert prf(0, 0, 0) == {"precision": None, "recall": None, "f1": None}
    assert prf(0, 2, 0)["recall"] is None and prf(0, 2, 0)["precision"] == 0.0


def test_the_classification_report_matches_a_hand_computed_example():
    pairs = [("A", "A")] * 3 + [("A", "B")] + [("B", "B")] * 2 + [("B", "A")]

    report = classification_report(pairs, ["A", "B"])

    assert report["confusion_matrix"] == {"A": {"A": 3, "B": 1}, "B": {"A": 1, "B": 2}}
    assert report["accuracy"] == pytest.approx(5 / 7)
    assert report["per_class"]["A"]["precision"] == pytest.approx(0.75)
    assert report["per_class"]["B"]["recall"] == pytest.approx(2 / 3)
    assert report["macro_f1"] == pytest.approx((0.75 + 2 / 3) / 2)
    assert report["per_class"]["A"]["support"] == 4


def test_a_class_with_no_gold_examples_does_not_drag_down_the_macro_score():
    report = classification_report([("A", "A")], ["A", "B"])

    assert report["macro_f1"] == 1.0 and report["per_class"]["B"]["support"] == 0


def test_an_empty_report_has_no_accuracy():
    assert classification_report([], ["A"])["accuracy"] is None


def test_category_accuracy_counts_a_claim_in_every_category_it_carries():
    rows = [{"categories": ["x", "y"], "expected": "a", "predicted": "a"}, {"categories": ["x"], "expected": "a", "predicted": "b"}]

    result = per_category_accuracy(rows)

    assert result["x"] == {"claims": 2, "correct": 1, "accuracy": 0.5}
    assert result["y"]["accuracy"] == 1.0


def test_a_valid_dataset_loads_with_a_stable_hash(tmp_path):
    path = write(tmp_path, example())

    first, digest = load_dataset(path)
    second, digest_again = load_dataset(path)

    assert first == second and digest == digest_again and len(digest) == 64


@pytest.mark.parametrize("mutate, message", [
    (lambda e: e.pop("facts"), "missing 'facts'"),
    (lambda e: e.update(provenance="made_up"), "provenance"),
    (lambda e: e["claims"][0].update(quote="not in the text"), "not in the release text"),
    (lambda e: e["claims"][0].update(expected="maybe"), "expected must be one of"),
    (lambda e: e["claims"][0].update(metric="eps"), "metric must be one of"),
    (lambda e: e["claims"][0].update(claim_type="forecast"), "claim_type"),
    (lambda e: e["claims"][0].update(value_low=None, value_high=None), "needs value_low or value_high"),
    (lambda e: e.update(claims=[]), "at least one claim"),
    (lambda e: e["claims"][0].pop("categories"), "missing 'categories'"),
])
def test_a_malformed_example_is_rejected_with_its_line_number(tmp_path, mutate, message):
    record = example()
    mutate(record)

    with pytest.raises(DatasetError, match=message):
        load_dataset(write(tmp_path, record))


def test_duplicate_ids_invalid_json_and_empty_files_are_rejected(tmp_path):
    with pytest.raises(DatasetError, match="duplicate"):
        load_dataset(write(tmp_path, example("x"), example("x")))
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="not valid JSON"):
        load_dataset(bad)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="no examples"):
        load_dataset(empty)


def test_out_of_scope_claims_need_no_label_or_value(tmp_path):
    record = example()
    record["release_text"] += " EPS of $3.44"
    record["claims"].append({"quote": "EPS of $3.44", "claim_type": "reported", "metric": "revenue", "expected": "n/a", "categories": ["scope_eps"], "in_scope": False})

    examples, _ = load_dataset(write(tmp_path, record))

    assert len(evaluate_verification(examples)["rows"]) == 1


def test_verification_evaluation_runs_the_real_pipeline_stages():
    result = evaluate_verification([example()])

    row = result["rows"][0]
    assert (row["expected"], row["predicted"]) == ("supported", "supported")
    assert result["reported"]["accuracy"] == 1.0 and result["guidance"] is None


def test_a_wrong_label_is_reported_as_an_error_and_a_false_accept():
    wrong = example()
    wrong["claims"][0]["expected"] = "contradicted"

    section = evaluate_verification([wrong])["reported"]

    assert section["accuracy"] == 0.0
    assert [e["predicted"] for e in section["errors"]] == ["supported"]
    assert len(section["false_accepts"]) == 1 and section["false_contradictions"] == []


def test_a_false_contradiction_is_listed_separately():
    wrong = example()
    wrong["claims"][0].update(quote="Revenue of $11.9 billion", value_low=11.9e9, value_high=11.9e9, expected="supported")
    wrong["release_text"] = wrong["release_text"].replace("$11.3 billion", "$11.9 billion")

    section = evaluate_verification([wrong])["reported"]

    assert len(section["false_contradictions"]) == 1


def test_a_claim_the_pipeline_drops_is_scored_as_dropped():
    record = example(text="Salesforce announced results for its second quarter fiscal 2027 ended July 31, 2026. Raises revenue guidance by $200M")
    record["claims"] = [{"quote": "Raises revenue guidance by $200M", "claim_type": "guidance", "metric": "revenue", "value_low": 200e6, "value_high": 200e6,
                         "expected": "dropped", "categories": ["guidance"]}]

    assert evaluate_verification([record])["guidance"]["accuracy"] == 1.0


def test_the_evaluation_would_have_caught_the_original_flat_two_percent_rule(monkeypatch):
    examples, _ = load_dataset()

    def flat_two_percent(claim, fact, prior_fact=None):
        actual = Decimal(str(fact["value"]))
        if claim.metric != "revenue":
            return {"verdict": "supported", "difference": 0.0, "abstention_reason": None}
        gap = abs(Decimal(str(claim.value_low)) - actual) / actual
        return {"verdict": "supported" if gap <= Decimal("0.02") else "contradicted", "difference": float(gap), "abstention_reason": None}

    monkeypatch.setattr("evaluation.verify_eval.check_claim", flat_two_percent)

    section = evaluate_verification(examples)["reported"]

    assert section["accuracy"] < 0.85
    missed = {e["id"].split("#")[0] for e in section["false_accepts"]}
    assert {"synthetic-q2-high-revenue", "synthetic-q2-high-revenue-flat-band-case", "synthetic-q2-boundary-outside"} <= missed


def test_the_evaluation_would_have_caught_overwriting_historical_periods(monkeypatch):
    from core.extraction import claims as claims_module
    from core.extraction.references import PeriodDecision

    examples, _ = load_dataset()

    def always_the_release_period(quote, number, tokens, model_period_end, context):
        return PeriodDecision(context.period_end, "release_period", "current", None)

    monkeypatch.setattr(claims_module, "resolve_period", always_the_release_period)

    section = evaluate_verification(examples)["reported"]

    wrong = {e["id"].split("#")[0] for e in section["errors"]}
    assert "synthetic-historical-supported" in wrong
    assert any(e["predicted"] == "contradicted" and e["expected"] == "supported" for e in section["false_contradictions"])


def test_the_evaluation_would_have_caught_trusting_an_unverified_model_number(monkeypatch):
    from core.extraction import claims as claims_module
    from core.extraction.numbers import NumberMatch, parse_numbers

    examples, _ = load_dataset()
    real = claims_module.match_claim_numbers

    def trusting(quote, metric, low, high):
        match = real(quote, metric, low, high)
        if match.status == "matched":
            return match
        token = parse_numbers(quote)[0] if parse_numbers(quote) else None
        return NumberMatch("matched", token, token) if token else match

    monkeypatch.setattr(claims_module, "match_claim_numbers", trusting)

    errors = {e["id"].split("#")[0] for e in evaluate_verification(examples)["reported"]["errors"]}

    assert "synthetic-invented-value" in errors


def gold_claim(quote, low, category="revenue", claim_type="reported", metric="revenue", in_scope=True):
    return {"quote": quote, "claim_type": claim_type, "metric": metric, "value_low": low, "value_high": low,
            "expected": "met" if claim_type == "guidance" else "supported", "categories": [category], "in_scope": in_scope}


def extraction_example():
    text = "Revenue of $11.3 billion, up 11% Y/Y. Raises guidance to $46 billion. Non-GAAP EPS of $3.44."
    record = example("x1", text=text)
    record["claims"] = [
        gold_claim("Revenue of $11.3 billion", 11.3e9, "revenue"),
        gold_claim("Raises guidance to $46 billion", 46e9, "guidance", "guidance"),
        {**gold_claim("Non-GAAP EPS of $3.44", None, "scope_eps", in_scope=False), "value_high": None},
    ]
    return record


def prediction(quote, low, claim_type="reported", metric="revenue"):
    return {"claim_quote": quote, "claim_type": claim_type, "metric": metric, "value_low": low, "value_high": low}


def test_perfect_predictions_score_perfectly():
    predictions = {"x1": [prediction("Revenue of $11.3 billion", 11.3e9), prediction("Raises guidance to $46 billion", 46e9, "guidance")]}

    result = evaluate_extraction([extraction_example()], predictions)

    assert (result["overall"]["tp"], result["overall"]["fp"], result["overall"]["fn"]) == (2, 0, 0)
    assert result["overall"]["f1"] == 1.0


def test_a_missed_claim_lowers_recall_and_is_listed():
    result = evaluate_extraction([extraction_example()], {"x1": [prediction("Revenue of $11.3 billion", 11.3e9)]})

    assert result["overall"]["recall"] == 0.5 and result["overall"]["precision"] == 1.0
    assert [e["kind"] for e in result["errors"]] == ["missed"]
    assert result["per_category"]["guidance"]["fn"] == 1


def test_an_invented_claim_lowers_precision():
    predictions = {"x1": [prediction("Revenue of $11.3 billion", 11.3e9), prediction("Raises guidance to $46 billion", 46e9, "guidance"),
                          prediction("Revenue of $99 billion", 99e9)]}

    result = evaluate_extraction([extraction_example()], predictions)

    assert result["overall"]["precision"] == pytest.approx(2 / 3)
    assert result["errors"][0]["kind"] == "extra"


def test_a_claim_extracted_from_an_out_of_scope_sentence_is_a_false_positive():
    predictions = {"x1": [prediction("Revenue of $11.3 billion", 11.3e9), prediction("Raises guidance to $46 billion", 46e9, "guidance"),
                          prediction("Non-GAAP EPS of $3.44", 3.44e9)]}

    result = evaluate_extraction([extraction_example()], predictions)

    assert result["overall"]["fp"] == 1 and result["overall"]["fn"] == 0


def test_a_wrong_value_or_type_is_not_a_match():
    predictions = {"x1": [prediction("Revenue of $11.3 billion", 11.4e9), prediction("Raises guidance to $46 billion", 46e9, "reported")]}

    result = evaluate_extraction([extraction_example()], predictions)

    assert result["overall"]["tp"] == 0 and result["overall"]["fp"] == 2 and result["overall"]["fn"] == 2


def test_two_predictions_cannot_both_claim_the_same_gold_claim():
    predictions = {"x1": [prediction("Revenue of $11.3 billion", 11.3e9), prediction("Revenue of $11.3 billion, up 11%", 11.3e9)]}

    result = evaluate_extraction([extraction_example()], predictions)

    assert result["overall"]["tp"] == 1 and result["overall"]["fp"] == 1


def test_an_example_with_no_predictions_counts_everything_as_missed():
    result = evaluate_extraction([extraction_example()], {})

    assert result["overall"]["fn"] == 2 and result["overall"]["precision"] is None


def test_the_command_line_writes_identical_results_every_time(tmp_path):
    first, second = tmp_path / "a.json", tmp_path / "b.json"

    assert main(["verify", "--out", str(first)]) == 0
    assert main(["verify", "--out", str(second)]) == 0

    assert first.read_bytes() == second.read_bytes()


def test_the_report_names_the_dataset_hash_and_every_error():
    result = run_verification()

    text = render(result)

    assert result["dataset"]["sha256"] in text
    assert "gold \\ predicted" in text and "false accepts:" in text and "per category accuracy" in text


def test_extraction_can_be_scored_from_a_saved_predictions_file(tmp_path):
    dataset = write(tmp_path, extraction_example())
    predictions = tmp_path / "p.jsonl"
    predictions.write_text(json.dumps({"id": "x1", "claims": [prediction("Revenue of $11.3 billion", 11.3e9)]}) + "\n", encoding="utf-8")

    result = run_extraction(dataset, predictions_path=predictions)

    assert result["overall"]["tp"] == 1 and result["predictions"]["source"] == str(predictions)


def test_extraction_without_predictions_or_a_live_run_is_a_usage_error(tmp_path):
    with pytest.raises(SystemExit):
        main(["extract", "--dataset", str(write(tmp_path, example()))])


def test_the_seed_file_is_exactly_what_the_builder_produces():
    expected = "\n".join(json.dumps(r, sort_keys=True) for r in make_seed.build()) + "\n"

    assert make_seed.OUTPUT.read_text(encoding="utf-8") == expected


def test_the_seed_covers_every_required_kind_of_claim():
    examples, _ = load_dataset()
    categories = {c for e in examples for claim in e["claims"] for c in claim["categories"]}

    assert {"supported", "contradicted", "unverifiable", "historical_comparison", "gaap_non_gaap", "percentage", "revenue", "guidance", "scope_eps"} <= categories
    assert {e["provenance"] for e in examples} == {"verbatim_quote_reconstructed_context", "synthetic_perturbation", "synthetic"}


def test_every_seed_label_is_reproduced_by_the_pipeline():
    examples, _ = load_dataset()

    result = evaluate_verification(examples)

    assert result["reported"]["errors"] == [] and result["guidance"]["errors"] == []


def test_a_perfect_score_on_a_small_sample_still_leaves_a_wide_interval():
    assert lower_bound_when_all_correct(30) == pytest.approx(0.8843, abs=1e-3)
    assert lower_bound_when_all_correct(11) == pytest.approx(0.715, abs=1e-3)
    assert lower_bound_when_all_correct(1000) > 0.996
    assert lower_bound_when_all_correct(0) is None


def test_the_report_warns_when_a_perfect_score_comes_from_few_claims():
    text = render(run_verification())

    assert "exact 95% lower bound on true accuracy is only 88.4%" in text
