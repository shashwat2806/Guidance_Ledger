# Remediation report

## How this was done, and what it proves

I could not open your repository, so the work was done on a **reconstruction** built from the code delivered in this conversation. I never saw your `core/verification/verifier.py` or the test files for the verifier, evidence cards, matching, XBRL ingestion, deduplication, the SEC client, the filing documents or the health check. Every number below comes from running pytest in that reconstruction. **Your own full test run is the real verification**; if anything fails there, it is most likely in a file I could not see.

## 1. Status of the nine issues

| # | Issue | Status |
|---|---|---|
| 1 | Release period overwrote historical claim periods | **Fixed.** Each claim's number is classified as current, prior year, prior quarter, fiscal-label or ambiguous from its own text. A period is never silently overwritten. |
| 2 | LLM numbers were not verified | **Fixed.** A deterministic parser reads the quote; a claim whose values are not in its quote is flagged and can never be verified. |
| 3 | Flat 2% tolerance | **Fixed in the pipeline** by a new checker driven by stated precision. The old `verifier.py` is untouched and no longer called; remove it after you have reviewed it (see limitations). |
| 4 | `passages.py` and `release.py` not in the pipeline | **Fixed in code.** The pipeline reads whole releases in sentence-aware passages with ids and offsets. Live behavior on real releases is not yet measured. |
| 5 | No evaluation framework | **Built, with a limit.** Harness, metrics, dataset format and a 41-claim constructed seed set exist and were run. A real-world labelled set and extraction metrics need your releases and the model, so they are not done. |
| 6 | Cache stored post-processed claims | **Fixed.** Only the raw model reply is cached; every deterministic step re-runs on load. |
| 7 | SEC cache never expired | **Fixed.** Expiry, live and snapshot modes, content hashes, fetch times and source URLs. |
| 8 | GAAP assumed, SEC facts hard-coded GAAP | **Fixed.** A four-state basis (GAAP, non-GAAP, adjusted, unknown) resolved from evidence; SEC facts carry a taxonomy-derived basis. |
| 9 | One failure could end a whole run | **Fixed.** Failures are isolated per passage and per release, classified, retried where useful, and summarized. |

## 2. Files

**New:** `core/dates.py`, `core/extraction/numbers.py`, `references.py`, `basis.py`, `core/verification/precision.py`, `checker.py`, `core/ingestion/sec_store.py`, the `evaluation/` package (`metrics.py`, `dataset.py`, `verify_eval.py`, `extract_eval.py`, `run.py`, `make_seed.py`, `data/seed.jsonl`), and `docs/`.

**Modified:** `core/extraction/claims.py`, `periods.py`, `passages.py`, `release.py`, `cache.py`, `core/verification/matching.py`, `evidence.py`, `core/guidance/scoring.py`, `core/ingestion/xbrl.py`, `core/pipeline.py`, `ui/view.py`, `ui/app.py`.

## 3. What changed, and why

**Issue 1: `core/extraction/references.py`, `claims.py: _enrich`.** `with_release_period` is gone. For each claim the number that carries it is located, and the text around it is read: a comparison word before it ("compared to", "from") plus a prior-year or prior-quarter cue after it, or a fiscal label earlier than the release's own. Current claims take the release period; prior-year and prior-quarter figures get the period derived from it; an uncited comparison ("up from $10.2 billion") has no period and abstains. A period the model stated that the quote does not support makes the claim ambiguous rather than being overwritten.

**Issue 2: `numbers.py`.** Parses `$11.3 billion`, `$11.3B`, `$450 million`, `$450M`, `$1.25 trillion`, `11.3%`, `11 percent`, `1,250,000,000`, ranges with shared or separate units, negatives (minus sign, accounting parentheses, direction words), and qualifiers (approximately, at least, up to). Each figure keeps its stated decimals. `match_claim_numbers` confirms the model's values against the quote; on success the parsed value replaces the model's float and its precision is stored as evidence. Mismatches, scale errors and sign errors are flagged, and `evidence.py` and the checker abstain on them.

**Issue 3: `precision.py`, `checker.py`.** A claim stated to the nearest $0.1 billion accepts filed figures from half a tenth below to half a tenth above, "up 11%" accepts 10.5% to 11.5%, and each end of a range uses its own precision. Boundaries are inclusive, so a figure exactly at the rounding edge is never falsely contradicted. Floors and ceilings are open-ended. There is no materiality threshold: the verdict uses rounding only, and the relative gap is reported separately for any later policy. The checker also repeats the comparability checks (prior period before current, similar lengths, 350 to 380 days apart) and, deliberately, does not use the SEC's `fiscal_year` or `fiscal_period` metadata, which are tagged per filing and inconsistently.

**Issue 4: `passages.py`, `release.py`, `pipeline.py`.** Whole releases are split into passages that end at sentence boundaries with overlap, each with an id and original offsets. Passages with no revenue or guidance signal and number-heavy tables are skipped. Claims record `passage_id`, `passage_start` and `passage_end`; spans are shifted back to whole-release offsets; duplicates from overlapping passages are removed, keeping the number-verified copy. Table rows with no period words of their own are dated from the nearest preceding header such as "Q3 FY27 Guidance". `EXTRACTION_MODE=head` restores the old first-5,000-characters behavior.

**Issue 5: `evaluation/`.** See `docs/EVALUATION.md`.

**Issue 6: `claims.py`, `cache.py`.** `extract_claims` is now `request_claims` (model call and retries) then `parse_claims` (structure only) then `postprocess_claims` (spans, numbers, basis, period). The cache stores only the raw reply with a schema version, the model, a hash of the prompt, the call settings and a hash of the passage text; any change invalidates the entry. Old-format files are never read and `purge_legacy_entries` removes them. Corrupt or unparseable entries are treated as misses.

**Issue 7: `sec_store.py`.** Each URL keeps a history of fetches (time and content hash); bodies are stored once per hash. Live mode refreshes data older than `SEC_CACHE_TTL_HOURS` and raises `StaleDataError` if the refresh fails rather than quietly using old data (unless `allow_stale=True`, and then it is marked). `freeze(id)` writes an immutable snapshot of every source used; snapshot mode serves only those sources, verifies their hashes, and never touches the network.

**Issue 8: `basis.py`, `xbrl.py`.** Order of evidence: explicit words in the quote (GAAP, non-GAAP, adjusted), the cue next to the number ("in constant currency" or "Y/Y"), the nearest preceding section label, and finally whether the release also reports a non-GAAP version of the same measure. If it does not, an unqualified figure is GAAP by elimination (recorded as inferred). If it does, the basis is **unknown**: a match is still supported, but a mismatch is never called a contradiction. SEC facts carry `taxonomy` and a basis derived from it; only GAAP-basis facts are matched.

**Issue 9: `claims.py`, `release.py`, `pipeline.py`.** Errors are classified as transient (retried with doubling waits, no pointless final wait), permanent (not retried) or invalid response. A failed passage leaves the rest of its release intact; a failed release leaves the other releases intact; undownloadable releases are listed as skipped. The run result has a `run` section (totals, processed, partial, failed, skipped, claims, verdicts, failures with attempts and retryability, skips with reasons) and `format_run_report` prints it. `checkpoint=` saves partial results after every release; interrupts are never swallowed.

## 4. Tests

Tests in new files:

| File | Tests |
|---|---|
| `tests/test_numbers.py` | 62 |
| `tests/test_precision.py` | 21 |
| `tests/test_references.py` | 26 |
| `tests/test_basis.py` | 22 |
| `tests/test_checker.py` | 24 |
| `tests/test_xbrl_basis.py` | 10 |
| `tests/test_sec_store.py` | 24 |
| `tests/test_evaluation.py` | 41 |
| **New files total** | **230** |

Tests in rewritten files (they replace the earlier files of the same name):

| File | Tests |
|---|---|
| `tests/test_claims.py` | 54 |
| `tests/test_periods.py` | 12 |
| `tests/test_guidance.py` | 41 |
| `tests/test_cache.py` | 16 |
| `tests/test_passages.py` | 16 |
| `tests/test_release.py` | 14 |
| `tests/test_pipeline.py` | 23 |
| `tests/test_ui_view.py` | 31 |
| `tests/test_ui_app.py` | 10 |
| **Rewritten files total** | **217** |

**Result in the reconstruction: 447 passed, 0 failed.**

Tests that exercise the original behavior and would have failed under it include: `test_the_example_from_the_review_a_prior_year_amount_is_not_a_current_claim`, `test_a_historical_comparison_figure_is_not_given_the_release_period` (issue 1); `test_a_value_the_model_invented_is_flagged_not_verified`, `test_a_sign_error_is_a_mismatch_with_a_specific_reason` (issue 2); `test_the_example_from_the_review_11_55_billion_against_11_345_billion_is_contradicted`, `test_the_flat_two_percent_band_no_longer_decides_anything` (issue 3); `test_the_whole_release_is_read_not_just_the_first_five_thousand_characters` (issue 4); `test_changing_the_post_processing_takes_effect_on_the_next_run_without_the_model` (issue 6); `test_a_failed_release_does_not_stop_the_others_and_is_recorded` (issue 9). Three mutation tests in `test_evaluation.py` re-introduce the flat tolerance, the period overwrite and the trusting of unverified numbers, and assert that the evaluation dataset catches each.

Tests I replaced because they asserted the behavior being fixed: the release-period-replaces-model-period test (`test_periods.py`), the flat rounding-slack test (`test_guidance.py`), and the post-processed-claims cache tests (`test_cache.py`).

## 5. Evaluation results

The seed set (37 examples, 41 scored claims) gave **100% on 30 reported claims and 100% on 11 guidance claims, with no false accepts and no false contradictions**. This is a regression result on constructed cases, not real-world accuracy: the exact 95% lower bounds are 88.4% and 71.5%. Simulating the original flat tolerance on the same data gives 63.3% with 10 false accepts. Extraction precision, recall and F1 were **not** measured. Details and limits: `docs/EVALUATION.md`.

## 6. Remaining limitations

1. **The old `verifier.py` is still in the repository.** I never saw it, so I did not edit it. The pipeline no longer calls it. Its own tests still pass against it. Paste it and I will remove or merge it.
2. **Whole-release extraction is untested on live releases.** An earlier live run with a similar approach produced noise (table fragments, cut sentences). The new filters address those cases in tests, but the live result may still contain more abstained cards. Compare `EXTRACTION_MODE=head` and `full` before relying on it.
3. **Heuristics.** Period and basis cues are fixed lists of phrases; a phrasing outside them abstains, never guesses. A growth row beside constant-currency figures abstains rather than assuming the first column is GAAP.
4. **Fourth-quarter claims still abstain.** Deriving a quarter as the full year minus nine months is not implemented.
5. **No real-world labelled dataset and no extraction metrics yet.**
6. **Files I could not see** (`test_xbrl_ingestion`, `test_evidence`, `test_matching`, `test_dedupe`) may need a small update. The likeliest is an exact-dictionary comparison in the XBRL tests, because facts now carry a `taxonomy` key.
7. **Snapshots are explicit.** `freeze()` must be called by the code that ran the pipeline; it is not yet a command-line option.

## 7. Architectural improvements

Separate raw model output, parsing, deterministic enrichment and verification; evidence in every claim (numbers, basis source, period source, passage); precision as data rather than a threshold; reproducible SEC data; failures as results rather than exceptions; one dataset that guards each fixed behavior.

## 8. How to run

See the numbered steps in the chat message, and `docs/ARCHITECTURE.md` for configuration.
