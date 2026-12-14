# Related work

GuidanceLedger checks what a company says in its own earnings release against what it files with the SEC. The closest published systems check something different: numbers produced by LLMs.

| Work | What it checks | How it decides | Verdicts |
|---|---|---|---|
| VeriFin (Hall, Shome, Eiers; Stevens Institute of Technology; arXiv 2608.10213) | Numerical answers an LLM gives about SEC filings, mainly 10-Ks | An LLM proposes a verification plan, operands are grounded in filed XBRL facts, and a Z3 solver decides | Verified, Violated, Abstain |
| FinVerify (Guan, Chen, Meng, Liu; NeurIPS 2026 workshop "Who Verifies the Agents?"; arXiv 2611.20423) | Numerical claims made by financial agents | An LLM structures the claim, deterministic validators run five protocols from an error taxonomy built on 190 wrong agent trajectories, and Z3 checks authoritative formulas | Accept, Reject, Abstain |
| NumTrace (Zhu et al.; arXiv 2610.34887) | Whether a cited number is bound to the right entity, concept, period, unit and scope | Value, binding and support are judged separately on 540 questions over 2,163 SEC documents | Pass or fail on each of the three |
| earnings-disclosure-signal-engine (open source) | Nothing. An LLM extracts structured claims from Item 2.02 releases and uses them as features to predict post-announcement volatility | LLM extraction, with an evaluation harness for extraction quality | None |
| Fast Numbers, Slow Language (Yu, Liu, Zhang, He; University of Rochester; arXiv 2606.29734) | Nothing. It turns earnings-call language, including guidance direction, into trading signals | LLM scoring of call transcripts | None |

## What GuidanceLedger does differently

- It checks the company's own statements from the Item 2.02 press release: reported revenue and growth, and forward guidance.
- It never issues `supported` or `contradicted` without the claim's exact character span in the release, a deterministic confirmation of every number in that quote, and a matching filed XBRL fact, each with its accession number. Without all of them, the answer is `insufficient_evidence`.
- It follows guidance over time. Once the guided period is reported, guidance is scored against the filed actual (`met`, `exceeded`, `missed`), and earlier statements for the same period are marked `withdrawn_superseded`.

## What it borrows

FinVerify's error categories and NumTrace's binding idea describe the failures these rules target:

| Failure | FinVerify category | NumTrace dimension | GuidanceLedger rule |
|---|---|---|---|
| Wrong period | Temporal Integrity | period | Period resolution: the release's own period, prior-year and prior-quarter cues, fiscal labels, and abstention when a comparison names no period |
| Number not in the source | Source Fidelity | support | The quote must be found in the release; every number is re-parsed from it; spans and accession numbers are stored |
| Not comparable | Comparability | unit, scope | GAAP-only comparison, a basis resolver that never assumes GAAP when the release also reports a non-GAAP version, and a dollar-scale check |

VeriFin's rounding rule inspired the tolerance: a claim is held to the precision it states.

## Prior art on guidance tracking

Scoring guidance against reported results already exists outside academic work. Commercial tools such as Marvin Labs' Guidance Scorecard and FinCatch describe beat, meet and miss scoring against reported financials, and the open-source projects say-vs-do and earnings-tracker track management promises and validate quoted text. GuidanceLedger does not claim these ideas as new. What it adds is the combination: each verdict is deterministic, cited to the character in the release and to a filed XBRL fact, abstains when evidence is missing, and can be reproduced from public filings.

## Current limits

- Revenue and revenue growth only.
- GAAP comparisons only. Non-GAAP, constant-currency, organic and adjusted claims abstain, and so does a claim whose basis is unknown. Some commercial trackers compare adjusted figures; this project does not.
- Fourth-quarter figures are not filed on their own, so fourth-quarter claims currently abstain.
- Table rows with no period words are dated from the nearest preceding table header. A growth row that sits beside constant-currency figures abstains.
- Validated end to end on one company (Salesforce). The `contradicted` path is covered by tests and a constructed dataset, not by real cases.
- No real-world accuracy has been measured. A 41-claim constructed dataset exists as a regression harness; extraction precision and recall have not been run.

## Evaluation plan

Report what comparable papers report: precision among decided claims, false-accept rate, abstention rate and exact 95% confidence intervals, with extraction quality measured separately from verdict quality, on a labelled set that includes real contradicted cases such as restated figures.

## References

- VeriFin: https://arxiv.org/abs/2608.10213
- FinVerify: https://arxiv.org/abs/2611.20423
- NumTrace: https://arxiv.org/abs/2610.34887
- Fast Numbers, Slow Language: https://arxiv.org/abs/2606.29734
- earnings-disclosure-signal-engine: https://github.com/itsameaditya/earnings-disclosure-signal-engine
- Marvin Labs, Guidance Tracking: https://www.marvin-labs.com/features/guidance-tracking/
- FinCatch, Management Guidance Extraction and Analysis: https://www.fincatch.io/blog/Management-Guidance-Extraction-and-Analysis
- say-vs-do: https://github.com/DeekshaVempa/say-vs-do
- earnings-tracker: https://github.com/sislamova2223-sketch/earnings-tracker
