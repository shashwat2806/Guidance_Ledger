import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from ui import view

st.set_page_config(page_title="GuidanceLedger", layout="wide")

runs = view.load_runs(Path(os.environ.get("RUNS_DIR", "cache/runs")))

st.title("GuidanceLedger")
st.caption(
    "Does what a company says about its revenue match what it files with the SEC? "
    "Every verdict points to the exact text and the filing behind it."
)

if not runs:
    st.info("No saved analysis yet. Run the pipeline for a company first, then reload this page.")
    st.stop()

ticker = st.sidebar.selectbox("Company", sorted(runs))
result = runs[ticker]
counts = view.summary_counts(result)

st.sidebar.markdown("**Releases analyzed**")
for release in result["releases"]:
    st.sidebar.markdown(f"- results for the period ending {release['period_end'] or 'unknown'} (filed {release['filing_date']})")

run_summary = view.run_lines(result)
if run_summary:
    st.sidebar.markdown("**This run**")
    for line in run_summary:
        st.sidebar.markdown(f"- {line}")
for problem in view.problem_lines(result):
    st.sidebar.warning(problem)
data_note = view.data_line(result)
if data_note:
    st.sidebar.caption(data_note)


def show(sections):
    st.subheader(sections["headline"])
    if sections["reason"]:
        st.warning(sections["reason"])
    said, filed = st.columns(2)
    with said:
        st.markdown("**What the company said**")
        st.markdown("> " + sections["excerpt"])
        st.markdown(sections["source_line"])
    with filed:
        st.markdown("**What the SEC filings show**")
        for line in sections["filed_lines"]:
            st.markdown("- " + line)
        if sections.get("range_line"):
            st.markdown(sections["range_line"])
    if sections["notes"]:
        st.markdown("**Rules applied**")
        for note in sections["notes"]:
            st.markdown("- " + note)


claims_tab, guidance_tab, about_tab = st.tabs(["Reported claims", "Guidance", "How it works"])

with claims_tab:
    first, second, third, fourth = st.columns(4)
    first.metric("Releases analyzed", counts["releases"])
    second.metric("Supported", counts["supported"])
    third.metric("Contradicted", counts["contradicted"])
    fourth.metric("Abstained", counts["abstained"])
    rows = view.card_rows(result)
    if not rows:
        st.info("No reported claims in this run.")
    else:
        st.dataframe(rows, hide_index=True)
        choice = st.selectbox(
            "Open an evidence card",
            range(len(rows)),
            format_func=lambda i: f"{rows[i]['Verdict']} | {rows[i]['Period ending']} | {rows[i]['Metric']} | {rows[i]['Claim']}",
            key="claim_card",
        )
        show(view.card_sections(result["cards"][choice], result.get("cik")))

with guidance_tab:
    first, second, third = st.columns(3)
    first.metric("Scored against actuals", counts["guidance_scored"])
    second.metric("Replaced by later guidance", counts["guidance_superseded"])
    third.metric("No filed figure to score against", counts["guidance_pending"])
    guidance_rows = view.guidance_rows(result)
    if not guidance_rows:
        st.info("No guidance statements in this run.")
    else:
        st.dataframe(guidance_rows, hide_index=True)
        choice = st.selectbox(
            "Open a guidance statement",
            range(len(guidance_rows)),
            format_func=lambda i: f"{guidance_rows[i]['Outcome']} | {guidance_rows[i]['Covers']} | {guidance_rows[i]['Metric']} | {guidance_rows[i]['Guided']}",
            key="guidance_card",
        )
        show(view.guidance_sections(result["guidance"][choice], result.get("cik")))

with about_tab:
    st.markdown(
        """
**The rule:** a language model reads the press release and picks out the claims. Plain code compares each claim with the company's own SEC filings. The model never decides a verdict.

**What a verdict needs:** the claim's exact text located in the release, every number in the claim confirmed in that text by a deterministic parser, and a matching filed figure for the same period. Without all three, the answer is "insufficient evidence", and that is a normal result, not an error.

**How close is close enough:** a claim is held to the precision it states. "$11.3 billion" accepts filed figures from $11.25 billion to $11.35 billion; "up 11%" accepts growth from 10.5% to 11.5%. There is no flat tolerance.

**Guidance:** a statement about a future period is scored only after that period is reported. When a company later raises or lowers its outlook, the earlier statement is marked as replaced and only the latest one is scored.

**Basis:** revenue comparisons use the GAAP figure the company files. A claim that says non-GAAP, constant currency, organic or adjusted is not compared. When a release reports both a GAAP and a non-GAAP version of a measure and the quote does not say which, the basis is unknown and a mismatch is never called a contradiction.

**Known limits:** a quarter-four figure is not filed on its own, so fourth-quarter claims usually abstain. This version covers revenue and revenue growth, and one company so far.
"""
    )
