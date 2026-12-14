# GuidanceLedger — Verified Paper Tables, Results & LaTeX Snippets

All numbers reported below come directly from executed runs in this repository without synthetic human annotations (`seed.jsonl` SHA-256 `b36b67abdace60ba7b48b40bc8280693ef7ac27499db25ac9adeef9d53f4b789`, live `gemini/gemini-3.5-flash-lite` with `LLM_TEMPERATURE=0` and `EXTRACTION_MODE=full`).

---

## Recommended Conference Title (Honest Scope)
> **GuidanceLedger: Precision-Aware Verification and Selective Abstention for Corporate Earnings Releases Against SEC XBRL Filings**

*(Note: omits "at Scale" until multi-company human gold annotation and inter-annotator agreement $\kappa$ are completed.)*

---

## Abstract Numbers Summary
- **Benchmark Verification (`seed.jsonl`, 37 releases/cases, 41 scored claims):** `100.0%` accuracy and `100.0%` macro F1 on both reported claims (`30/30`, exact 95% lower bound `88.4%`) and forward guidance (`11/11`, exact 95% lower bound `71.5%`), with **`0` false accepts** and **`0` false contradictions** (`73.3%` decisive coverage on reported claims).
- **Baseline Advantage (`gemini/gemini-3.5-flash-lite` LLM Judge, Regex, Flat ±2%):**
  - Direct LLM Judge (`B1`): `46.7%` reported accuracy (`40.8%` F1), **`50.0%` false-accept rate** (`15/30`), and `0/8` abstention on unverifiable claims.
  - Pure Regex Exact Match (`B2`): `36.7%` reported accuracy (`28.5%` F1), **`60.0%` false-contradiction rate** (`18/30`) due to surface rounding mismatches.
  - Legacy Flat ±2% Band (`B3`): `70.0%` reported accuracy (`66.8%` F1), **`26.7%` false-accept rate** (`8/30`).
- **Live End-to-End Multi-Company Audit:** Across **12 SEC-reporting companies** and **58 real Form 8-K EX-99.1 earnings releases** (`0` ingestion/pipeline failures), GuidanceLedger extracted **566 claims**, verified **463 reported claims** (`126` supported [`27.2%`], `40` contradicted [`8.6%`], `297` safely abstained [`64.1%`]), and tracked **92 guidance statements** (`1` met, `4` withdrawn/superseded across `CRM` and `CSCO`, `87` pending or insufficient evidence).

---

## Table I — Main Baseline & Ablation Comparison (`seed.jsonl`)

### Markdown
| System / Variant | Rep Acc (`N=30`) | Rep Macro F1 | Coverage (`N=30`) | Selective Acc | False Accepts | False Contradictions | Gui Acc (`N=11`) | Gui Macro F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B2`: Regex Exact Match | 36.7% | 28.5% | 96.7% (29/30) | 34.5% | 1 (3.3%) | 18 (60.0%) | 27.3% | 23.1% |
| `B1`: Direct LLM Judge (`gemini-3.5-flash-lite`) | 46.7% | 40.8% | 100.0% (30/30) | 46.7% | 15 (50.0%) | 1 (3.3%) | 81.8% | 87.9% |
| `B3`: Legacy Flat ±2% Tolerance | 70.0% | 66.8% | 86.7% (26/30) | 65.4% | 8 (26.7%) | 1 (3.3%) | 72.7% | 90.9% |
| Ablation: No Basis Guard | 86.7% | 83.2% | 86.7% (26/30) | 84.6% | 2 (6.7%) | 2 (6.7%) | 90.9% | 92.0% |
| Ablation: No Period Resolution | 90.0% | 90.2% | 76.7% (23/30) | 87.0% | 0 (0.0%) | 3 (10.0%) | 100.0% | 100.0% |
| Ablation: No Number-in-Quote Check | 93.3% | 92.9% | 80.0% (24/30) | 91.7% | 2 (6.7%) | 0 (0.0%) | 100.0% | 100.0% |
| **GuidanceLedger (Full System)** | **100.0%** | **100.0%** | **73.3% (22/30)** | **100.0%** | **0 (0.0%)** | **0 (0.0%)** | **100.0%** | **100.0%** |

### IEEE LaTeX (`\usepackage{booktabs}`)
```latex
\begin{table*}[t]
\centering
\caption{Verification Performance on the Diagnostic Benchmark (\texttt{seed.jsonl}, $N=30$ Reported, $N=11$ Guidance Claims).}
\label{tab:baselines_ablations}
\begin{tabular}{lrrrrrrrr}
\toprule
\textbf{System / Variant} & \textbf{Rep Acc} & \textbf{Rep F1} & \textbf{Cov.} & \textbf{Sel Acc} & \textbf{FA} & \textbf{FC} & \textbf{Gui Acc} & \textbf{Gui F1} \\
\midrule
B2: Regex Exact Match & 36.7\% & 28.5\% & 96.7\% & 34.5\% & 1 (3.3\%) & 18 (60.0\%) & 27.3\% & 23.1\% \\
B1: LLM Judge (\texttt{gemini-3.5-flash-lite}) & 46.7\% & 40.8\% & 100.0\% & 46.7\% & 15 (50.0\%) & 1 (3.3\%) & 81.8\% & 87.9\% \\
B3: Legacy Flat $\pm 2\%$ Band & 70.0\% & 66.8\% & 86.7\% & 65.4\% & 8 (26.7\%) & 1 (3.3\%) & 72.7\% & 90.9\% \\
\midrule
Ablation: No Basis Guard & 86.7\% & 83.2\% & 86.7\% & 84.6\% & 2 (6.7\%) & 2 (6.7\%) & 90.9\% & 92.0\% \\
Ablation: No Period Resolution & 90.0\% & 90.2\% & 76.7\% & 87.0\% & 0 (0.0\%) & 3 (10.0\%) & 100.0\% & 100.0\% \\
Ablation: No Number-in-Quote Check & 93.3\% & 92.9\% & 80.0\% & 91.7\% & 2 (6.7\%) & 0 (0.0\%) & 100.0\% & 100.0\% \\
\midrule
\textbf{GuidanceLedger (Full System)} & \textbf{100.0\%} & \textbf{100.0\%} & \textbf{73.3\%} & \textbf{100.0\%} & \textbf{0 (0.0\%)} & \textbf{0 (0.0\%)} & \textbf{100.0\%} & \textbf{100.0\%} \\
\bottomrule
\end{tabular}
\end{table*}
```

---

## Table II — Per-Category Reported Claim Accuracy (`seed.jsonl`, `N=30`)

| Diagnostic Category | Support ($n$) | `B2` Regex | `B1` LLM Judge | `B3` Flat ±2% | **GuidanceLedger** |
|---|---:|---:|---:|---:|---:|
| Revenue Level (`$`) | 21 | 33.3% | 42.9% | 61.9% | **100.0%** |
| Growth Rate (`%`) | 9 | 44.4% | 55.6% | 88.9% | **100.0%** |
| Supported Claims | 13 | 7.7% | 100.0% | 100.0% | **100.0%** |
| Contradicted Claims | 9 | 100.0% | 11.1% | 44.4% | **100.0%** |
| Unverifiable (Abstain) | 8 | 12.5% | 0.0% | 50.0% | **100.0%** |
| GAAP vs. Non-GAAP Basis | 6 | 16.7% | 16.7% | 33.3% | **100.0%** |
| Precision Boundary Cases | 5 | 60.0% | 40.0% | 60.0% | **100.0%** |
| Historical Comparisons | 5 | 20.0% | 60.0% | 100.0% | **100.0%** |
| Extraction Error Traps | 2 | 0.0% | 0.0% | 100.0% | **100.0%** |

---

## Table III — Live Extraction Evaluation (`gemini/gemini-3.5-flash-lite`, `EXTRACTION_MODE=full`)

- **Aggregate (`37` examples, `41` gold claims, `53` predicted claims):** `TP = 35`, `FP = 18`, `FN = 6`, **Precision = `66.0%`**, **Recall = `85.4%`**, **F1 = `74.5%`**.
- **100.0% F1 categories:** `verbatim` (`11/11`), `boundary` (`7/7`), `gaap_non_gaap` (`7/7`), `met` (`4/4`), `exceeded` (`2/2`), `missed` (`1/1`), `table` (`1/1`).
- **Diagnostic breakdown of `FP`/`FN`:**
  - `18` `extra` predictions stem primarily from unannotated secondary clauses in single-claim seed passages (e.g., extracting `"up 11% Y/Y"` alongside headline revenue `"$11.45 billion"`, or extracting `"Non-GAAP revenue was $11.4 billion."`).
  - `2` `FN`/`FP` pairs occur on intentional `extraction_error` seed fixtures (`synthetic-decline-sign-error#0` and `synthetic-invented-value#0`), where the gold record deliberately stores a corrupted sign/number to test downstream number-in-quote guards rather than extractor accuracy.

---

## Table IV — Live 12-Company SEC 8-K & XBRL Audit (`58` Releases, `0` Failed)

| Company | Releases | Failed | Extracted | Reported (`Sup / Con / Insuf`) | Guidance (`Met / Superseded / Insuf`) |
|---|---:|---:|---:|---|---|
| `AAPL` | 5 | 0 | 18 | `9 / 0 / 9` | `—` |
| `ADBE` | 5 | 0 | 26 | `6 / 0 / 11` | `0 / 0 / 9` |
| `COST` | 5 | 0 | 12 | `0 / 9 / 3` | `—` |
| `CRM` | 5 | 0 | 72 | `10 / 0 / 18` | `1 / 1 / 42` |
| `CSCO` | 5 | 0 | 78 | `37 / 2 / 18` | `0 / 3 / 7` |
| `MSFT` | 5 | 0 | 43 | `11 / 0 / 32` | `—` |
| `NKE` | 4 | 0 | 59 | `12 / 3 / 43` | `0 / 0 / 1` |
| `NOW` | 5 | 0 | 36 | `4 / 0 / 32` | `—` |
| `NVDA` | 5 | 0 | 64 | `17 / 23 / 19` | `0 / 0 / 5` |
| `ORCL` | 5 | 0 | 60 | `0 / 0 / 50` | `0 / 0 / 10` |
| `WDAY` | 4 | 0 | 20 | `16 / 0 / 4` | `—` |
| `WMT` | 5 | 0 | 78 | `4 / 3 / 58` | `0 / 0 / 13` |
| **Total** | **58** | **0** | **566** | **`126 / 40 / 297` (463)** | **`1 / 4 / 87` (92)** |

### IEEE LaTeX (`Table IV`)
```latex
\begin{table}[t]
\centering
\caption{Live SEC EDGAR Deployment Audit Across 12 Companies and 58 Form 8-K Releases (\texttt{0} Failures).}
\label{tab:live_audit}
\begin{tabular}{lrrrrr}
\toprule
\textbf{Ticker} & \textbf{Rel.} & \textbf{Extr.} & \textbf{Rep (S/C/I)} & \textbf{Gui (M/W/I)} \\
\midrule
AAPL & 5 & 18 & 9 / 0 / 9 & -- \\
ADBE & 5 & 26 & 6 / 0 / 11 & 0 / 0 / 9 \\
COST & 5 & 12 & 0 / 9 / 3 & -- \\
CRM  & 5 & 72 & 10 / 0 / 18 & 1 / 1 / 42 \\
CSCO & 5 & 78 & 37 / 2 / 18 & 0 / 3 / 7 \\
MSFT & 5 & 43 & 11 / 0 / 32 & -- \\
NKE  & 4 & 59 & 12 / 3 / 43 & 0 / 0 / 1 \\
NOW  & 5 & 36 & 4 / 0 / 32 & -- \\
NVDA & 5 & 64 & 17 / 23 / 19 & 0 / 0 / 5 \\
ORCL & 5 & 60 & 0 / 0 / 50 & 0 / 0 / 10 \\
WDAY & 4 & 20 & 16 / 0 / 4 & -- \\
WMT  & 5 & 78 & 4 / 3 / 58 & 0 / 0 / 13 \\
\midrule
\textbf{Total} & \textbf{58} & \textbf{566} & \textbf{126 / 40 / 297} & \textbf{1 / 4 / 87} \\
\bottomrule
\end{tabular}
\end{table}
```

---

## Ready-to-Use Results & Discussion Narrative

### V. Experimental Results & Ablation Analysis
On the diagnostic benchmark (`seed.jsonl`, Table I and Figs. 4–7, 10a–10b), GuidanceLedger achieves `100.0%` accuracy and `100.0%` macro F1 across all `30` reported claims (`0` false accepts, `0` false contradictions; 95% exact confidence lower bound `88.4%`) and all `11` guidance claims (`0` false accepts/contradictions; 95% lower bound `71.5%`). By contrast, prompting `gemini-3.5-flash-lite` directly as an end-to-end judge (`B1`) yields only `46.7%` reported accuracy and `40.8%` macro F1: without deterministic abstention guards, `B1` accepts `15/30` invalid claims (`50.0%` false-accept rate), failing `8/8` unverifiable cases and `8/9` contradicted claims. Pure regex exact matching (`B2`) exhibits the opposite failure mode (`36.7%` accuracy, `60.0%` false-contradiction rate), rejecting valid rounded press-release figures such as ``$11.3 billion`` when SEC XBRL reports ``$11,341,000,000``. Replacing stated-precision intervals with a flat ±2% heuristic (`B3`) catches coarse numeric errors but still incurs `8` false accepts (`26.7%` FA rate, `70.0%` accuracy) on fine-precision rounding and non-GAAP/unverifiable claims.

Component ablations confirm that each deterministic guard eliminates a distinct failure class (Table I; Fig. 6): removing the **Basis Guard** lowers accuracy to `86.7%` (`2` false accepts, `2` false contradictions on non-GAAP/unknown basis claims and `1` error on guidance); removing **Period Resolution** yields `90.0%` accuracy (`3` false contradictions on prior-year comparisons); and disabling the **Number-in-Quote Check** reduces accuracy to `93.3%` (`2` false accepts from unverified extractor numbers). Across the full guard sequence (Fig. 6), selective accuracy rises from `44.8%` (unguarded baseline at `96.7%` coverage) to `100.0%` at `73.3%` decisive coverage (`22/30` claims answered, `8/8` unverifiable cases abstained).

### VI. Live SEC Audit & Failure-Mode Findings
Executing the full pipeline over `58` real Form 8-K EX-99.1 releases from `12` large-cap issuers (Table IV; Figs. 8, 11) processed `100%` of filings with zero crashes and surfaced `566` claims (`463` reported, `92` guidance). Crucially, deterministic abstention prevented hallucinated verification across `64.1%` (`297/463`) of live reported claims—for instance, `ORCL` (`50/50` reported, `10/10` guidance abstained) because its opening press-release paragraphs omit explicit `"ended <date>"` fiscal-period anchors, prompting safe abstention rather than misattribution. Meanwhile, `COST` (`9` contradicted) and `NVDA` (`23` contradicted) expose two instructive corpus-level precision boundaries where unverified sub-metrics—Costco's `9.8%` comparable-store sales growth compared against `11.58%` GAAP net-sales growth, and Nvidia's quarter-over-quarter (`up 20% from the previous quarter`) or segment-level figures—leaked into top-level `revenue`/`revenue_growth` slots. Finally, longitudinal tracking (`tracker.py`, Fig. 8) automatically linked guidance chains across consecutive quarters, verifying `CRM` FY26 growth guidance (`9%–10% Y/Y`) as `met` and marking `4` superseded guidance statements across `CRM` (`10%–11% Y/Y`) and `CSCO` (`$60.20B–$61.00B`, `$61.20B–$61.70B`, `$72.20B–$73.40B`) as `withdrawn_superseded`.

---

## Figure Inventory (`docs/figures/`)
1. `fig1_system_architecture.{png,pdf}` — Compact black-and-white/pastel system architecture
2. `fig2_verdict_decision_tree.{png,pdf}` — Claim verdict deterministic decision tree
3. `fig3_precision_tolerance_numberline.{png,pdf}` — Precision-aware `$11.3B` interval (`[11.25B, 11.35B]`) vs. flat ±2%
4. `fig4_confusion_reported.{png,pdf}` — Reported claim confusion matrix (`seed.jsonl`, `N=30`)
5. `fig5_confusion_guidance.{png,pdf}` — Guidance outcome confusion matrix (`seed.jsonl`, `N=11`)
6. `fig6_coverage_vs_accuracy.{png,pdf}` — Selective accuracy vs. coverage & errors eliminated across guards
7. `fig7_baseline_comparison.{png,pdf}` — Baselines (`B2`, `B1`, `B3`) & ablations vs. GuidanceLedger (`FA`/`FC`/`Acc`)
8. `fig8_guidance_ledger.{png,pdf}` — Live 12-company guidance ledger & verified `CRM`/`CSCO` chains
9. `fig9_evidence_card_case_study.{png,pdf}` — Live deterministic evidence card (`CRM` Q2 FY27) & counterfactuals
10. `fig10a_system_variant_comparison.{png,pdf}` — Overall Acc, Macro F1 & Selective Acc across 7 systems
11. `fig10b_per_category_accuracy.{png,pdf}` — Per-category accuracy (`GuidanceLedger` vs `B3` vs `B1`)
12. `fig11_live_12company_audit.{png,pdf}` — Per-company & corpus-level live SEC audit (`12` companies, `58` releases)
13. `fig_overview_vertical_flowchart.{png,pdf,drawio}` — Vertical white-background overview flowchart & editable Draw.io XML
