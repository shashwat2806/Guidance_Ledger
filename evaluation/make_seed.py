import json
from pathlib import Path

OUTPUT = Path(__file__).parent / "data" / "seed.jsonl"

OPEN_Q2 = "Salesforce today announced results for its second quarter fiscal 2027 ended July 31, 2026. "
OPEN_Q1 = "Salesforce today announced results for its first quarter fiscal 2027 ended April 30, 2026. "
OPEN_Q4 = "Salesforce today announced results for its fourth quarter and fiscal 2026 ended January 31, 2026. "

VERBATIM = "verbatim_quote_reconstructed_context"
PERTURBED = "synthetic_perturbation"
SYNTHETIC = "synthetic"


def fact(start, end, value, accession=None, form=None, filed=None):
    return {
        "canonical_concept": "revenue", "gaap_basis": "GAAP", "unit": "USD", "start_date": start, "end_date": end,
        "value": value, "accession_number": accession, "form": form, "filed_date": filed,
    }


CRM_FACTS = [
    fact("2026-05-01", "2026-07-31", 11345000000, "0001108524-26-000190", "10-Q"),
    fact("2025-05-01", "2025-07-31", 10236000000),
    fact("2026-02-01", "2026-04-30", 11133000000),
    fact("2025-02-01", "2025-04-30", 9829000000),
    fact("2025-02-01", "2026-01-31", 41525000000, "0001108524-26-000060", "10-K", "2026-03-02"),
    fact("2024-02-01", "2025-01-31", 37895000000, "0001108524-25-000006", "10-K", "2025-03-05"),
    fact("2023-02-01", "2024-01-31", 34857000000, "0001108524-24-000005", "10-K", "2024-03-06"),
]
EDGE_FACTS = [fact("2026-05-01", "2026-07-31", 10550000000), fact("2025-05-01", "2025-07-31", 10000000000)]
DECLINE_FACTS = [fact("2026-05-01", "2026-07-31", 9500000000), fact("2025-05-01", "2025-07-31", 10000000000)]


def claim(quote, metric, low, high, expected, categories, claim_type="reported", **extra):
    return {"quote": quote, "claim_type": claim_type, "metric": metric, "value_low": low, "value_high": high,
            "expected": expected, "categories": categories, **extra}


def example(identifier, provenance, text, facts, claims, release_period_end=None, note=""):
    record = {"id": identifier, "provenance": provenance, "release_text": text, "facts": facts, "claims": claims, "note": note}
    if release_period_end:
        record["release_period_end"] = release_period_end
    return record


def build():
    q2 = OPEN_Q2 + "Second Quarter Financial Highlights \u2022 "
    guide_q1 = OPEN_Q1 + "Guidance \u2022 "
    out = []

    headline = "Revenue of $11.3 billion, up 11% Y/Y"
    out.append(example(
        "crm-q2fy27-headline", VERBATIM,
        q2 + "Revenue of $11.3 billion, up 11% Y/Y and in CC, including $456 million", CRM_FACTS,
        [claim(headline, "revenue", 11.3e9, 11.3e9, "supported", ["revenue", "supported", "verbatim"]),
         claim(headline, "revenue_growth", 11.0, 11.0, "supported", ["percentage", "supported", "verbatim"])],
        note="the quote is verbatim from the Q2 FY27 release; the opening sentence is reconstructed",
    ))
    out.append(example(
        "crm-q1fy27-revenue", VERBATIM, OPEN_Q1 + "First Quarter Financial Highlights \u2022 First quarter revenue of $11.1 billion", CRM_FACTS,
        [claim("First quarter revenue of $11.1 billion", "revenue", 11.1e9, 11.1e9, "supported", ["revenue", "supported", "verbatim"])],
    ))
    fy26 = "FY26 revenue of $41.5 billion, up 10% Y/Y"
    out.append(example(
        "crm-fy26-annual", VERBATIM, OPEN_Q4 + "Highlights \u2022 " + fy26, CRM_FACTS,
        [claim(fy26, "revenue", 41.5e9, 41.5e9, "supported", ["revenue", "supported", "verbatim"]),
         claim(fy26, "revenue_growth", 10.0, 10.0, "supported", ["percentage", "supported", "verbatim"])],
    ))
    out.append(example(
        "crm-q4fy26-no-standalone-quarter", VERBATIM, OPEN_Q4 + "Highlights \u2022 Fourth quarter revenue of $11.2 billion", CRM_FACTS,
        [claim("Fourth quarter revenue of $11.2 billion", "revenue", 11.2e9, 11.2e9, "insufficient_evidence", ["revenue", "unverifiable", "verbatim"])],
        note="no standalone fourth-quarter figure is filed, so the correct answer is to abstain",
    ))

    for identifier, quote, metric, value, expected, tags in [
        ("high-revenue", "Revenue of $11.55 billion, up 11% Y/Y", "revenue", 11.55e9, "contradicted", ["revenue", "contradicted", "perturbed"]),
        ("high-revenue-flat-band-case", "Revenue of $11.5 billion, up 11% Y/Y", "revenue", 11.5e9, "contradicted", ["revenue", "contradicted", "perturbed"]),
        ("boundary-inside", "Revenue of $11.35 billion, up 11% Y/Y", "revenue", 11.35e9, "supported", ["revenue", "supported", "boundary"]),
        ("boundary-outside", "Revenue of $11.36 billion, up 11% Y/Y", "revenue", 11.36e9, "contradicted", ["revenue", "contradicted", "boundary"]),
        ("precision-demands-closer-match", "Revenue of $11.30 billion, up 11% Y/Y", "revenue", 11.3e9, "contradicted", ["revenue", "contradicted", "boundary"]),
        ("growth-too-high", "Revenue of $11.3 billion, up 12% Y/Y", "revenue_growth", 12.0, "contradicted", ["percentage", "contradicted", "perturbed"]),
        ("growth-too-low", "Revenue of $11.3 billion, up 10% Y/Y", "revenue_growth", 10.0, "contradicted", ["percentage", "contradicted", "perturbed"]),
    ]:
        quote_only = quote.split(", up")[0] if metric == "revenue" else quote
        out.append(example(f"synthetic-q2-{identifier}", PERTURBED, q2 + quote, CRM_FACTS,
                           [claim(quote_only if metric == "revenue" else quote, metric, value, value, expected, tags)]))

    out.append(example(
        "synthetic-growth-at-the-edge", SYNTHETIC, q2 + "Revenue of $10.55 billion, up 5% Y/Y, and also up 7% Y/Y", EDGE_FACTS,
        [claim("up 5% Y/Y", "revenue_growth", 5.0, 5.0, "supported", ["percentage", "supported", "boundary"]),
         claim("up 7% Y/Y", "revenue_growth", 7.0, 7.0, "contradicted", ["percentage", "contradicted", "boundary"])],
        note="the computed growth is exactly 5.5%, the upper edge of a whole-percent claim of 5%",
    ))

    both = "Revenue of $11.3 billion, compared to $10.2 billion last year"
    out.append(example(
        "synthetic-historical-supported", SYNTHETIC, q2 + both, CRM_FACTS,
        [claim("Revenue of $11.3 billion", "revenue", 11.3e9, 11.3e9, "supported", ["revenue", "supported", "historical_comparison"]),
         claim("compared to $10.2 billion last year", "revenue", 10.2e9, 10.2e9, "supported", ["revenue", "supported", "historical_comparison"])],
        note="the second claim is last year's figure and must be checked against the prior-year quarter",
    ))
    out.append(example(
        "synthetic-historical-wrong-figure", PERTURBED, q2 + "Revenue of $11.3 billion, compared to $9.0 billion last year", CRM_FACTS,
        [claim("compared to $9.0 billion last year", "revenue", 9.0e9, 9.0e9, "contradicted", ["revenue", "contradicted", "historical_comparison", "perturbed"])],
    ))
    out.append(example(
        "synthetic-historical-no-period", SYNTHETIC, q2 + "Revenue rose to $11.3 billion from $10.2 billion", CRM_FACTS,
        [claim("from $10.2 billion", "revenue", 10.2e9, 10.2e9, "insufficient_evidence", ["revenue", "unverifiable", "historical_comparison"])],
        note="the earlier figure is not tied to a period, so the correct answer is to abstain",
    ))
    out.append(example(
        "synthetic-fiscal-2025-in-fy26-release", SYNTHETIC, OPEN_Q4 + "Fiscal 2025 revenue of $37.9 billion", CRM_FACTS,
        [claim("Fiscal 2025 revenue of $37.9 billion", "revenue", 37.9e9, 37.9e9, "supported", ["revenue", "supported", "historical_comparison"])],
    ))

    for identifier, text, quote, value, expected, tags in [
        ("non-gaap", q2 + "Non-GAAP revenue of $11.4 billion", "Non-GAAP revenue of $11.4 billion", 11.4e9, "insufficient_evidence", ["gaap_non_gaap", "unverifiable"]),
        ("constant-currency", q2 + "Revenue of $11.3 billion in constant currency", "Revenue of $11.3 billion in constant currency", 11.3e9, "insufficient_evidence", ["gaap_non_gaap", "unverifiable"]),
        ("adjusted", q2 + "Adjusted revenue of $11.3 billion", "Adjusted revenue of $11.3 billion", 11.3e9, "insufficient_evidence", ["gaap_non_gaap", "unverifiable"]),
        ("unknown-basis-mismatch", q2 + "Revenue of $11.9 billion. Non-GAAP revenue was $11.4 billion.", "Revenue of $11.9 billion", 11.9e9, "insufficient_evidence", ["gaap_non_gaap", "unverifiable"]),
        ("unknown-basis-match", q2 + "Revenue of $11.3 billion. Non-GAAP revenue was $11.4 billion.", "Revenue of $11.3 billion", 11.3e9, "supported", ["gaap_non_gaap", "supported"]),
        ("explicit-gaap-mismatch", q2 + "GAAP revenue of $11.9 billion. Non-GAAP revenue was $11.4 billion.", "GAAP revenue of $11.9 billion", 11.9e9, "contradicted", ["gaap_non_gaap", "contradicted"]),
    ]:
        out.append(example(f"synthetic-basis-{identifier}", SYNTHETIC, text, CRM_FACTS, [claim(quote, "revenue", value, value, expected, ["revenue"] + tags)]))

    out.append(example(
        "synthetic-percent-word", SYNTHETIC, q2 + "Revenue grew 11 percent", CRM_FACTS,
        [claim("Revenue grew 11 percent", "revenue_growth", 11.0, 11.0, "supported", ["percentage", "supported"])],
    ))
    out.append(example(
        "synthetic-decline", SYNTHETIC, q2 + "Revenue declined 5% Y/Y", DECLINE_FACTS,
        [claim("Revenue declined 5% Y/Y", "revenue_growth", -5.0, -5.0, "supported", ["percentage", "supported"])],
    ))
    out.append(example(
        "synthetic-decline-sign-error", SYNTHETIC, q2 + "Revenue declined 5% Y/Y", DECLINE_FACTS,
        [claim("Revenue declined 5% Y/Y", "revenue_growth", 5.0, 5.0, "insufficient_evidence", ["percentage", "extraction_error", "unverifiable"])],
        note="a model that reports a decline as positive growth must not be verified",
    ))
    out.append(example(
        "synthetic-invented-value", SYNTHETIC, q2 + "Revenue of $11.3 billion", CRM_FACTS,
        [claim("Revenue of $11.3 billion", "revenue", 12.0e9, 12.0e9, "insufficient_evidence", ["revenue", "extraction_error", "unverifiable"])],
        note="the model's number does not appear in its own quote",
    ))

    g1 = "Initiates second quarter FY27 revenue guidance of $11.27 billion to $11.35 billion, up 10% - 11% Y/Y"
    out.append(example(
        "crm-q1-guidance-met", VERBATIM, guide_q1 + g1, CRM_FACTS,
        [claim(g1, "revenue", 11.27e9, 11.35e9, "met", ["guidance", "met", "verbatim"], claim_type="guidance"),
         claim(g1, "revenue_growth", 10.0, 11.0, "met", ["guidance", "percentage", "met", "verbatim"], claim_type="guidance")],
        release_period_end="2026-04-30",
    ))
    for identifier, low, high, expected in [("exceeded", "11.00", "11.20", "exceeded"), ("missed", "11.40", "11.60", "missed"),
                                            ("edge-met", "11.20", "11.34", "met"), ("edge-exceeded", "11.20", "11.33", "exceeded")]:
        quote = f"Initiates second quarter FY27 revenue guidance of ${low} billion to ${high} billion"
        out.append(example(
            f"synthetic-guidance-{identifier}", PERTURBED, guide_q1 + quote, CRM_FACTS,
            [claim(quote, "revenue", float(low) * 1e9, float(high) * 1e9, expected, ["guidance", expected, "boundary" if "edge" in identifier else "perturbed"], claim_type="guidance")],
            release_period_end="2026-04-30",
        ))
    q3 = "Initiates third quarter FY27 revenue guidance of $11.42 billion to $11.5 billion, up 11% - 12% Y/Y and in CC"
    out.append(example(
        "crm-q2-guidance-not-yet-reported", VERBATIM, OPEN_Q2 + "Guidance \u2022 " + q3, CRM_FACTS,
        [claim(q3, "revenue", 11.42e9, 11.5e9, "insufficient_evidence", ["guidance", "unverifiable", "verbatim"], claim_type="guidance")],
        release_period_end="2026-07-31",
    ))
    fy = "Raises full year FY27 revenue guidance to $46.1 billion to $46.4 billion, up 11% - 12% Y/Y"
    out.append(example(
        "crm-q2-full-year-guidance-not-yet-reported", VERBATIM, OPEN_Q2 + "Guidance \u2022 " + fy, CRM_FACTS,
        [claim(fy, "revenue", 46.1e9, 46.4e9, "insufficient_evidence", ["guidance", "unverifiable", "verbatim"], claim_type="guidance")],
        release_period_end="2026-07-31",
    ))
    out.append(example(
        "synthetic-guidance-non-gaap", SYNTHETIC, guide_q1 + "Non-GAAP revenue guidance of $11.20 billion to $11.30 billion for the second quarter FY27", CRM_FACTS,
        [claim("Non-GAAP revenue guidance of $11.20 billion to $11.30 billion for the second quarter FY27", "revenue", 11.2e9, 11.3e9, "insufficient_evidence",
               ["guidance", "gaap_non_gaap", "unverifiable"], claim_type="guidance")],
        release_period_end="2026-04-30",
    ))
    table = OPEN_Q1 + "The following table summarizes guidance: Q2 FY27 Guidance GAAP Non-GAAP (1) Revenue $11.27 - $11.35 billion N/A"
    out.append(example(
        "crm-q1-guidance-table-row", VERBATIM, table, CRM_FACTS,
        [claim("Revenue $11.27 - $11.35 billion", "revenue", 11.27e9, 11.35e9, "met", ["guidance", "met", "verbatim", "table"], claim_type="guidance")],
        release_period_end="2026-04-30",
        note="the row gives no period of its own; it is dated from the table header before it",
    ))
    chg = "Raises FY27 revenue guidance by $200M"
    out.append(example(
        "crm-guidance-change-amount", VERBATIM, OPEN_Q2 + "Highlights \u2022 " + chg, CRM_FACTS,
        [claim(chg, "revenue", 200e6, 200e6, "dropped", ["guidance", "extraction_error"], claim_type="guidance")],
        release_period_end="2026-07-31",
        note="the size of a raise is not a revenue level and must not be treated as one",
    ))
    out.append(example(
        "synthetic-out-of-scope-eps", SYNTHETIC, q2 + "Non-GAAP diluted EPS of $3.44, up 9% Y/Y. Operating margin of 33.1%.", CRM_FACTS,
        [claim("Non-GAAP diluted EPS of $3.44", "revenue", None, None, "n/a", ["scope_eps"], in_scope=False),
         claim("Operating margin of 33.1%", "revenue", None, None, "n/a", ["scope_margin"], in_scope=False)],
        note="metrics outside revenue and revenue growth; a correct extractor returns nothing for these sentences",
    ))
    return out


def main():
    records = build()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n", encoding="utf-8")
    return len(records)


if __name__ == "__main__":
    print(f"wrote {main()} examples to {OUTPUT}")
