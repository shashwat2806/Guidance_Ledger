# Evaluation

## What is measured

Two stages are measured separately, because a good verdict on a wrong extraction proves nothing.

- **Verification** (`python -m evaluation.run verify`): given a claim, the release text and the filed facts, does the deterministic pipeline give the right verdict? It runs the real post-processing, matching, checker and guidance scoring. No model is called, so it is exactly reproducible.
- **Extraction** (`python -m evaluation.run extract --live` or `--predictions FILE`): does the model find the right claims? Predicted claims are matched to labelled ones by claim type, metric, values and overlapping quote. This stage needs the model, so it is run by you.

## Dataset format

`evaluation/data/seed.jsonl` has one example per line:

```json
{"id": "...", "provenance": "synthetic", "release_text": "...", "release_period_end": "2026-04-30",
 "facts": [{"canonical_concept": "revenue", "gaap_basis": "GAAP", "start_date": "...", "end_date": "...", "value": 11345000000}],
 "claims": [{"quote": "...", "claim_type": "reported", "metric": "revenue", "value_low": 11300000000, "value_high": 11300000000,
             "expected": "supported", "categories": ["revenue", "supported"], "in_scope": true}]}
```

- `expected` is the correct verdict for reported claims (`supported`, `contradicted`, `insufficient_evidence`, `dropped`) and the correct outcome for guidance (`met`, `exceeded`, `missed`, `insufficient_evidence`, `dropped`).
- `in_scope: false` marks sentences a correct extractor must ignore (EPS, margins). They are never scored by verification and any claim extracted from them counts as an extraction false positive.
- The loader rejects malformed examples with their line number, including quotes that are not in the release text.

## Provenance, and what the seed set is and is not

| Provenance | Examples | Meaning |
|---|---|---|
| `verbatim_quote_reconstructed_context` | 9 | The quote is verbatim from a Salesforce release as printed by earlier runs; the opening sentence around it is reconstructed |
| `synthetic_perturbation` | 12 | A real quote with a number changed to create a contradiction, a boundary or a miss |
| `synthetic` | 16 | Constructed to exercise one rule (historical comparisons, basis, sign errors, scope) |

The filed facts are the values the system retrieved from SEC XBRL for Salesforce in earlier runs. Accession numbers are filled in only where they were seen.

**Labels were assigned by reasoning from the filed numbers and the rules, before the evaluation was run.** A disagreement between a label and the system would be reported as an error, not edited away.

## Metrics

Accuracy, precision, recall and F1 per class, macro F1, a confusion matrix, and per-category accuracy. For verification, two error lists matter most:

- **False accepts**: predicted `supported` or `met` when the label says otherwise.
- **False contradictions**: predicted `contradicted` when the label says otherwise.

## Results on the seed set

Run on the dataset with sha256 `c9b50ec24aae7b353ffbe6a4e45c733cc28ccb49e01826d330e42c6226360cb6`:

| Section | Scored claims | Accuracy | False accepts | False contradictions |
|---|---|---|---|---|
| Reported claims | 30 | 100% | 0 | 0 |
| Guidance | 11 | 100% | 0 | 0 |

**How to read this.** These cases were built by the same person who wrote the rules, so a perfect score shows that the harness works and that the rules do what they were designed to do. It does not show real-world accuracy. With 30 claims, even a perfect score leaves a 95% lower bound of only 88.4% (exact), and 71.5% for the 11 guidance claims.

**The harness does catch the original behaviors.** On the same dataset, simulating a flat 2% revenue tolerance (growth claims treated as always supported) drops reported accuracy to 63.3% with 10 false accepts. Simulating the old overwriting of historical periods drops it to 90.0% with 3 false contradictions. These are simulations of the rules described in the review, not measurements of the old code.

Extraction precision, recall and F1 have **not** been measured: they need the model. Run:

```
docker compose exec api python3 -m evaluation.run extract --live --save-predictions evaluation/predictions.jsonl
```

and later re-score the saved file without the model using `--predictions`.

## Limitations

- 37 examples and 41 scored claims from one company; no other company's formatting is represented.
- Only 9 examples carry a verbatim quote, and none has a real contradicted case. Real contradictions (restatements, changed figures) are the most valuable missing examples.
- One labeller, so no agreement measure.
- Extraction cannot be scored on realistic input yet: the examples are short excerpts, not whole releases.

## Building a real-world set

1. Pick releases from the saved SEC store (`cache/sec_store`).
2. For each release, copy the full text into `release_text` and the company's facts into `facts`.
3. Label every revenue and guidance claim in the text by hand, from the filings, without looking at the system's verdicts first. Include sentences the system should ignore.
4. Mark provenance honestly. Add real contradicted cases where they exist.
5. Run both evaluations, record the dataset hash, and report counts with intervals.
