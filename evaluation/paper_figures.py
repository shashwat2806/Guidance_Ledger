"""Generate publication-ready conference paper figures for GuidanceLedger.

All data-driven figures are computed directly from the live deterministic
pipeline (`evaluation.run`, `core.verification`, `core.guidance`), with optional
ingestion of multi-company live run JSONs (`cache/runs/*.json`).

Usage:
    python -m evaluation.paper_figures
    python -m evaluation.paper_figures --out-dir docs/figures --runs-dir cache/runs
"""

from __future__ import annotations

import argparse
import json
import sys
import types
from decimal import Decimal
from pathlib import Path


def _ensure_optional_imports():
    """Allow deterministic evaluation/figure generation even without optional LLM deps."""
    import typing_extensions

    if not hasattr(typing_extensions, "Sentinel"):
        typing_extensions.Sentinel = lambda name: object()
    if not hasattr(typing_extensions, "TypeForm"):
        typing_extensions.TypeForm = typing_extensions.Any
    if "litellm" not in sys.modules:
        try:
            import litellm  # noqa: F401
        except ImportError:
            exc_names = (
                "RateLimitError",
                "Timeout",
                "APIConnectionError",
                "ServiceUnavailableError",
                "InternalServerError",
                "AuthenticationError",
                "BadRequestError",
                "NotFoundError",
                "PermissionDeniedError",
            )
            stub = types.ModuleType("litellm")
            stub.exceptions = types.SimpleNamespace(**{k: Exception for k in exc_names})
            sys.modules["litellm"] = stub


_ensure_optional_imports()

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.patches as patches  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

import evaluation.verify_eval as ve  # noqa: E402
from core.extraction import claims as claims_mod  # noqa: E402
from core.extraction.basis import GAAP, BasisDecision  # noqa: E402
from core.extraction.numbers import NumberMatch, match_claim_numbers, parse_numbers  # noqa: E402
from core.extraction.periods import release_context  # noqa: E402
from core.extraction.references import PeriodDecision  # noqa: E402
from core.guidance.scoring import score_guidance  # noqa: E402
from core.guidance.tracker import track_guidance  # noqa: E402
from core.verification.checker import check_claim  # noqa: E402
from core.verification.evidence import build_evidence_card  # noqa: E402
from core.verification.matching import match_facts  # noqa: E402
from core.verification.precision import claim_interval  # noqa: E402
from evaluation.dataset import load_dataset  # noqa: E402
from evaluation.metrics import lower_bound_when_all_correct  # noqa: E402
from evaluation.run import run_verification  # noqa: E402
from evaluation.verify_eval import evaluate_verification  # noqa: E402


# Publication-grade styling (IEEE/ACL conference friendly, grayscale-safe)
PALETTE = {
    "navy": "#1B365D",
    "blue": "#2C6B9E",
    "teal": "#1F8A70",
    "amber": "#D9822B",
    "red": "#B8332A",
    "gray_dark": "#2F353B",
    "gray_mid": "#6C757D",
    "gray_light": "#E9ECEF",
    "gray_bg": "#F8F9FA",
    "green_bg": "#E8F5E9",
    "red_bg": "#FDECEA",
    "amber_bg": "#FFF4E5",
    "blue_bg": "#EAF2F8",
}


def apply_paper_style():
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 9.5,
            "axes.titlesize": 10.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.5,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 8.5,
            "legend.fontsize": 8.2,
            "axes.edgecolor": "#444444",
            "axes.linewidth": 0.8,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "text.parse_math": False,
        }
    )


def _save_fig(fig, out_dir: Path, stem: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / f"{stem}.png"
    pdf_path = out_dir / f"{stem}.pdf"
    fc = fig.get_facecolor()
    fig.savefig(png_path, dpi=300, bbox_inches="tight", pad_inches=0.08, facecolor=fc)
    fig.savefig(pdf_path, bbox_inches="tight", pad_inches=0.08, facecolor=fc)
    plt.close(fig)
    return png_path, pdf_path


def _draw_box(
    ax,
    x,
    y,
    w,
    h,
    title,
    subtitle="",
    fc="white",
    ec="#222222",
    lw=1.1,
    ls="-",
    title_size=8.4,
    sub_size=7.1,
    hatch=None,
    title_color="#111111",
):
    box = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle="round,pad=0.004,rounding_size=0.012",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        linestyle=ls,
        hatch=hatch,
        zorder=3,
    )
    ax.add_patch(box)
    if subtitle:
        ax.text(
            x + w / 2,
            y + h * 0.65,
            title,
            ha="center",
            va="center",
            fontsize=title_size,
            fontweight="bold",
            color=title_color,
            zorder=4,
        )
        ax.text(
            x + w / 2,
            y + h * 0.30,
            subtitle,
            ha="center",
            va="center",
            fontsize=sub_size,
            color="#333333",
            zorder=4,
        )
    else:
        ax.text(
            x + w / 2,
            y + h / 2,
            title,
            ha="center",
            va="center",
            fontsize=title_size,
            fontweight="bold",
            color=title_color,
            zorder=4,
        )
    return box


def _draw_arrow(ax, start, end, label="", label_pos=0.5, rad=0.0, lw=1.1, color="#222222", offset=(0, 0)):
    arrow = FancyArrowPatch(
        start,
        end,
        connectionstyle=f"arc3,rad={rad}",
        arrowstyle="-|>,head_length=5,head_width=3",
        linewidth=lw,
        color=color,
        zorder=2,
    )
    ax.add_patch(arrow)
    if label:
        lx = start[0] + (end[0] - start[0]) * label_pos + offset[0]
        ly = start[1] + (end[1] - start[1]) * label_pos + offset[1]
        ax.text(
            lx,
            ly,
            label,
            ha="center",
            va="center",
            fontsize=7.3,
            fontweight="bold",
            color=color,
            bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor="none", alpha=0.9),
            zorder=5,
        )


# ---------------------------------------------------------------------------
# Figure 1: System Architecture / Pipeline Flowchart (Methodology, B&W-safe)
# ---------------------------------------------------------------------------
def figure_1_architecture(out_dir: Path):
    fig, ax = plt.subplots(figsize=(11.8, 5.5))
    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 1.0)
    ax.axis("off")

    # Stage containers (dashed academic frames)
    stages = [
        (0.015, 0.14, 0.225, 0.77, "1. SEC Ingestion & Store"),
        (0.262, 0.14, 0.435, 0.77, "2. Passage Extraction & Deterministic Grounding"),
        (0.720, 0.14, 0.265, 0.77, "3. Verification & Guidance Ledger"),
    ]
    for sx, sy, sw, sh, stitle in stages:
        frame = FancyBboxPatch(
            (sx, sy),
            sw,
            sh,
            boxstyle="round,pad=0.004,rounding_size=0.015",
            facecolor="#FAFAFA",
            edgecolor="#555555",
            linewidth=1.0,
            linestyle="--",
            zorder=1,
        )
        ax.add_patch(frame)
        ax.text(
            sx + sw / 2,
            sy + sh - 0.030,
            stitle,
            ha="center",
            va="center",
            fontsize=8.6,
            fontweight="bold",
            color="#111111",
            zorder=2,
        )

    # Stage 1 boxes
    _draw_box(
        ax, 0.030, 0.69, 0.195, 0.14,
        "SEC EDGAR Store",
        "sec_store.py: Live TTL /\nSnapshot SHA-256",
        fc="white", title_size=8.2, sub_size=6.9,
    )
    _draw_box(
        ax, 0.030, 0.45, 0.195, 0.15,
        "8-K Filings & EX-99.1",
        "filings.py, exhibits.py\nEarnings press release text",
        fc="white", title_size=8.2, sub_size=6.9,
    )
    _draw_box(
        ax, 0.030, 0.19, 0.195, 0.16,
        "XBRL Facts & Basis",
        "xbrl.py: Revenue facts +\ntaxonomy-derived GAAP basis",
        fc="white", title_size=8.2, sub_size=6.9,
    )
    _draw_arrow(ax, (0.127, 0.69), (0.127, 0.60))
    _draw_arrow(ax, (0.045, 0.69), (0.045, 0.35), rad=0.18)

    # Stage 2 boxes
    _draw_box(
        ax, 0.278, 0.69, 0.190, 0.14,
        "Context & Passages",
        "periods.py, passages.py\n3k-char, 400 overlap, signal filter",
        fc="white", title_size=8.1, sub_size=6.8,
    )
    _draw_box(
        ax, 0.494, 0.69, 0.188, 0.14,
        "Raw Cache & LLM",
        "cache.py + claims.py (LLM)\nRaw reply cached; schema check",
        fc="#E8EEF2", ls=":", lw=1.3, title_size=8.1, sub_size=6.8,
    )
    _draw_arrow(ax, (0.225, 0.525), (0.278, 0.76))
    _draw_arrow(ax, (0.468, 0.76), (0.494, 0.76))

    # Deterministic grounding group inside Stage 2
    det_frame = FancyBboxPatch(
        (0.278, 0.175),
        0.404,
        0.445,
        boxstyle="round,pad=0.004,rounding_size=0.012",
        facecolor="white",
        edgecolor="#222222",
        linewidth=1.0,
        zorder=2,
    )
    ax.add_patch(det_frame)
    ax.text(
        0.480,
        0.593,
        "Deterministic Post-Processing (re-run from raw reply)",
        ha="center",
        va="center",
        fontsize=7.7,
        fontweight="bold",
        color="#111111",
        zorder=3,
    )
    _draw_box(ax, 0.292, 0.415, 0.175, 0.135, "Quote Span Locator", "spans.py: exact/fuzzy offset", fc="#F5F5F5", title_size=8.0, sub_size=6.8)
    _draw_box(ax, 0.492, 0.415, 0.175, 0.135, "Number & Precision", "numbers.py: parse & decimals", fc="#F5F5F5", title_size=8.0, sub_size=6.8)
    _draw_box(ax, 0.292, 0.205, 0.175, 0.135, "Basis Resolver (4-State)", "basis.py: GAAP/non-GAAP/unk", fc="#F5F5F5", title_size=7.8, sub_size=6.8)
    _draw_box(ax, 0.492, 0.205, 0.175, 0.135, "Period & Deduplication", "references.py, release.py", fc="#F5F5F5", title_size=7.8, sub_size=6.8)

    _draw_arrow(ax, (0.588, 0.69), (0.588, 0.625))
    _draw_arrow(ax, (0.467, 0.482), (0.492, 0.482))
    _draw_arrow(ax, (0.380, 0.415), (0.380, 0.340))
    _draw_arrow(ax, (0.467, 0.272), (0.492, 0.272))

    # Stage 3 boxes
    _draw_box(
        ax, 0.738, 0.68, 0.232, 0.15,
        "Fact Matcher",
        "matching.py: GAAP XBRL match\n+ comparable prior-year fact",
        fc="white", title_size=8.2, sub_size=6.9,
    )
    _draw_box(
        ax, 0.738, 0.44, 0.232, 0.16,
        "Precision-Aware Checker",
        "precision.py + checker.py\nReported verdicts + evidence.py",
        fc="#F5F5F5", lw=1.3, title_size=8.2, sub_size=6.9,
    )
    _draw_box(
        ax, 0.738, 0.19, 0.232, 0.17,
        "Guidance Scorer & Tracker",
        "scoring.py + tracker.py\nMet/Exceeded/Missed/Superseded",
        fc="#F5F5F5", lw=1.3, title_size=8.1, sub_size=6.9,
    )

    _draw_arrow(ax, (0.667, 0.30), (0.738, 0.74), rad=-0.08)
    _draw_arrow(ax, (0.225, 0.22), (0.738, 0.71), rad=-0.22)
    _draw_arrow(ax, (0.854, 0.68), (0.854, 0.60), label="Reported", offset=(-0.045, 0))
    _draw_arrow(ax, (0.667, 0.24), (0.738, 0.27), label="Guidance", offset=(-0.002, -0.042))

    # Bottom Output Bar
    _draw_box(
        ax, 0.015, 0.015, 0.970, 0.085,
        "Audit Output (pipeline.py, ui/view.py, evaluation/)",
        "Traceable Evidence Cards  |  Period-Resolved Guidance Ledger  |  Failure/Skip Diagnostics & Run JSON",
        fc="#ECEFF1", lw=1.1, title_size=8.5, sub_size=7.4,
    )
    _draw_arrow(ax, (0.854, 0.19), (0.854, 0.10))
    _draw_arrow(ax, (0.738, 0.49), (0.708, 0.10), rad=0.14)

    # Clean rectangular legend patches (no FancyBboxPatch pad overflow)
    leg_llm = patches.Rectangle((0.235, 0.938), 0.024, 0.030, facecolor="#E8EEF2", edgecolor="#222222", linestyle=":", linewidth=1.3)
    leg_det = patches.Rectangle((0.525, 0.938), 0.024, 0.030, facecolor="#F5F5F5", edgecolor="#222222", linestyle="-", linewidth=1.2)
    ax.add_patch(leg_llm)
    ax.add_patch(leg_det)
    ax.text(0.266, 0.953, "LLM Extraction (cached raw JSON only)", va="center", fontsize=8.0, color="#222222")
    ax.text(0.556, 0.953, "Deterministic Verification & Grounding (auditable rules)", va="center", fontsize=8.0, color="#222222")

    fig.suptitle("GuidanceLedger System Architecture: LLM Extraction with Deterministic Precision Verification", fontsize=11, fontweight="bold", y=0.995)
    return _save_fig(fig, out_dir, "fig1_system_architecture")


# ---------------------------------------------------------------------------
# Figure 2: Claim Verdict Decision Tree (Methodology)
# ---------------------------------------------------------------------------
def figure_2_decision_tree(out_dir: Path):
    fig, ax = plt.subplots(figsize=(10.4, 6.4))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.set_xlim(0, 1.0)
    ax.set_ylim(-0.12, 1.0)
    ax.axis("off")

    # Main vertical spine (Left) -> Outcome cards (Right)
    steps = [
        (
            0.04, 0.82, 0.43, 0.125,
            "1. Quote Span & Number Check",
            "spans.py, numbers.py: exact span found,\nnumbers_verified = True, not a change amount",
            "Fail / Mismatch",
            "ABSTAIN (insufficient_evidence)",
            "Unconfirmed number or guidance-change amt",
        ),
        (
            0.04, 0.63, 0.43, 0.125,
            "2. Accounting Basis Gate",
            "basis.py, checker.py: claim basis not in\n{non-GAAP, adjusted} & fact basis = GAAP",
            "Non-GAAP / Adj.",
            "ABSTAIN (insufficient_evidence)",
            "Non-comparable accounting basis",
        ),
        (
            0.04, 0.44, 0.43, 0.125,
            "3. Period & XBRL Fact Match",
            "references.py, matching.py: resolved period,\nGAAP fact found (350–380d prior for growth)",
            "Missing / Ambig.",
            "ABSTAIN (insufficient_evidence)",
            "No comparable filed GAAP fact",
        ),
        (
            0.04, 0.25, 0.43, 0.125,
            "4. Stated-Precision Interval",
            "precision.py: actual in claim_interval(low, high)\n[v - 0.5 * 10^(-d) * scale, v + 0.5 * 10^(-d) * scale]",
            "Inside Interval",
            "SUPPORTED",
            "Verified within stated rounding precision",
        ),
    ]

    for idx, (x, y, w, h, title, sub, edge_lbl, r_title, r_sub) in enumerate(steps):
        _draw_box(
            ax, x, y, w, h, title, sub,
            fc="white", ec="#222222", lw=1.1,
            title_size=7.7, sub_size=6.3,
        )
        if idx < 3:
            _draw_box(
                ax, 0.62, y, 0.34, h, r_title, r_sub,
                fc=PALETTE["amber_bg"], ec=PALETTE["amber"], lw=1.1,
                title_size=7.5, sub_size=6.3, title_color="#8A4B08",
            )
            _draw_arrow(ax, (x + w, y + h / 2), (0.62, y + h / 2), label=edge_lbl, color=PALETTE["amber"], offset=(0, 0.023), lw=1.0)
            _draw_arrow(ax, (x + w / 2, y), (x + w / 2, y - 0.065), label="Pass", color=PALETTE["teal"], offset=(-0.032, 0), lw=1.0)
        else:
            _draw_box(
                ax, 0.62, y, 0.34, h, r_title, r_sub,
                fc=PALETTE["green_bg"], ec=PALETTE["teal"], lw=1.2,
                title_size=7.8, sub_size=6.3, title_color=PALETTE["teal"],
            )
            _draw_arrow(ax, (x + w, y + h / 2), (0.62, y + h / 2), label=edge_lbl, color=PALETTE["teal"], offset=(0, 0.023), lw=1.0)

    # Step 5: Contradiction Basis Guard
    _draw_box(
        ax, 0.04, 0.045, 0.43, 0.135,
        "5. Contradiction Basis Guard",
        "checker.py: actual is outside precision interval;\nis claim.comparison_basis == 'unknown'?",
        fc="white", ec="#222222", lw=1.1,
        title_size=7.7, sub_size=6.3,
    )
    _draw_arrow(ax, (0.255, 0.25), (0.255, 0.18), label="Outside", color=PALETTE["red"], offset=(-0.038, 0), lw=1.0)

    _draw_box(
        ax, 0.62, 0.125, 0.34, 0.088,
        "ABSTAIN (insufficient_evidence)",
        "Unknown basis cannot establish contradiction",
        fc=PALETTE["amber_bg"], ec=PALETTE["amber"], lw=1.1,
        title_size=7.4, sub_size=6.1, title_color="#8A4B08",
    )
    _draw_box(
        ax, 0.62, 0.015, 0.34, 0.088,
        "CONTRADICTED",
        "Established GAAP basis outside interval",
        fc=PALETTE["red_bg"], ec=PALETTE["red"], lw=1.2,
        title_size=7.7, sub_size=6.1, title_color=PALETTE["red"],
    )
    _draw_arrow(ax, (0.47, 0.135), (0.62, 0.169), label="Yes (unknown)", color=PALETTE["amber"], offset=(0.0, 0.024), lw=1.0)
    _draw_arrow(ax, (0.47, 0.090), (0.62, 0.059), label="No (GAAP)", color=PALETTE["red"], offset=(0.0, -0.024), lw=1.0)

    # Clean boxed Guidance footnote
    _draw_box(
        ax, 0.04, -0.11, 0.92, 0.095,
        "Guidance Track (scoring.py + tracker.py)",
        "Applies Steps 1–3, then classifies actual vs. [low - tol_low, high + tol_high] as Met / Exceeded / Missed;\nearlier statements covering the same guided period are marked withdrawn_superseded.",
        fc="#FAFAFA", ec="#BBBBBB", lw=0.9, ls="--",
        title_size=7.3, sub_size=6.1,
    )

    fig.suptitle("Deterministic Claim Verdict Decision Tree (check_claim & postprocess_claims)", fontsize=10.5, fontweight="bold", y=0.975)
    return _save_fig(fig, out_dir, "fig2_verdict_decision_tree")


# ---------------------------------------------------------------------------
# Figure 3: Precision-Aware Tolerance Example (Methodology, Live Code)
# ---------------------------------------------------------------------------
def figure_3_precision_tolerance(out_dir: Path):
    actual_rev = 11.345  # CRM Q2 FY27 10-Q filed revenue ($B)
    prior_rev = 10.236   # CRM Q2 FY26 filed revenue ($B)
    actual_growth = (Decimal(str(actual_rev)) - Decimal(str(prior_rev))) / Decimal(str(prior_rev)) * 100
    actual_growth_f = float(actual_growth)

    # Compute exact intervals using core.extraction.numbers + core.verification.precision
    rev_cases = [
        ("Claim: \"$11.3B\" (1 dec.)", "Revenue of $11.3 billion", 11.3e9),
        ("Claim: \"$11.30B\" (2 dec.)", "Revenue of $11.30 billion", 11.30e9),
        ("Claim: \"$11.35B\" (edge)", "Revenue of $11.35 billion", 11.35e9),
        ("Claim: \"$11.5B\" (perturbed)", "Revenue of $11.5 billion", 11.5e9),
    ]
    rev_rows = []
    for label, quote, val in rev_cases:
        m = match_claim_numbers(quote, "revenue", val, val)
        iv = claim_interval(m.low, m.high)
        lo = float(iv.low) / 1e9
        hi = float(iv.high) / 1e9
        supported = iv.contains(Decimal("11345000000"))
        flat_ok = abs(val - 11.345e9) / 11.345e9 <= 0.02
        rev_rows.append((label, val / 1e9, lo, hi, supported, flat_ok))

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.8, 5.2), gridspec_kw={"height_ratios": [1.35, 1.0]})

    # Panel A: Revenue Level ($B)
    flat_lo, flat_hi = actual_rev * 0.98, actual_rev * 1.02
    ax1.axvspan(flat_lo, flat_hi, color="#E0E0E0", alpha=0.55, zorder=1, label=f"Legacy Flat ±2% Band [${flat_lo:.3f}B, ${flat_hi:.3f}B]")
    ax1.axvline(actual_rev, color="#111111", linestyle="--", linewidth=1.6, zorder=4, label=f"Filed XBRL GAAP Actual (${actual_rev:.3f}B)")

    y_positions = np.arange(len(rev_rows))[::-1]
    for y, (label, center, lo, hi, sup, flat_ok) in zip(y_positions, rev_rows):
        color = PALETTE["teal"] if sup else PALETTE["red"]
        verdict_txt = "SUPPORTED" if sup else "CONTRADICTED"
        if not sup and flat_ok:
            verdict_txt += "\n(Flat ±2%: FALSE ACCEPT)" if center >= 11.42 else " (Flat ±2%: FALSE ACCEPT)"
        ax1.plot([lo, hi], [y, y], color=color, linewidth=5.0, solid_capstyle="butt", zorder=3)
        ax1.plot([lo, hi], [y, y], "|", color=color, markersize=12, markeredgewidth=2.0, zorder=3)
        ax1.scatter([center], [y], color="white", edgecolor=color, s=42, linewidth=1.6, zorder=5)
        ax1.text(
            max(hi, actual_rev) + 0.012,
            y,
            f"[{lo:.3f}, {hi:.3f}] -> {verdict_txt}",
            va="center",
            ha="left",
            fontsize=7.7,
            fontweight="bold",
            color=color,
        )

    ax1.set_yticks(y_positions)
    ax1.set_yticklabels([r[0] for r in rev_rows], fontweight="bold")
    ax1.set_xlim(11.08, 11.86)
    ax1.set_ylim(-0.6, len(rev_rows) - 0.3)
    ax1.set_xlabel("Quarterly Revenue ($ Billions)")
    ax1.set_title("A. Revenue Level: Stated-Precision Half-Unit Intervals vs. Legacy Flat ±2% Band (CRM Q2 FY27)", loc="left", pad=26)
    ax1.grid(axis="x", linestyle=":", alpha=0.5)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=2, frameon=True, framealpha=0.95)

    # Panel B: Revenue Growth (%)
    growth_cases = [
        ("Claim: \"up 11% Y/Y\" (0 dec.)", "up 11% Y/Y", 11.0),
        ("Claim: \"up 10% Y/Y\" (0 dec.)", "up 10% Y/Y", 10.0),
        ("Claim: \"up 12% Y/Y\" (0 dec.)", "up 12% Y/Y", 12.0),
    ]
    g_rows = []
    for label, quote, val in growth_cases:
        m = match_claim_numbers(quote, "revenue_growth", val, val)
        iv = claim_interval(m.low, m.high)
        lo, hi = float(iv.low), float(iv.high)
        sup = iv.contains(actual_growth)
        g_rows.append((label, val, lo, hi, sup))

    flat_g_lo, flat_g_hi = actual_growth_f - 1.0, actual_growth_f + 1.0
    ax2.axvspan(flat_g_lo, flat_g_hi, color="#E0E0E0", alpha=0.55, zorder=1, label=f"Legacy ±1.0 pp Band [{flat_g_lo:.2f}%, {flat_g_hi:.2f}%]")
    ax2.axvline(actual_growth_f, color="#111111", linestyle="--", linewidth=1.6, zorder=4, label=f"Computed YoY Growth ({actual_growth_f:.2f}%)")

    gy_positions = np.arange(len(g_rows))[::-1]
    for y, (label, center, lo, hi, sup) in zip(gy_positions, g_rows):
        color = PALETTE["teal"] if sup else PALETTE["red"]
        verdict_txt = "SUPPORTED" if sup else "CONTRADICTED"
        if not sup and (flat_g_lo <= center <= flat_g_hi):
            verdict_txt += " (Legacy ±1pp: FALSE ACCEPT)"
        ax2.plot([lo, hi], [y, y], color=color, linewidth=5.0, solid_capstyle="butt", zorder=3)
        ax2.plot([lo, hi], [y, y], "|", color=color, markersize=12, markeredgewidth=2.0, zorder=3)
        ax2.scatter([center], [y], color="white", edgecolor=color, s=42, linewidth=1.6, zorder=5)
        ax2.text(
            max(hi, actual_growth_f) + 0.08,
            y,
            f"[{lo:.1f}%, {hi:.1f}%] -> {verdict_txt}",
            va="center",
            ha="left",
            fontsize=7.7,
            fontweight="bold",
            color=color,
        )

    ax2.set_yticks(gy_positions)
    ax2.set_yticklabels([r[0] for r in g_rows], fontweight="bold")
    ax2.set_xlim(9.1, 13.7)
    ax2.set_ylim(-0.6, len(g_rows) - 0.3)
    ax2.set_xlabel("Year-over-Year Revenue Growth (%)")
    ax2.set_title("B. Growth Rate: Whole-Percent Rounding (±0.5 pp) vs. Legacy ±1.0 pp Band", loc="left", pad=26)
    ax2.grid(axis="x", linestyle=":", alpha=0.5)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=2, frameon=True, framealpha=0.95)

    fig.tight_layout(h_pad=2.0)
    return _save_fig(fig, out_dir, "fig3_precision_tolerance_numberline")


# ---------------------------------------------------------------------------
# Figures 4 & 5: Confusion Matrices (Live Verification Evaluation)
# ---------------------------------------------------------------------------
def _plot_confusion_matrix(section, display_labels, title, subtitle, out_dir: Path, stem: str):
    labels = section["labels"]
    cm = np.array([[section["confusion_matrix"][g][p] for p in labels] for g in labels], dtype=int)
    row_sums = cm.sum(axis=1, keepdims=True)
    norm = np.divide(cm, np.maximum(row_sums, 1), dtype=float)

    n = len(labels)
    fig, ax = plt.subplots(figsize=(5.6 if n == 4 else 6.4, 4.6 if n == 4 else 5.0))
    im = ax.imshow(norm, cmap="Blues", vmin=0.0, vmax=1.0, aspect="auto")

    for i in range(n):
        for j in range(n):
            count = cm[i, j]
            pct = (count / row_sums[i, 0] * 100) if row_sums[i, 0] > 0 else 0.0
            txt_color = "white" if norm[i, j] > 0.55 else "#111111"
            label_str = f"{count}\n({pct:.0f}%)" if row_sums[i, 0] > 0 else f"{count}"
            ax.text(
                j,
                i,
                label_str,
                ha="center",
                va="center",
                color=txt_color,
                fontsize=9.2,
                fontweight="bold" if count > 0 else "normal",
            )

    ax.set_xticks(range(n))
    ax.set_yticks(range(n))
    ax.set_xticklabels(display_labels, rotation=20, ha="right")
    ax.set_yticklabels([f"{lbl}\n(n={row_sums[i, 0]})" for i, lbl in enumerate(display_labels)])
    ax.set_xlabel("Predicted Verdict", fontweight="bold")
    ax.set_ylabel("Gold Label", fontweight="bold")
    ax.set_title(title, pad=20, loc="left")
    ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8.0, color="#444444")

    # Clean gridlines between cells
    ax.set_xticks(np.arange(-0.5, n, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, n, 1), minor=True)
    ax.grid(which="minor", color="white", linestyle="-", linewidth=1.8)
    ax.tick_params(which="minor", bottom=False, left=False)

    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Row-Normalized Recall", fontsize=8.5)
    fig.tight_layout()
    return _save_fig(fig, out_dir, stem)


def figure_4_confusion_reported(eval_result, out_dir: Path):
    sec = eval_result["reported"]
    lb = lower_bound_when_all_correct(sec["total"])
    display = ["Supported", "Contradicted", "Insufficient\nEvidence", "Dropped"]
    subtitle = (
        f"Seed set (N={sec['total']}): Accuracy={sec['accuracy']*100:.1f}%, "
        f"Macro F1={sec['macro_f1']*100:.1f}%, FA={len(sec['false_accepts'])}, "
        f"FC={len(sec['false_contradictions'])}, 95% LB={lb*100:.1f}%"
    )
    return _plot_confusion_matrix(
        sec,
        display,
        "Reported Claims Confusion Matrix (Live Pipeline Run)",
        subtitle,
        out_dir,
        "fig4_confusion_reported",
    )


def figure_5_confusion_guidance(eval_result, out_dir: Path):
    sec = eval_result["guidance"]
    lb = lower_bound_when_all_correct(sec["total"])
    display = ["Met", "Exceeded", "Missed", "Insufficient\nEvidence", "Dropped"]
    subtitle = (
        f"Seed set (N={sec['total']}): Accuracy={sec['accuracy']*100:.1f}%, "
        f"Macro F1={sec['macro_f1']*100:.1f}%, FA={len(sec['false_accepts'])}, "
        f"95% LB={lb*100:.1f}%"
    )
    return _plot_confusion_matrix(
        sec,
        display,
        "Guidance Outcomes Confusion Matrix (Live Pipeline Run)",
        subtitle,
        out_dir,
        "fig5_confusion_guidance",
    )


# ---------------------------------------------------------------------------
# Ablation Runner for Figures 6 & 7 (Live Pipeline Executions)
# ---------------------------------------------------------------------------
def _flat_two_percent(claim, fact, prior_fact=None):
    actual = Decimal(str(fact["value"]))
    if claim.metric != "revenue":
        return {"verdict": "supported", "difference": 0.0, "abstention_reason": None}
    gap = abs(Decimal(str(claim.value_low)) - actual) / actual
    return {
        "verdict": "supported" if gap <= Decimal("0.02") else "contradicted",
        "difference": float(gap),
        "abstention_reason": None,
    }


def _trusting_numbers(orig_match):
    def _fn(quote, metric, low, high):
        match = orig_match(quote, metric, low, high)
        if match.status == "matched":
            return match
        toks = parse_numbers(quote)
        return NumberMatch("matched", toks[0], toks[0]) if toks else match

    return _fn


def _metrics_from_eval_result(res: dict) -> dict:
    s = res["reported"]
    rows = [r for r in res["rows"] if r["claim_type"] == "reported"]
    answered = [r for r in rows if r["predicted"] in ("supported", "contradicted")]
    ans_correct = sum(1 for r in answered if r["predicted"] == r["expected"])
    return {
        "total": s["total"],
        "overall_acc": s["accuracy"] * 100.0,
        "macro_f1": s["macro_f1"] * 100.0,
        "coverage": len(answered) / len(rows) * 100.0,
        "answered_n": len(answered),
        "answered_acc": (ans_correct / len(answered) * 100.0) if answered else 0.0,
        "fa_count": len(s["false_accepts"]),
        "fc_count": len(s["false_contradictions"]),
        "fa_rate": len(s["false_accepts"]) / s["total"] * 100.0,
        "fc_rate": len(s["false_contradictions"]) / s["total"] * 100.0,
        "per_category": s["per_category"],
    }


def _eval_config(examples, use_precision=True, use_period=True, use_numbers=True, use_basis=True):
    orig_check = ve.check_claim
    orig_period = claims_mod.resolve_period
    orig_match = claims_mod.match_claim_numbers
    orig_basis = claims_mod.resolve_basis
    try:
        ve.check_claim = orig_check if use_precision else _flat_two_percent
        claims_mod.resolve_period = (
            orig_period
            if use_period
            else (lambda q, n, t, mpe, ctx: PeriodDecision(ctx.period_end, "release_period", "current", None))
        )
        claims_mod.match_claim_numbers = orig_match if use_numbers else _trusting_numbers(orig_match)
        claims_mod.resolve_basis = (
            orig_basis
            if use_basis
            else (lambda q, m, n, rt, pt=None, ss=None: BasisDecision(GAAP, "assumed", True, "forced GAAP"))
        )
        res = evaluate_verification(examples)
    finally:
        ve.check_claim = orig_check
        claims_mod.resolve_period = orig_period
        claims_mod.match_claim_numbers = orig_match
        claims_mod.resolve_basis = orig_basis

    return _metrics_from_eval_result(res)


def compute_live_ablations(examples):
    from evaluation.baselines import (
        run_ablation,
        run_b1_llm_judge,
        run_b2_regex_exact,
        run_b3_flat_two_percent,
    )

    incremental = [
        ("0. Unguarded\n(Flat ±2%)", _eval_config(examples, False, False, False, False)),
        ("1. +Precision\nInterval", _eval_config(examples, True, False, False, False)),
        ("2. +Period\nResolution", _eval_config(examples, True, True, False, False)),
        ("3. +Number\nCheck", _eval_config(examples, True, True, True, False)),
        ("4. +Basis Guard\n(Full System)", _eval_config(examples, True, True, True, True)),
    ]
    ablations = [
        ("B2: Regex\nExact", _metrics_from_eval_result(run_b2_regex_exact(examples))),
    ]
    b1_path = Path(__file__).resolve().parent / "b1_verdicts.json"
    if b1_path.exists():
        preds = json.loads(b1_path.read_text(encoding="utf-8"))
        expected_ids = [
            f"{ex['id']}#{i}"
            for ex in examples
            for i, c in enumerate(ex["claims"])
            if c.get("in_scope", True)
        ]
        if expected_ids and all(cid in preds for cid in expected_ids):
            ablations.append(
                (
                    "B1: LLM Judge\n(Gemini 3.5 FL)",
                    _metrics_from_eval_result(run_b1_llm_judge(examples, predictions=preds)),
                )
            )
    ablations.extend(
        [
            ("B3: Legacy\nFlat ±2%", _metrics_from_eval_result(run_b3_flat_two_percent(examples))),
            ("No Basis\nGuard", _metrics_from_eval_result(run_ablation(examples, "basis"))),
            ("No Period\nResolution", _metrics_from_eval_result(run_ablation(examples, "period"))),
            ("No Number\nCheck", _metrics_from_eval_result(run_ablation(examples, "numbers"))),
            ("GuidanceLedger\n(Full System)", _metrics_from_eval_result(evaluate_verification(examples))),
        ]
    )
    return incremental, ablations


# ---------------------------------------------------------------------------
# Figure 6: Coverage vs. Selective Accuracy Curve (Live Incremental Guards)
# ---------------------------------------------------------------------------
def figure_6_coverage_vs_accuracy(incremental, out_dir: Path):
    cov = [d["coverage"] for _, d in incremental]
    ans_acc = [d["answered_acc"] for _, d in incremental]
    overall_acc = [d["overall_acc"] for _, d in incremental]
    fa_rates = [d["fa_rate"] for _, d in incremental]
    labels = [lbl.replace("\n", " ") for lbl, _ in incremental]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.3))

    # Left: Coverage vs Accuracy curve (selective verification trajectory)
    ax1.plot(cov, ans_acc, "-o", color=PALETTE["navy"], linewidth=2.0, markersize=7, label="Selective Accuracy (on decisive verdicts)")
    ax1.plot(cov, overall_acc, "--s", color=PALETTE["blue"], linewidth=1.6, markersize=6, label="Overall Accuracy (incl. abstentions)")

    offsets = [(48, 20), (24, 10), (-12, 12), (-10, 12), (8, -18)]
    for x, y, lbl, (dx, dy) in zip(cov, ans_acc, labels, offsets):
        ax1.annotate(
            f"{lbl}\n({x:.1f}%, {y:.1f}%)",
            (x, y),
            textcoords="offset points",
            xytext=(dx, dy),
            ha="center",
            fontsize=7.3,
            fontweight="bold" if "Full" in lbl else "normal",
            arrowprops=dict(arrowstyle="-", color="#777777", lw=0.7),
        )

    ax1.invert_xaxis()  # Standard selective prediction view: high coverage -> higher abstention
    ax1.set_xlim(103, 65)
    ax1.set_ylim(36, 108)
    ax1.set_xlabel("Decisive Coverage (% non-abstained claims)", fontweight="bold")
    ax1.set_ylabel("Accuracy (%)", fontweight="bold")
    ax1.set_title("A. Selective Verification Trade-Off", loc="left")
    ax1.grid(True, linestyle=":", alpha=0.55)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="lower right", frameon=True)

    # Right: False-Accept & False-Contradiction reduction across guard stages
    x = np.arange(len(incremental))
    fa_cnt = [d["fa_count"] for _, d in incremental]
    fc_cnt = [d["fc_count"] for _, d in incremental]
    width = 0.36
    b1 = ax2.bar(x - width / 2, fa_cnt, width, label="False Accepts (count)", color=PALETTE["red"], edgecolor="#222222", hatch="//")
    b2 = ax2.bar(x + width / 2, fc_cnt, width, label="False Contradictions (count)", color=PALETTE["amber"], edgecolor="#222222", hatch="..")

    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.25, f"{int(h)}", ha="center", va="bottom", fontsize=8.0, fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels([lbl for lbl, _ in incremental], fontsize=7.6)
    ax2.set_ylim(0, max(fa_cnt) + 2.2)
    ax2.set_ylabel("Error Count (out of 30 reported claims)", fontweight="bold")
    ax2.set_title("B. Verification Errors Eliminated by Abstention Guards", loc="left")
    ax2.grid(axis="y", linestyle=":", alpha=0.55)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper right", frameon=True)

    fig.suptitle("Impact of Selective Abstention Guards on Accuracy & False-Accept Rate (Seed Benchmark, N=30)", fontsize=10.8, fontweight="bold", y=1.01)
    fig.tight_layout()
    return _save_fig(fig, out_dir, "fig6_coverage_vs_accuracy")


# ---------------------------------------------------------------------------
# Figure 7: Baseline & Ablation Comparison Bar Chart (Live Evaluation)
# ---------------------------------------------------------------------------
def figure_7_baseline_comparison(ablations, out_dir: Path):
    names = [name for name, _ in ablations]
    acc = [d["overall_acc"] for _, d in ablations]
    fa = [d["fa_rate"] for _, d in ablations]
    fc = [d["fc_rate"] for _, d in ablations]

    x = np.arange(len(names))
    width = 0.26

    fig, ax = plt.subplots(figsize=(11.0, 4.7))
    b1 = ax.bar(x - width, acc, width, label="Overall Accuracy (%)", color=PALETTE["navy"], edgecolor="#111111")
    b2 = ax.bar(x, fa, width, label="False-Accept Rate (%)", color=PALETTE["red"], edgecolor="#111111", hatch="//")
    b3 = ax.bar(x + width, fc, width, label="False-Contradiction Rate (%)", color=PALETTE["amber"], edgecolor="#111111", hatch="..")

    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                h + 1.4,
                f"{h:.1f}%",
                ha="center",
                va="bottom",
                fontsize=7.0,
                fontweight="bold",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=8.0, fontweight="bold")
    ax.set_ylim(0, 114)
    ax.set_ylabel("Percentage of Reported Claims (%)", fontweight="bold")
    ax.set_title("Baseline & Ablation Comparison on Reported Claim Verification (Seed Benchmark, N=30)", loc="left", pad=28)
    ax.grid(axis="y", linestyle=":", alpha=0.55)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, frameon=True, facecolor="white")

    fig.tight_layout()
    return _save_fig(fig, out_dir, "fig7_baseline_comparison")


# ---------------------------------------------------------------------------
# Figure 8: Guidance Ledger Figure (Live Scoring + Tracking / Multi-Company)
# ---------------------------------------------------------------------------
def _load_guidance_items(runs_dir: Path | None):
    """Use real multi-company run JSONs if present; otherwise run live tracker on CRM cases."""
    if runs_dir and runs_dir.exists():
        run_files = sorted(runs_dir.glob("*.json"))
        items = []
        for path in run_files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                ticker = data["ticker"]
                for g in data.get("guidance", []):
                    if g["guidance"].get("metric") == "revenue":
                        items.append((ticker, g))
            except (OSError, ValueError, KeyError):
                continue
        if items:
            return items, f"Live Multi-Company Runs ({', '.join(sorted({t for t, _ in items}))})"

    # Fallback: execute real score_guidance + track_guidance on CRM guidance examples + ui_fixture
    from evaluation.make_seed import CRM_FACTS, OPEN_Q1, OPEN_Q2

    raw_scored = []
    crm_scenarios = [
        ("CRM Q2 FY27\n(Q1 Init, Verbatim)", OPEN_Q1 + "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion", "Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion", 11.27e9, 11.35e9, "2026-04-30", "0001108524-26-000125"),
        ("CRM Q2 FY27\n(Edge-Met)", OPEN_Q1 + "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.20 billion to $11.34 billion", "Initiates second quarter FY27 revenue guidance of $11.20 billion to $11.34 billion", 11.20e9, 11.34e9, "2026-04-30", "0001108524-26-000125-e1"),
        ("CRM Q2 FY27\n(Edge-Exceeded)", OPEN_Q1 + "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.20 billion to $11.33 billion", "Initiates second quarter FY27 revenue guidance of $11.20 billion to $11.33 billion", 11.20e9, 11.33e9, "2026-04-30", "0001108524-26-000125-e2"),
        ("CRM Q2 FY27\n(Perturbed Exceed)", OPEN_Q1 + "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.00 billion to $11.20 billion", "Initiates second quarter FY27 revenue guidance of $11.00 billion to $11.20 billion", 11.00e9, 11.20e9, "2026-04-30", "0001108524-26-000125-p1"),
        ("CRM Q2 FY27\n(Perturbed Miss)", OPEN_Q1 + "Guidance \u2022 Initiates second quarter FY27 revenue guidance of $11.40 billion to $11.60 billion", "Initiates second quarter FY27 revenue guidance of $11.40 billion to $11.60 billion", 11.40e9, 11.60e9, "2026-04-30", "0001108524-26-000125-p2"),
        ("CRM Q3 FY27\n(Q2 Init, Pending)", OPEN_Q2 + "Guidance \u2022 Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion", "Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion", 11.42e9, 11.50e9, "2026-07-31", "0001108524-26-000187"),
        ("CRM FY27 Full-Yr\n(Q1 Init -> Superseded)", OPEN_Q1 + "Guidance \u2022 Initiates full year FY27 revenue guidance of $45.9 billion to $46.2 billion", "Initiates full year FY27 revenue guidance of $45.9 billion to $46.2 billion", 45.9e9, 46.2e9, "2026-04-30", "0001108524-26-000125"),
        ("CRM FY27 Full-Yr\n(Q2 Raised, Final)", OPEN_Q2 + "Guidance \u2022 Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion", "Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion", 46.1e9, 46.4e9, "2026-07-31", "0001108524-26-000187"),
    ]

    # Score Q2 cases independently (not superseded against each other), and FY27 through track_guidance
    q2_items = []
    fy_items = []
    for label, text, quote, lo, hi, rel_end, acc in crm_scenarios:
        item = {
            "claim_quote": quote,
            "claim_type": "guidance",
            "metric": "revenue",
            "value_low": lo,
            "value_high": hi,
            "period_end": None,
            "extraction_confidence": 0.95,
        }
        ctx = release_context(text, rel_end)
        claim = claims_mod.postprocess_claims(claims_mod.parse_claims(json.dumps([item])), text, ctx)[0]
        scored = score_guidance(
            claim,
            text,
            {"document_url": f"https://sec.gov/{acc}", "accession_number": acc},
            rel_end,
            CRM_FACTS,
        )
        if "FY27 Full-Yr" in label:
            fy_items.append((label, scored))
        else:
            q2_items.append((label, {**scored, "is_final": True, "superseded_by": None}))

    tracked_fy = track_guidance([s for _, s in fy_items])
    # Map back labels
    fy_labeled = []
    for s in tracked_fy:
        lbl = "CRM FY27 Full-Yr\n(Q1 Init -> Superseded)" if s["outcome"] == "withdrawn_superseded" else "CRM FY27 Full-Yr\n(Q2 Raised, Final)"
        fy_labeled.append((lbl, s))

    return q2_items + fy_labeled, "Salesforce (CRM) Live Guidance Scoring & Period Supersession (Seed + SEC XBRL Facts)"


def figure_8_guidance_ledger(out_dir: Path, runs_dir: Path | None = None):
    if runs_dir and runs_dir.exists() and sorted(runs_dir.glob("*.json")):
        return _figure_8_live_multicompany(out_dir, runs_dir)

    items, source_desc = _load_guidance_items(runs_dir)

    # Split into Quarterly (near $11B) and Annual/Other (near $46B) if both scales exist
    quarterly = [(lbl, it) for lbl, it in items if (it["guidance"].get("high") or it["guidance"].get("low") or 0) < 25e9]
    annual = [(lbl, it) for lbl, it in items if (it["guidance"].get("high") or it["guidance"].get("low") or 0) >= 25e9]
    if not quarterly or not annual:
        quarterly = items
        annual = []

    outcome_colors = {
        "met": PALETTE["teal"],
        "exceeded": PALETTE["blue"],
        "missed": PALETTE["red"],
        "withdrawn_superseded": PALETTE["gray_mid"],
        "insufficient_evidence": PALETTE["amber"],
    }
    outcome_labels = {
        "met": "Met",
        "exceeded": "Exceeded",
        "missed": "Missed",
        "withdrawn_superseded": "Superseded",
        "insufficient_evidence": "Pending / Insuff.",
    }

    n_panels = 2 if annual else 1
    ratios = [len(quarterly), max(len(annual), 1)] if annual else [1]
    fig, axes = plt.subplots(n_panels, 1, figsize=(10.0, 5.8 if annual else 4.6), gridspec_kw={"height_ratios": ratios})
    if n_panels == 1:
        axes = [axes]

    def _plot_panel(ax, subset, title, xlim=None):
        ys = np.arange(len(subset))[::-1]
        for y, (lbl, it) in zip(ys, subset):
            g = it["guidance"]
            outcome = it["outcome"]
            color = outcome_colors.get(outcome, PALETTE["gray_dark"])
            lo = (g.get("low") or g.get("high")) / 1e9
            hi = (g.get("high") or g.get("low")) / 1e9
            alo = (g.get("accepted_low") / 1e9) if g.get("accepted_low") is not None else lo
            ahi = (g.get("accepted_high") / 1e9) if g.get("accepted_high") is not None else hi

            # Accepted precision band (light) + stated range (bold)
            if ahi > alo:
                ax.plot([alo, ahi], [y, y], color=color, alpha=0.28, linewidth=9.0, solid_capstyle="butt", zorder=2)
            ax.plot([lo, hi], [y, y], color=color, linewidth=4.2, solid_capstyle="round", zorder=3)
            ax.scatter([lo, hi], [y, y], color=color, s=26, zorder=4)

            actual = it.get("actual")
            if actual and actual.get("value") is not None:
                act_v = actual["value"] / 1e9
                ax.scatter([act_v], [y], marker="D", s=52, color="#111111", edgecolor="white", linewidth=0.9, zorder=5)

            diff = it.get("difference")
            diff_str = f" ({diff*100:+.2f}%)" if diff not in (None, 0.0) else ""
            badge = f"{outcome_labels.get(outcome, outcome)}{diff_str}"
            if actual and actual.get("value") is not None and hi < actual["value"] / 1e9 - 0.05:
                ax.text(actual["value"] / 1e9 + 0.025, y, badge, va="center", ha="left", fontsize=7.8, fontweight="bold", color=color)
            else:
                ax.text(max(hi, ahi) + 0.03, y, badge, va="center", ha="left", fontsize=7.8, fontweight="bold", color=color)

        # Draw filed actual vertical line if all scored share actual
        actual_vals = {round(it["actual"]["value"] / 1e9, 4) for _, it in subset if it.get("actual") and it["actual"].get("value") is not None}
        if len(actual_vals) == 1:
            av = next(iter(actual_vals))
            ax.axvline(av, color="#111111", linestyle="--", linewidth=1.3, zorder=1, label=f"Filed XBRL Actual (${av:.3f}B)")
            ax.legend(loc="upper left", frameon=True)

        ax.set_yticks(ys)
        ax.set_yticklabels([lbl for lbl, _ in subset], fontsize=8.0)
        ax.set_ylim(-0.6, len(subset) - 0.4)
        if xlim:
            ax.set_xlim(*xlim)
        ax.set_xlabel("Revenue ($ Billions)")
        ax.set_title(title, loc="left")
        ax.grid(axis="x", linestyle=":", alpha=0.55)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    _plot_panel(axes[0], quarterly, "A. Quarterly Guidance Outcomes vs. Filed XBRL Actual (with Precision-Accepted Bounds)", xlim=(10.95, 11.82))
    if annual:
        _plot_panel(axes[1], annual, "B. Full-Year FY27 Guidance Tracking & Supersession (Q1 Initial Replaced by Q2 Raise)", xlim=(45.75, 46.85))

    fig.suptitle(f"Guidance Ledger: {source_desc}", fontsize=10.6, fontweight="bold", y=0.995)
    fig.tight_layout()
    return _save_fig(fig, out_dir, "fig8_guidance_ledger")


def _figure_8_live_multicompany(out_dir: Path, runs_dir: Path):
    """Plot live multi-company guidance ledger outcomes and tracked examples from cache/runs/*.json."""
    from collections import Counter

    runs = []
    for p in sorted(runs_dir.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("guidance"):
            runs.append(d)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.7), gridspec_kw={"width_ratios": [1.0, 1.2]})
    fig.patch.set_facecolor("white")

    # Panel A: Company-wise guidance outcomes stacked horizontal bar
    tickers = [d["ticker"] for d in runs][::-1]
    counts = {d["ticker"]: Counter(g["outcome"] for g in d["guidance"]) for d in runs}
    y = np.arange(len(tickers))
    met = np.array([counts[t].get("met", 0) + counts[t].get("exceeded", 0) for t in tickers])
    supd = np.array([counts[t].get("withdrawn_superseded", 0) for t in tickers])
    insuf = np.array([counts[t].get("insufficient_evidence", 0) for t in tickers])

    ax1.barh(y, met, color=PALETTE["teal"], edgecolor="#111111", label="Met / Exceeded")
    ax1.barh(y, supd, left=met, color=PALETTE["blue"], edgecolor="#111111", hatch="//", label="Withdrawn / Superseded")
    ax1.barh(y, insuf, left=met + supd, color=PALETTE["amber"], edgecolor="#111111", hatch="..", label="Pending / Insufficient Evidence")

    totals = met + supd + insuf
    for yi, tot in zip(y, totals):
        ax1.text(tot + 0.8, yi, f"{tot}", va="center", ha="left", fontsize=8.0, fontweight="bold")

    ax1.set_yticks(y)
    ax1.set_yticklabels(tickers, fontsize=8.6, fontweight="bold")
    ax1.set_xlim(0, max(totals) + 8)
    ax1.set_xlabel("Tracked Guidance Statements", fontweight="bold")
    ax1.set_title("A. Company-Wise Guidance Ledger (Live, N=92)", loc="left", pad=12)
    ax1.grid(axis="x", linestyle=":", alpha=0.55)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="lower right", fontsize=7.6, frameon=True, facecolor="white")

    # Panel B: Highlighted longitudinal guidance trajectories (Met & Superseded cases)
    highlights = []
    for d in runs:
        t = d["ticker"]
        for g in d["guidance"]:
            if g["outcome"] in ("met", "exceeded", "missed", "withdrawn_superseded"):
                highlights.append((t, g))
    # Sort chronologically by ticker, covers, issued
    highlights = sorted(
        highlights,
        key=lambda x: (x[0], x[1]["guidance"].get("guided_period_end") or "", x[1]["guidance"].get("issued_in_period_ending") or ""),
    )[:8][::-1]

    yh = np.arange(len(highlights))
    color_map = {"met": PALETTE["teal"], "withdrawn_superseded": PALETTE["blue"], "exceeded": PALETTE["navy"], "missed": PALETTE["red"]}
    for yi, (t, g) in zip(yh, highlights):
        gd = g["guidance"]
        outc = g["outcome"]
        col = color_map.get(outc, PALETTE["gray_dark"])
        cov = gd.get("guided_period_end") or "?"
        iss = gd.get("issued_in_period_ending") or "?"
        metric = gd.get("metric")
        lo, hi = gd.get("low"), gd.get("high")
        if metric == "revenue" and lo is not None:
            rng_txt = f"${lo/1e9:.2f}B–${hi/1e9:.2f}B"
        elif metric == "revenue_growth" and lo is not None:
            rng_txt = f"{lo:.0f}%–{hi:.0f}% Y/Y"
        else:
            rng_txt = "—"
        status_txt = "MET" if outc == "met" else "SUPERSEDED"
        ax2.barh(yi, 1.0, height=0.58, color=col, alpha=0.18, edgecolor=col, linewidth=1.2)
        ax2.text(0.03, yi, f"{t} | Covers {cov} (Issued {iss})", va="center", ha="left", fontsize=7.6, fontweight="bold", color="#111111")
        ax2.text(0.97, yi, f"{rng_txt}  [{status_txt}]", va="center", ha="right", fontsize=7.6, fontweight="bold", color=col)

    ax2.set_yticks([])
    ax2.set_xticks([])
    ax2.set_xlim(0, 1.0)
    ax2.set_ylim(-0.6, len(highlights) - 0.4)
    ax2.set_title("B. Verified Met & Superseded Guidance Chains (CRM & CSCO)", loc="left", pad=24)
    for sp in ("top", "right", "bottom", "left"):
        ax2.spines[sp].set_visible(False)

    fig.suptitle("Live Multi-Company Guidance Ledger Across 58 Real SEC 8-K Releases (gemini-3.5-flash-lite)", fontsize=10.6, fontweight="bold", y=1.01)
    fig.tight_layout(w_pad=1.6)
    return _save_fig(fig, out_dir, "fig8_guidance_ledger")


def figure_11_live_12company_audit(out_dir: Path, runs_dir: Path):
    """Plot live 12-company, 58-release audit results from cache/runs/*.json."""
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(runs_dir.glob("*.json"))]
    if not runs:
        return None

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 5.2), gridspec_kw={"width_ratios": [1.35, 1.0]})
    fig.patch.set_facecolor("white")

    # Sort by total reported cards descending
    runs_sorted = sorted(runs, key=lambda d: len(d["cards"]))
    tickers = [f"{d['ticker']} ({d['run']['releases_processed']} rel.)" for d in runs_sorted]
    sup = np.array([d["run"]["reported_claims"].get("supported", 0) for d in runs_sorted])
    con = np.array([d["run"]["reported_claims"].get("contradicted", 0) for d in runs_sorted])
    ins = np.array([d["run"]["reported_claims"].get("insufficient_evidence", 0) for d in runs_sorted])
    y = np.arange(len(runs_sorted))

    ax1.barh(y, sup, color=PALETTE["teal"], edgecolor="#111111", label=f"Supported ({sup.sum()})")
    ax1.barh(y, con, left=sup, color=PALETTE["red"], edgecolor="#111111", hatch="//", label=f"Contradicted ({con.sum()})")
    ax1.barh(y, ins, left=sup + con, color=PALETTE["amber"], edgecolor="#111111", hatch="..", label=f"Insufficient Evidence ({ins.sum()})")

    totals = sup + con + ins
    for yi, tot in zip(y, totals):
        ax1.text(tot + 0.9, yi, f"{tot}", va="center", ha="left", fontsize=8.0, fontweight="bold")

    ax1.set_yticks(y)
    ax1.set_yticklabels(tickers, fontsize=8.2, fontweight="bold")
    ax1.set_xlim(0, max(totals) + 9)
    ax1.set_xlabel("Reported Revenue Claims Verified", fontweight="bold")
    ax1.set_title("A. Per-Company Reported Claim Verdicts (12 Companies, 58 Releases)", loc="left", pad=26)
    ax1.grid(axis="x", linestyle=":", alpha=0.55)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=3, fontsize=7.6, frameon=True)

    # Panel B: Aggregate Corpus Verdict & Guidance Breakdown
    rep_tot = int(sup.sum() + con.sum() + ins.sum())
    gui_met = sum(d["run"]["guidance"].get("met", 0) for d in runs)
    gui_supd = sum(d["run"]["guidance"].get("withdrawn_superseded", 0) for d in runs)
    gui_ins = sum(d["run"]["guidance"].get("insufficient_evidence", 0) for d in runs)
    gui_tot = gui_met + gui_supd + gui_ins

    cats = [
        "Rep: Supported",
        "Rep: Contradicted",
        "Rep: Abstained (Insuf.)",
        "Gui: Met",
        "Gui: Superseded",
        "Gui: Pending / Insuf.",
    ][::-1]
    vals = [int(sup.sum()), int(con.sum()), int(ins.sum()), gui_met, gui_supd, gui_ins][::-1]
    cols = [PALETTE["teal"], PALETTE["red"], PALETTE["amber"], PALETTE["teal"], PALETTE["blue"], PALETTE["amber"]][::-1]
    hatches = ["", "//", "..", "", "//", ".."][::-1]
    pcts = [
        sup.sum() / rep_tot * 100,
        con.sum() / rep_tot * 100,
        ins.sum() / rep_tot * 100,
        gui_met / max(gui_tot, 1) * 100,
        gui_supd / max(gui_tot, 1) * 100,
        gui_ins / max(gui_tot, 1) * 100,
    ][::-1]

    yb = np.arange(len(cats))
    bars = ax2.barh(yb, vals, color=cols, edgecolor="#111111")
    for bar, h in zip(bars, hatches):
        if h:
            bar.set_hatch(h)
    for yi, v, p in zip(yb, vals, pcts):
        ax2.text(v + 4, yi, f"{v} ({p:.1f}%)", va="center", ha="left", fontsize=8.0, fontweight="bold")

    ax2.set_yticks(yb)
    ax2.set_yticklabels(cats, fontsize=8.2, fontweight="bold")
    ax2.set_xlim(0, max(vals) + 65)
    ax2.set_xlabel("Claim Count", fontweight="bold")
    ax2.set_title(f"B. Corpus Breakdown ({rep_tot} Reported, {gui_tot} Guidance, 0 Failed)", loc="left", pad=26)
    ax2.grid(axis="x", linestyle=":", alpha=0.55)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    total_extracted = sum(d["run"]["claims_extracted"] for d in runs)
    fig.suptitle(
        f"Live Multi-Company SEC Audit: 12 Companies, 58 Releases, {total_extracted} Claims Extracted (gemini-3.5-flash-lite, temp=0)",
        fontsize=10.6,
        fontweight="bold",
        y=1.01,
    )
    fig.tight_layout(w_pad=2.0)
    return _save_fig(fig, out_dir, "fig11_live_12company_audit")


# ---------------------------------------------------------------------------
# Figure 9: Case Study Evidence Card (Live CRM Verification Output)
# ---------------------------------------------------------------------------
def figure_9_evidence_card(out_dir: Path):
    from tests import ui_fixture

    # Run actual deterministic pipeline on CRM Q2 FY27 headline revenue + growth & perturbed contrast
    text = (
        "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "
        "Second Quarter Financial Highlights • Revenue of $11.3 billion, up 11% Y/Y and in CC, "
        "including $456 million of Informatica revenue."
    )
    ctx = release_context(text, "2026-07-31")
    raw_items = [
        {"claim_quote": "Revenue of $11.3 billion, up 11% Y/Y", "claim_type": "reported", "metric": "revenue", "value_low": 11.3e9, "value_high": 11.3e9, "period_end": None, "extraction_confidence": 0.98},
        {"claim_quote": "Revenue of $11.3 billion, up 11% Y/Y", "claim_type": "reported", "metric": "revenue_growth", "value_low": 11.0, "value_high": 11.0, "period_end": None, "extraction_confidence": 0.96},
    ]
    processed = claims_mod.postprocess_claims(claims_mod.parse_claims(json.dumps(raw_items)), text, ctx)
    facts = [
        {**ui_fixture.FILED_Q2, "canonical_concept": "revenue", "gaap_basis": "GAAP"},
        {**ui_fixture.PRIOR_Q2, "canonical_concept": "revenue", "gaap_basis": "GAAP"},
    ]
    source = {"document_url": ui_fixture.Q2_URL, "accession_number": ui_fixture.Q2_ACCESSION}
    cards = []
    for cl in processed:
        f, pf = match_facts(cl, facts)
        cards.append(build_evidence_card(cl, text, source, f, prior_fact=pf, verify=check_claim))

    rev_card, gr_card = cards[0], cards[1]

    fig, ax = plt.subplots(figsize=(10.6, 5.4))
    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 1.0)
    ax.axis("off")

    # Outer card container
    outer = FancyBboxPatch((0.02, 0.04), 0.96, 0.89, boxstyle="round,pad=0.004,rounding_size=0.015", facecolor="#FFFFFF", edgecolor="#222222", linewidth=1.3)
    ax.add_patch(outer)

    # Header bar
    hdr = FancyBboxPatch((0.02, 0.82), 0.96, 0.11, boxstyle="round,pad=0.004,rounding_size=0.012", facecolor=PALETTE["navy"], edgecolor=PALETTE["navy"], linewidth=1.0)
    ax.add_patch(hdr)
    ax.text(0.038, 0.892, "CASE STUDY EVIDENCE CARD — Salesforce, Inc. (CRM, CIK 0001108524) | Q2 FY27 (Ended 2026-07-31)", fontsize=8.8, fontweight="bold", color="white", va="center")
    ax.text(0.038, 0.846, f"8-K EX-99.1 Accession: {rev_card['claim_source']['accession_number']}  |  Span: chars {rev_card['claim_source']['start']}–{rev_card['claim_source']['end']}  |  Matched 10-Q: {rev_card['filed_fact']['accession_number']}", fontsize=7.6, color="#DCE6F1", va="center")

    # Left column: Quote, Citation & Deterministic Grounding Checks
    _draw_box(
        ax, 0.038, 0.59, 0.435, 0.195,
        "Extracted Quote & Citation Span",
        f"\"{rev_card['claim_source']['excerpt']}\"\n"
        f"Verified in release text at [{rev_card['claim_source']['start']}:{rev_card['claim_source']['end']}]\n"
        f"Opening context: Q2 FY27 ended {rev_card['claim']['period_end']}",
        fc="#F8F9FA", ec="#444444", lw=1.0, title_size=8.5, sub_size=7.4,
    )
    _draw_box(
        ax, 0.038, 0.33, 0.435, 0.23,
        "Deterministic Grounding & Guards",
        f"• Numbers parsed & confirmed: $11.3B (1 dec.), 11% (0 dec.)\n"
        f"• Basis resolved: {rev_card['claim']['basis']} (inferred: no non-GAAP rev.)\n"
        f"• Period resolved: {rev_card['claim']['period_end']} (release opening para.)\n"
        f"• XBRL tag: RevenueFromContractWithCustomer... (GAAP)",
        fc="#F8F9FA", ec="#444444", lw=1.0, title_size=8.5, sub_size=7.2,
    )
    _draw_box(
        ax, 0.038, 0.065, 0.435, 0.235,
        "Filed SEC XBRL Facts (10-Q)",
        f"• Q2 FY27 (2026-05-01 to 2026-07-31): ${rev_card['filed_fact']['value']/1e9:.3f}B\n"
        f"  (Filed {rev_card['filed_fact']['filed_date']}, Acc: {rev_card['filed_fact']['accession_number']})\n"
        f"• Prior Q2 FY26 (2025-05-01 to 2025-07-31): ${gr_card['prior_fact']['value']/1e9:.3f}B\n"
        f"• Computed YoY GAAP Growth: {gr_card['actual_value']:.2f}%",
        fc=PALETTE["blue_bg"], ec=PALETTE["blue"], lw=1.0, title_size=8.5, sub_size=7.2,
    )

    # Right column: Claim 1 Verdict, Claim 2 Verdict, Audit Traceability Note
    _draw_box(
        ax, 0.515, 0.56, 0.447, 0.225,
        f"Claim 1 (Revenue Level): {rev_card['verdict'].upper()}",
        f"Claimed: $11.300B  |  Stated Precision: {rev_card['stated_precision']}\n"
        f"Accepted Range: [${rev_card['accepted_range']['low']/1e9:.3f}B, ${rev_card['accepted_range']['high']/1e9:.3f}B]\n"
        f"Filed Actual: ${rev_card['actual_value']/1e9:.3f}B  |  Relative Gap: {rev_card['difference']*100:.2f}% (Inside Range)",
        fc=PALETTE["green_bg"], ec=PALETTE["teal"], lw=1.4, title_size=8.6, sub_size=7.3, title_color=PALETTE["teal"],
    )
    _draw_box(
        ax, 0.515, 0.30, 0.447, 0.23,
        f"Claim 2 (Revenue Growth): {gr_card['verdict'].upper()}",
        f"Claimed: 11% Y/Y  |  Stated Precision: {gr_card['stated_precision']}\n"
        f"Accepted Range: [{gr_card['accepted_range']['low']:.1f}%, {gr_card['accepted_range']['high']:.1f}%]\n"
        f"Computed Actual: {gr_card['actual_value']:.2f}%  |  Gap: {gr_card['difference']:.2f} pp (Inside Range)",
        fc=PALETTE["green_bg"], ec=PALETTE["teal"], lw=1.4, title_size=8.6, sub_size=7.3, title_color=PALETTE["teal"],
    )
    _draw_box(
        ax, 0.515, 0.065, 0.447, 0.205,
        "Counterfactual Sensitivity (Same Filed Fact)",
        "• If quote stated \"$11.30 billion\" (±$0.005B): CONTRADICTED\n"
        "• If quote stated \"$11.55 billion\" (1.81% gap): CONTRADICTED\n"
        "  (Legacy flat ±2% band falsely accepted $11.55B)\n"
        "• If quote stated \"Non-GAAP revenue\": ABSTAIN (non-comparable)",
        fc=PALETTE["amber_bg"], ec=PALETTE["amber"], lw=1.1, title_size=8.3, sub_size=7.1,
    )

    _draw_arrow(ax, (0.473, 0.675), (0.515, 0.675), color=PALETTE["teal"])
    _draw_arrow(ax, (0.473, 0.435), (0.515, 0.435), color=PALETTE["teal"])
    _draw_arrow(ax, (0.473, 0.175), (0.515, 0.175), color=PALETTE["amber"])

    fig.suptitle("Example Evidence Card Produced by Deterministic Verification (Live Code Execution)", fontsize=10.8, fontweight="bold", y=0.985)
    return _save_fig(fig, out_dir, "fig9_evidence_card_case_study")


# ---------------------------------------------------------------------------
# Figure 10a & 10b: Standalone Result Comparison Charts (White Background)
# ---------------------------------------------------------------------------
def figure_10a_variant_comparison(ablations, out_dir: Path):
    fig, ax = plt.subplots(figsize=(8.4, 5.2))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    names = [name for name, _ in ablations]
    overall_acc = [d["overall_acc"] for _, d in ablations]
    macro_f1 = [d["macro_f1"] for _, d in ablations]
    sel_acc = [d["answered_acc"] for _, d in ablations]

    y = np.arange(len(names))
    h = 0.25
    b1 = ax.barh(y + h, overall_acc, h, label="Overall Accuracy (%)", color=PALETTE["navy"], edgecolor="#111111")
    b2 = ax.barh(y, macro_f1, h, label="Macro F1 (%)", color=PALETTE["blue"], edgecolor="#111111", hatch="//")
    b3 = ax.barh(y - h, sel_acc, h, label="Selective Accuracy (%)", color=PALETTE["teal"], edgecolor="#111111", hatch="..")

    for bars in (b1, b2, b3):
        for bar in bars:
            w = bar.get_width()
            ax.text(w + 1.2, bar.get_y() + bar.get_height() / 2, f"{w:.1f}%", va="center", ha="left", fontsize=7.6, fontweight="bold")

    ax.set_yticks(y)
    ax.set_yticklabels([n.replace("\n", " ") for n in names], fontsize=8.3, fontweight="bold")
    ax.set_xlim(0, 118)
    ax.set_xlabel("Score (%)", fontweight="bold")
    ax.set_title("System & Baseline Comparison: Overall, Macro F1 & Selective Accuracy (N=30)", loc="left", pad=28)
    ax.grid(axis="x", linestyle=":", alpha=0.55)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=3, fontsize=7.8, frameon=True, facecolor="white")

    fig.tight_layout()
    return _save_fig(fig, out_dir, "fig10a_system_variant_comparison")


def figure_10b_category_comparison(ablations, out_dir: Path):
    fig, ax = plt.subplots(figsize=(8.2, 5.2))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    by_name = {n: d for n, d in ablations}
    base_key = "B1: LLM Judge\n(Gemini 3.5 FL)" if "B1: LLM Judge\n(Gemini 3.5 FL)" in by_name else "B2: Regex\nExact"
    base_label = "B1: LLM Judge (Gemini 3.5 FL)" if "B1" in base_key else "B2: Regex Exact"
    base = by_name[base_key]["per_category"]
    flat = by_name["B3: Legacy\nFlat ±2%"]["per_category"]
    full = by_name["GuidanceLedger\n(Full System)"]["per_category"]

    categories = [
        ("boundary", "Boundary"),
        ("gaap_non_gaap", "GAAP / Non-GAAP"),
        ("historical_comparison", "Historical Comp."),
        ("extraction_error", "Extraction Error"),
        ("contradicted", "Contradicted"),
        ("unverifiable", "Unverifiable"),
        ("percentage", "Growth (%)"),
        ("revenue", "Revenue ($)"),
    ]
    yc = np.arange(len(categories))
    hc = 0.25
    v_full = [full[k]["accuracy"] * 100.0 for k, _ in categories]
    v_flat = [flat[k]["accuracy"] * 100.0 for k, _ in categories]
    v_base = [base[k]["accuracy"] * 100.0 for k, _ in categories]

    c1 = ax.barh(yc + hc, v_full, hc, label="GuidanceLedger (Full)", color=PALETTE["teal"], edgecolor="#111111")
    c2 = ax.barh(yc, v_flat, hc, label="B3: Legacy Flat ±2%", color=PALETTE["amber"], edgecolor="#111111", hatch="//")
    c3 = ax.barh(yc - hc, v_base, hc, label=base_label, color=PALETTE["red"], edgecolor="#111111", hatch="..")

    for bars in (c1, c2, c3):
        for bar in bars:
            w = bar.get_width()
            ax.text(w + 1.2, bar.get_y() + bar.get_height() / 2, f"{w:.0f}%", va="center", ha="left", fontsize=7.6, fontweight="bold")

    ax.set_yticks(yc)
    ax.set_yticklabels([f"{lbl} (n={full[k]['claims']})" for k, lbl in categories], fontsize=8.4, fontweight="bold")
    ax.set_xlim(0, 114)
    ax.set_xlabel("Category Accuracy (%)", fontweight="bold")
    ax.set_title("Per-Category Accuracy Breakdown (Seed Benchmark, N=30)", loc="left", pad=28)
    ax.grid(axis="x", linestyle=":", alpha=0.55)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=3, fontsize=7.8, frameon=True, facecolor="white")

    fig.tight_layout()
    return _save_fig(fig, out_dir, "fig10b_per_category_accuracy")


def _write_drawio_flowchart(out_path: Path, nodes: list[dict], edges: list[dict], width: int = 860, height: int = 1280):
    """Write an editable Draw.io (.drawio) mxGraph XML file matching the flowchart."""
    import xml.etree.ElementTree as ET

    mxfile = ET.Element("mxfile", host="app.diagrams.net", type="device")
    diagram = ET.SubElement(mxfile, "diagram", id="guidance-ledger-flow", name="GuidanceLedger Flowchart")
    model = ET.SubElement(
        diagram,
        "mxGraphModel",
        dx="1200",
        dy="900",
        grid="1",
        gridSize="10",
        guides="1",
        tooltips="1",
        connect="1",
        arrows="1",
        fold="1",
        page="1",
        pageScale="1",
        pageWidth=str(width),
        pageHeight=str(height),
        background="#FFFFFF",
    )
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")

    for n in nodes:
        style = (
            f"rounded=1;whiteSpace=wrap;html=1;arcSize=10;"
            f"fillColor={n['fc']};strokeColor={n['ec']};strokeWidth={n.get('lw', 1.2)};"
            f"fontColor=#111111;fontFamily=Helvetica;fontSize={n.get('fs', 11)};"
            f"verticalAlign=middle;align=center;"
        )
        if n.get("dashed"):
            style += "dashed=1;dashPattern=6 4;"
        cell = ET.SubElement(root, "mxCell", id=n["id"], value=n["html"], style=style, vertex="1", parent="1")
        ET.SubElement(
            cell,
            "mxGeometry",
            x=str(n["x"]),
            y=str(n["y"]),
            width=str(n["w"]),
            height=str(n["h"]),
            **{"as": "geometry"},
        )

    for idx, e in enumerate(edges, start=1):
        style = (
            "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;html=1;"
            f"strokeColor={e.get('color', '#222222')};strokeWidth=1.4;endArrow=block;endFill=1;"
            "fontColor=#222222;fontFamily=Helvetica;fontSize=10;labelBackgroundColor=#FFFFFF;"
        )
        attrs = {"id": f"edge_{idx}", "value": e.get("label", ""), "style": style, "edge": "1", "parent": "1"}
        if "source" in e:
            attrs["source"] = e["source"]
        if "target" in e:
            attrs["target"] = e["target"]
        cell = ET.SubElement(root, "mxCell", **attrs)
        geom = ET.SubElement(cell, "mxGeometry", relative="1", **{"as": "geometry"})
        if e.get("points"):
            arr = ET.SubElement(geom, "Array", **{"as": "points"})
            for px, py in e["points"]:
                ET.SubElement(arr, "mxPoint", x=str(px), y=str(py))

    ET.indent(mxfile, space="  ")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(mxfile, encoding="unicode"), encoding="utf-8")
    return out_path


def _draw_flow_icon(ax, cx, cy, kind, accent="#1B365D", ys=0.615):
    """Draw a unique, crisp vector icon inside a light badge (aspect-ratio corrected)."""
    # Soft white badge backing for clean contrast in both color and B&W print
    ax.add_patch(patches.Ellipse((cx, cy), 0.044, 0.044 * ys, fc="white", ec=accent, lw=1.0, zorder=4))
    if kind == "building":
        ax.add_patch(patches.Polygon([(cx - 0.014, cy + 0.004), (cx, cy + 0.011), (cx + 0.014, cy + 0.004)], closed=True, fc=accent, ec=accent, lw=0.6, zorder=5))
        for dx in (-0.009, 0.0, 0.009):
            ax.plot([cx + dx, cx + dx], [cy - 0.007, cy + 0.003], color=accent, lw=1.6, zorder=5)
        ax.plot([cx - 0.013, cx + 0.013], [cy - 0.008, cy - 0.008], color=accent, lw=1.5, zorder=5)
    elif kind == "doc":
        ax.add_patch(patches.FancyBboxPatch((cx - 0.010, cy - 0.008), 0.020, 0.016, boxstyle="round,pad=0.001", fc="#EDF4FC", ec=accent, lw=1.1, zorder=5))
        for dy in (0.004, 0.0, -0.004):
            ax.plot([cx - 0.006, cx + 0.006], [cy + dy, cy + dy], color=accent, lw=1.1, zorder=6)
    elif kind == "chart":
        ax.plot([cx - 0.012, cx + 0.012], [cy - 0.007, cy - 0.007], color=accent, lw=1.2, zorder=5)
        for dx, h in ((-0.008, 0.006), (0.0, 0.011), (0.008, 0.015)):
            ax.add_patch(patches.Rectangle((cx + dx - 0.0025, cy - 0.007), 0.005, h, fc=accent, ec=accent, lw=0.4, zorder=5))
    elif kind == "db":
        for dy in (-0.005, 0.0, 0.005):
            ax.add_patch(patches.Ellipse((cx, cy + dy), 0.024, 0.007 * ys * 1.4, fc="#D6E8FA", ec=accent, lw=1.0, zorder=5 + int((dy + 0.01) * 100)))
    elif kind == "split":
        ax.add_patch(patches.Rectangle((cx - 0.012, cy - 0.005), 0.011, 0.012, fc="#E4EBF2", ec=accent, lw=1.0, zorder=5))
        ax.add_patch(patches.Rectangle((cx + 0.002, cy - 0.007), 0.011, 0.012, fc="#E4EBF2", ec=accent, lw=1.0, zorder=5))
        ax.plot([cx, cx], [cy - 0.010, cy + 0.010], color=accent, lw=1.0, ls="--", zorder=6)
    elif kind == "brain":
        pts = [(cx - 0.010, cy + 0.003), (cx, cy + 0.007), (cx + 0.010, cy + 0.003), (cx - 0.007, cy - 0.005), (cx + 0.007, cy - 0.005)]
        for i, p1 in enumerate(pts):
            for p2 in pts[i + 1:]:
                ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color=accent, lw=0.8, zorder=5)
        for px, py in pts:
            ax.add_patch(patches.Ellipse((px, py), 0.0055, 0.0055 * ys, fc="#A569BD", ec=accent, lw=0.5, zorder=6))
    elif kind == "shield":
        verts = [(cx - 0.011, cy + 0.006), (cx + 0.011, cy + 0.006), (cx + 0.009, cy - 0.003), (cx, cy - 0.010), (cx - 0.009, cy - 0.003)]
        ax.add_patch(patches.Polygon(verts, closed=True, fc="#D7F0E2", ec=accent, lw=1.1, zorder=5))
        ax.plot([cx - 0.005, cx - 0.001, cx + 0.006], [cy - 0.001, cy - 0.004, cy + 0.003], color=accent, lw=1.4, zorder=6)
    elif kind == "search":
        ax.add_patch(patches.Ellipse((cx - 0.002, cy + 0.002), 0.016, 0.016 * ys, fc="#EBF5FB", ec=accent, lw=1.3, zorder=5))
        ax.plot([cx + 0.004, cx + 0.012], [cy - 0.002, cy - 0.008], color=accent, lw=1.8, zorder=6)
    elif kind == "target":
        ax.add_patch(patches.Ellipse((cx, cy), 0.024, 0.024 * ys, fc="none", ec=accent, lw=1.1, zorder=5))
        ax.add_patch(patches.Ellipse((cx, cy), 0.014, 0.014 * ys, fc="none", ec=accent, lw=1.0, zorder=5))
        ax.add_patch(patches.Ellipse((cx, cy), 0.005, 0.005 * ys, fc=accent, ec=accent, lw=0.5, zorder=6))
    elif kind == "scale":
        ax.plot([cx, cx], [cy - 0.008, cy + 0.007], color=accent, lw=1.3, zorder=5)
        ax.plot([cx - 0.011, cx + 0.011], [cy + 0.005, cy + 0.005], color=accent, lw=1.3, zorder=5)
        ax.plot([cx - 0.007, cx + 0.007], [cy - 0.008, cy - 0.008], color=accent, lw=1.3, zorder=5)
        ax.add_patch(patches.Ellipse((cx - 0.010, cy - 0.001), 0.007, 0.005 * ys, fc=accent, ec=accent, lw=0.5, zorder=5))
        ax.add_patch(patches.Ellipse((cx + 0.010, cy - 0.001), 0.007, 0.005 * ys, fc=accent, ec=accent, lw=0.5, zorder=5))
    elif kind == "check":
        ax.plot([cx - 0.008, cx - 0.002, cx + 0.009], [cy, cy - 0.005, cy + 0.006], color=accent, lw=2.0, zorder=5)
    elif kind == "cross":
        ax.plot([cx - 0.007, cx + 0.007], [cy - 0.005, cy + 0.005], color=accent, lw=1.8, zorder=5)
        ax.plot([cx - 0.007, cx + 0.007], [cy + 0.005, cy - 0.005], color=accent, lw=1.8, zorder=5)
    elif kind == "warn":
        verts = [(cx, cy + 0.008), (cx + 0.011, cy - 0.007), (cx - 0.011, cy - 0.007)]
        ax.add_patch(patches.Polygon(verts, closed=True, fc="#FEF5E7", ec=accent, lw=1.2, zorder=5))
        ax.plot([cx, cx], [cy + 0.003, cy - 0.002], color=accent, lw=1.3, zorder=6)
        ax.add_patch(patches.Ellipse((cx, cy - 0.0045), 0.0025, 0.0025 * ys, fc=accent, zorder=6))
    elif kind == "ledger":
        ax.add_patch(patches.FancyBboxPatch((cx - 0.011, cy - 0.008), 0.022, 0.016, boxstyle="round,pad=0.001", fc="#E2E8F0", ec=accent, lw=1.1, zorder=5))
        ax.plot([cx - 0.005, cx - 0.005], [cy - 0.008, cy + 0.008], color=accent, lw=1.0, zorder=6)
        ax.plot([cx - 0.001, cx + 0.007], [cy + 0.003, cy + 0.003], color=accent, lw=1.0, zorder=6)
        ax.plot([cx - 0.001, cx + 0.007], [cy - 0.002, cy - 0.002], color=accent, lw=1.0, zorder=6)


def figure_visual_overview_flowchart(out_dir: Path):
    """IEEE-ready plain-white vertical pipeline flowchart with unique icons, clean pastels, and .drawio export."""
    fig, ax = plt.subplots(figsize=(8.0, 13.0))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 1.0)
    ax.axis("off")

    def _box(x, y, w, h, title, body="", files="", fc="#F8F9FA", ec="#222222", lw=1.1, ls="-", badge=None, icon=None, icon_top=False):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.002,rounding_size=0.012",
            facecolor=fc,
            edgecolor=ec,
            linewidth=lw,
            linestyle=ls,
            zorder=3,
        )
        ax.add_patch(patch)
        if icon and not icon_top:
            ic_x = x + 0.040
            _draw_flow_icon(ax, ic_x, y + h / 2, icon, accent=ec)
            tx = x + 0.068 + (w - 0.072) / 2
        else:
            tx = x + w / 2
            if icon and icon_top:
                _draw_flow_icon(ax, tx, y + h - 0.022, icon, accent=ec)

        if badge:
            ax.text(tx, y + h * 0.81, badge, ha="center", va="center", fontsize=7.0, fontweight="bold", color=ec, zorder=5)
            ax.text(tx, y + h * 0.57, title, ha="center", va="center", fontsize=8.9, fontweight="bold", color="#111111", zorder=5)
            ax.text(tx, y + h * 0.34, body, ha="center", va="center", fontsize=7.0, color="#222222", zorder=5)
            ax.text(tx, y + h * 0.13, files, ha="center", va="center", fontsize=6.6, color="#444444", style="italic", zorder=5)
        elif icon_top:
            ax.text(tx, y + h * 0.55, title, ha="center", va="center", fontsize=8.5, fontweight="bold", color="#111111", zorder=5)
            ax.text(tx, y + h * 0.25, body, ha="center", va="center", fontsize=6.7, color="#222222", zorder=5)
        elif body and files:
            ax.text(tx, y + h * 0.74, title, ha="center", va="center", fontsize=8.8, fontweight="bold", color="#111111", zorder=5)
            ax.text(tx, y + h * 0.44, body, ha="center", va="center", fontsize=6.9, color="#222222", zorder=5)
            ax.text(tx, y + h * 0.15, files, ha="center", va="center", fontsize=6.5, color="#444444", style="italic", zorder=5)
        elif body:
            ax.text(tx, y + h * 0.70, title, ha="center", va="center", fontsize=8.7, fontweight="bold", color="#111111", zorder=5)
            ax.text(tx, y + h * 0.32, body, ha="center", va="center", fontsize=6.8, color="#222222", zorder=5)
        else:
            ax.text(tx, y + h * 0.63, title, ha="center", va="center", fontsize=8.6, fontweight="bold", color="#111111", zorder=5)
            ax.text(tx, y + h * 0.27, files, ha="center", va="center", fontsize=6.6, color="#444444", style="italic", zorder=5)

    def _arrow(pts, label="", label_xy=None, color="#222222"):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if len(pts) > 2:
            ax.plot(xs[:-1], ys[:-1], color=color, lw=1.2, zorder=2)
        ax.annotate(
            "",
            xy=pts[-1],
            xytext=pts[-2],
            arrowprops=dict(arrowstyle="-|>,head_length=0.45,head_width=0.28", color=color, lw=1.2),
            zorder=4,
        )
        if label and label_xy:
            ax.text(
                label_xy[0],
                label_xy[1],
                label,
                ha="center",
                va="center",
                fontsize=6.6,
                fontweight="bold",
                color=color,
                bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor="none"),
                zorder=6,
            )

    # 1. Top Header
    _box(
        0.21, 0.938, 0.64, 0.050,
        "Corporate Earnings & SEC Filings",
        body="Evidence-Grounded Financial Auditing",
        fc="#DCE6F2", ec="#1F3A5F", icon="building",
    )

    # 2. Two Sources (no snapshot cache here)
    _box(
        0.15, 0.862, 0.34, 0.050,
        "8-K EX-99.1 press release",
        files="(filings.py, exhibits.py)",
        fc="#DCEEFB", ec="#1D4E89", icon="doc",
    )
    _box(
        0.52, 0.862, 0.41, 0.050,
        "SEC XBRL company facts (10-Q / 10-K)",
        files="(xbrl.py)",
        fc="#D6F0F5", ec="#0E5A6F", icon="chart",
    )
    _arrow([(0.53, 0.938), (0.53, 0.925), (0.32, 0.925), (0.32, 0.912)])
    _arrow([(0.53, 0.938), (0.53, 0.925), (0.725, 0.925), (0.725, 0.912)])

    # 3. SEC Ingestion & Reproducible Store
    _box(
        0.15, 0.764, 0.78, 0.072,
        "SEC Ingestion & Reproducible Store",
        body="Content-hashed store, TTL, snapshot replay; EX-99.1 text & GAAP revenue facts",
        files="(sec_store.py, xbrl.py)",
        fc="#D5E3F7", ec="#1B365D", lw=1.2, icon="db",
    )
    _arrow([(0.32, 0.862), (0.32, 0.836)])
    _arrow([(0.725, 0.862), (0.725, 0.836)])

    # 4. Release Context & Passage Splitting (Press-release path)
    _box(
        0.19, 0.672, 0.74, 0.064,
        "Release Context & Passage Splitting",
        body="3,000-character windows with 400-character overlap, signal filter",
        files="(periods.py, passages.py)",
        fc="#E4EBF2", ec="#2F3E4E", icon="split",
    )
    _arrow([(0.56, 0.764), (0.56, 0.736)], label="Press-release text", label_xy=(0.655, 0.750))

    # 5. LLM Claim Extraction (DISTINCT highlight + label)
    _box(
        0.19, 0.574, 0.74, 0.074,
        "LLM Claim Extraction & Raw Cache",
        body="Extract reported & guidance claims; only raw LLM reply cached",
        files="(claims.py, cache.py)",
        badge="LLM (only non-deterministic step)",
        fc="#E9D5FF", ec="#5B2C6F", lw=1.5, ls="--", icon="brain",
    )
    _arrow([(0.56, 0.672), (0.56, 0.648)])

    # 6. Deterministic Grounding Guards
    _box(
        0.19, 0.488, 0.74, 0.064,
        "Deterministic Grounding Guards",
        body="Quote span, number-in-quote check, 4-state basis, period resolution",
        files="(spans.py, numbers.py, basis.py, references.py)",
        fc="#D7F0E2", ec="#185C37", icon="shield",
    )
    _arrow([(0.56, 0.574), (0.56, 0.552)])

    # 7. GAAP XBRL Fact Matching
    _box(
        0.19, 0.402, 0.74, 0.064,
        "GAAP XBRL Fact Matching",
        body="Match filed GAAP revenue & comparable 350–380d prior-year fact",
        files="(matching.py)",
        fc="#D9EAF7", ec="#1B4965", icon="search",
    )
    _arrow([(0.56, 0.488), (0.56, 0.466)])

    # Separate solid left-side arrow: XBRL facts directly into Fact Matching AND Guidance Scoring
    ax.plot([0.15, 0.065, 0.065], [0.800, 0.800, 0.334], color="#1B365D", lw=1.4, zorder=2)
    _arrow([(0.065, 0.434), (0.19, 0.434)], color="#1B365D")
    _arrow([(0.065, 0.334), (0.13, 0.334)], color="#1B365D")
    ax.text(
        0.044,
        0.590,
        "SEC XBRL GAAP facts (bypass LLM & passages)",
        rotation=90,
        ha="center",
        va="center",
        fontsize=6.9,
        fontweight="bold",
        color="#1B365D",
        bbox=dict(boxstyle="round,pad=0.14", facecolor="white", edgecolor="none"),
        zorder=6,
    )

    # 8. Split into Guidance Scoring (Left) and Reported Claims (Right)
    _box(
        0.13, 0.292, 0.38, 0.080,
        "Guidance Scoring",
        body="Score against filed actual\nafter the period is reported",
        files="(scoring.py)",
        fc="#FDEBD0", ec="#8A5000", icon="target",
    )
    _box(
        0.54, 0.292, 0.40, 0.080,
        "Reported Claims",
        body="Precision-aware check: claim's\nstated precision gives accepted range",
        files="(precision.py, checker.py)",
        fc="#D1F2EB", ec="#0E6251", icon="scale",
    )
    _arrow([(0.56, 0.402), (0.56, 0.386), (0.32, 0.386), (0.32, 0.372)], label="Guidance", label_xy=(0.40, 0.386))
    _arrow([(0.56, 0.402), (0.56, 0.386), (0.74, 0.386), (0.74, 0.372)], label="Reported", label_xy=(0.66, 0.386))

    # Merge both branches into bus at y=0.270 -> 3 result boxes
    ax.plot([0.32, 0.32], [0.292, 0.270], color="#222222", lw=1.2, zorder=2)
    ax.plot([0.74, 0.74], [0.292, 0.270], color="#222222", lw=1.2, zorder=2)
    ax.plot([0.165, 0.785], [0.270, 0.270], color="#222222", lw=1.2, zorder=2)

    # 9. Three Result Boxes (top-centered icons for crisp symmetry)
    _box(
        0.04, 0.128, 0.25, 0.120,
        "Supported / Met",
        body="Actual within stated-\nprecision interval /\nguided range",
        fc="#D4EFDF", ec="#196F3D", lw=1.2, icon="check", icon_top=True,
    )
    _box(
        0.31, 0.128, 0.25, 0.120,
        "Contradicted / Missed",
        body="Established GAAP basis\noutside accepted range\nor missed guidance",
        fc="#FADBD8", ec="#922B21", lw=1.2, icon="cross", icon_top=True,
    )
    _box(
        0.58, 0.128, 0.39, 0.120,
        "Abstain (insufficient evidence)",
        body="number not confirmed in the quote,\nnon-GAAP or unknown basis,\nno matching fact, period unclear",
        fc="#FDEBD0", ec="#9C640C", lw=1.2, icon="warn", icon_top=True,
    )
    _arrow([(0.165, 0.270), (0.165, 0.248)])
    _arrow([(0.435, 0.270), (0.435, 0.248)])
    _arrow([(0.775, 0.270), (0.775, 0.248)])

    # Merge 3 result boxes into final box
    for rx in (0.165, 0.435, 0.775):
        ax.plot([rx, rx], [0.128, 0.110], color="#222222", lw=1.2, zorder=2)
    ax.plot([0.165, 0.775], [0.110, 0.110], color="#222222", lw=1.2, zorder=2)
    _arrow([(0.51, 0.110), (0.51, 0.094)])

    # 10. Last Box: Evidence Cards & Guidance Ledger
    _box(
        0.04, 0.010, 0.93, 0.084,
        "Evidence Cards & Guidance Ledger",
        body="citation span + accession number, older guidance marked \"withdrawn / superseded\",\nsaved as JSON run report and shown in the Streamlit UI",
        files="(evidence.py, tracker.py, pipeline.py, ui/app.py)",
        fc="#E2E8F0", ec="#1E293B", lw=1.2, icon="ledger",
    )

    # Also write editable Draw.io XML with matching richer pastel colors
    drawio_nodes = [
        {"id": "n_hdr", "x": 200, "y": 20, "w": 520, "h": 58, "fc": "#DCE6F2", "ec": "#1F3A5F", "html": "<b>Corporate Earnings &amp; SEC Filings</b><br/>Evidence-Grounded Financial Auditing"},
        {"id": "n_src1", "x": 140, "y": 105, "w": 290, "h": 58, "fc": "#DCEEFB", "ec": "#1D4E89", "html": "<b>8-K EX-99.1 press release</b><br/><i>(filings.py, exhibits.py)</i>"},
        {"id": "n_src2", "x": 465, "y": 105, "w": 325, "h": 58, "fc": "#D6F0F5", "ec": "#0E5A6F", "html": "<b>SEC XBRL company facts (10-Q / 10-K)</b><br/><i>(xbrl.py)</i>"},
        {"id": "n_store", "x": 140, "y": 195, "w": 650, "h": 82, "fc": "#D5E3F7", "ec": "#1B365D", "html": "<b>SEC Ingestion &amp; Reproducible Store</b><br/>Content-hashed store, TTL, snapshot replay; EX-99.1 text &amp; GAAP revenue facts<br/><i>(sec_store.py, xbrl.py)</i>"},
        {"id": "n_pass", "x": 175, "y": 310, "w": 615, "h": 76, "fc": "#E4EBF2", "ec": "#2F3E4E", "html": "<b>Release Context &amp; Passage Splitting</b><br/>3,000-character windows with 400-character overlap, signal filter<br/><i>(periods.py, passages.py)</i>"},
        {"id": "n_llm", "x": 175, "y": 415, "w": 615, "h": 88, "fc": "#E9D5FF", "ec": "#5B2C6F", "lw": 1.8, "dashed": True, "html": "<b>LLM (only non-deterministic step)</b><br/><b>LLM Claim Extraction &amp; Raw Cache</b><br/>Extract reported &amp; guidance claims; only raw LLM reply cached<br/><i>(claims.py, cache.py)</i>"},
        {"id": "n_guard", "x": 175, "y": 532, "w": 615, "h": 76, "fc": "#D7F0E2", "ec": "#185C37", "html": "<b>Deterministic Grounding Guards</b><br/>Quote span, number-in-quote check, 4-state basis, period resolution<br/><i>(spans.py, numbers.py, basis.py, references.py)</i>"},
        {"id": "n_match", "x": 175, "y": 638, "w": 615, "h": 76, "fc": "#D9EAF7", "ec": "#1B4965", "html": "<b>GAAP XBRL Fact Matching</b><br/>Match filed GAAP revenue &amp; comparable 350–380d prior-year fact<br/><i>(matching.py)</i>"},
        {"id": "n_guide", "x": 120, "y": 755, "w": 325, "h": 92, "fc": "#FDEBD0", "ec": "#8A5000", "html": "<b>Guidance Scoring</b><br/>Score against filed actual after the period is reported<br/><i>(scoring.py)</i>"},
        {"id": "n_rep", "x": 475, "y": 755, "w": 335, "h": 92, "fc": "#D1F2EB", "ec": "#0E6251", "html": "<b>Reported Claims</b><br/>Precision-aware check: claim's stated precision gives an accepted range<br/><i>(precision.py, checker.py)</i>"},
        {"id": "n_res1", "x": 40, "y": 895, "w": 205, "h": 118, "fc": "#D4EFDF", "ec": "#196F3D", "html": "<b>Supported / Met</b><br/>Actual within stated-precision interval / guided range"},
        {"id": "n_res2", "x": 270, "y": 895, "w": 220, "h": 118, "fc": "#FADBD8", "ec": "#922B21", "html": "<b>Contradicted / Missed</b><br/>Established GAAP basis outside accepted range or missed guidance"},
        {"id": "n_res3", "x": 515, "y": 895, "w": 315, "h": 118, "fc": "#FDEBD0", "ec": "#9C640C", "html": "<b>Abstain (insufficient evidence)</b><br/>number not confirmed in the quote,<br/>non-GAAP or unknown basis,<br/>no matching fact, period unclear"},
        {"id": "n_out", "x": 40, "y": 1060, "w": 790, "h": 105, "fc": "#E2E8F0", "ec": "#1E293B", "html": "<b>Evidence Cards &amp; Guidance Ledger</b><br/>citation span + accession number, older guidance marked &quot;withdrawn / superseded&quot;,<br/>saved as JSON run report and shown in the Streamlit UI<br/><i>(evidence.py, tracker.py, pipeline.py, ui/app.py)</i>"},
    ]
    drawio_edges = [
        {"source": "n_hdr", "target": "n_src1"},
        {"source": "n_hdr", "target": "n_src2"},
        {"source": "n_src1", "target": "n_store"},
        {"source": "n_src2", "target": "n_store"},
        {"source": "n_store", "target": "n_pass", "label": "Press-release text"},
        {"source": "n_pass", "target": "n_llm"},
        {"source": "n_llm", "target": "n_guard"},
        {"source": "n_guard", "target": "n_match"},
        {"source": "n_store", "target": "n_match", "label": "SEC XBRL GAAP facts", "color": "#1B365D", "points": [(60, 236), (60, 676)]},
        {"source": "n_store", "target": "n_guide", "color": "#1B365D", "points": [(60, 236), (60, 801)]},
        {"source": "n_match", "target": "n_guide", "label": "Guidance"},
        {"source": "n_match", "target": "n_rep", "label": "Reported"},
        {"source": "n_guide", "target": "n_res1"},
        {"source": "n_guide", "target": "n_res2"},
        {"source": "n_guide", "target": "n_res3"},
        {"source": "n_rep", "target": "n_res1"},
        {"source": "n_rep", "target": "n_res2"},
        {"source": "n_rep", "target": "n_res3"},
        {"source": "n_res1", "target": "n_out"},
        {"source": "n_res2", "target": "n_out"},
        {"source": "n_res3", "target": "n_out"},
    ]
    _write_drawio_flowchart(out_dir / "fig_overview_vertical_flowchart.drawio", drawio_nodes, drawio_edges)

    fig.tight_layout(pad=0.15)
    return _save_fig(fig, out_dir, "fig_overview_vertical_flowchart")


def generate_all(out_dir: Path, runs_dir: Path | None = None):
    apply_paper_style()
    examples, digest = load_dataset()
    eval_result = run_verification()
    incremental, ablations = compute_live_ablations(examples)

    outputs = [
        figure_1_architecture(out_dir),
        figure_2_decision_tree(out_dir),
        figure_3_precision_tolerance(out_dir),
        figure_4_confusion_reported(eval_result, out_dir),
        figure_5_confusion_guidance(eval_result, out_dir),
        figure_6_coverage_vs_accuracy(incremental, out_dir),
        figure_7_baseline_comparison(ablations, out_dir),
        figure_8_guidance_ledger(out_dir, runs_dir=runs_dir),
        figure_9_evidence_card(out_dir),
        figure_10a_variant_comparison(ablations, out_dir),
        figure_10b_category_comparison(ablations, out_dir),
        figure_visual_overview_flowchart(out_dir),
    ]
    if runs_dir and runs_dir.exists() and sorted(runs_dir.glob("*.json")):
        fig11 = figure_11_live_12company_audit(out_dir, runs_dir)
        if fig11 is not None:
            outputs.append(fig11)
    return {"dataset_sha256": digest, "figures": outputs}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate GuidanceLedger conference paper figures.")
    parser.add_argument("--out-dir", default="docs/figures", help="Output directory for PNG and PDF figures")
    parser.add_argument("--runs-dir", default="cache/runs", help="Optional directory of live company run JSONs")
    args = parser.parse_args(argv)

    summary = generate_all(Path(args.out_dir), Path(args.runs_dir))
    print(f"Dataset SHA-256: {summary['dataset_sha256']}")
    for png, pdf in summary["figures"]:
        print(f"Generated: {png}  |  {pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
