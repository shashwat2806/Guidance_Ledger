import json
from collections import Counter
from pathlib import Path

VERDICT_LABELS = {
    "supported": "Supported",
    "contradicted": "Contradicted",
    "insufficient_evidence": "Insufficient evidence",
}
OUTCOME_LABELS = {
    "met": "Met",
    "exceeded": "Exceeded",
    "missed": "Missed",
    "withdrawn_superseded": "Superseded",
    "insufficient_evidence": "Insufficient evidence",
}
METRIC_LABELS = {"revenue": "Revenue", "revenue_growth": "Revenue growth"}
LONG_TERM_YEARS = 2
MARKDOWN_SPECIALS = "\\$*_`#>[]"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/"


def load_runs(directory):
    runs = {}
    for path in sorted(Path(directory).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            runs[data["ticker"]] = data
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return runs


def escape_markdown(text):
    return "".join("\\" + ch if ch in MARKDOWN_SPECIALS else ch for ch in str(text))


def format_value(metric, value, precise=False):
    if value is None:
        return "\u2014"
    if metric == "revenue_growth":
        return f"{value:.2f}%" if precise else f"{value:g}%"
    if abs(value) >= 1e9:
        return f"${value / 1e9:,.3f}B" if precise else f"${value / 1e9:,.2f}B"
    return f"${value / 1e6:,.0f}M"


def format_range(metric, low, high):
    if low is None and high is None:
        return "\u2014"
    if low is None or high is None or low == high:
        return format_value(metric, low if low is not None else high)
    return f"{format_value(metric, low)} \u2013 {format_value(metric, high)}"


def format_gap(metric, difference):
    if difference is None:
        return "\u2014"
    if metric == "revenue_growth":
        return f"{difference:.2f} pts"
    return f"{difference * 100:.2f}%"


def summary_counts(result):
    verdicts = Counter(card["verdict"] for card in result["cards"])
    outcomes = Counter(item["outcome"] for item in result["guidance"] if not _is_long_term(item["guidance"]))
    return {
        "releases": len(result["releases"]),
        "supported": verdicts["supported"],
        "contradicted": verdicts["contradicted"],
        "abstained": verdicts["insufficient_evidence"],
        "guidance_scored": outcomes["met"] + outcomes["exceeded"] + outcomes["missed"],
        "guidance_superseded": outcomes["withdrawn_superseded"],
        "guidance_pending": outcomes["insufficient_evidence"],
    }


def run_lines(result):
    run = result.get("run")
    if not run:
        return []
    lines = [f"{run['releases_processed']} of {run['releases_total']} releases fully processed"]
    for key, label in (("releases_partial", "partly processed"), ("releases_failed", "failed"), ("releases_skipped", "skipped")):
        if run.get(key):
            lines.append(f"{run[key]} {label}")
    lines.append(f"{run['claims_extracted']} claims extracted")
    return lines


def problem_lines(result):
    run = result.get("run") or {}
    lines = []
    for failure in run.get("failures", []):
        retry = "can be retried later" if failure["retryable"] else "will not succeed on retry"
        lines.append(
            f"Release {failure['accession_number']} failed during {failure['stage']} "
            f"({failure['kind']}, {failure['attempts']} attempts, {retry}): {failure['message']}"
        )
    for skipped in run.get("skipped", []):
        lines.append(f"Release {skipped['accession_number']} was skipped: {skipped['reason']}")
    return [escape_markdown(line) for line in lines]


def data_line(result):
    data = result.get("data") or {}
    mode = data.get("mode")
    if mode == "snapshot":
        return f"SEC data: frozen snapshot {data.get('snapshot_id')}"
    if mode == "live":
        return f"SEC data: live, refreshed after {data.get('ttl_hours', 24):g} hours"
    return None


def card_rows(result):
    rows = []
    for card in result["cards"]:
        claim = card["claim"]
        rows.append({
            "Verdict": VERDICT_LABELS.get(card["verdict"], card["verdict"]),
            "Metric": METRIC_LABELS.get(claim["metric"], claim["metric"]),
            "Claimed": format_range(claim["metric"], claim["value_low"], claim["value_high"]),
            "Gap": format_gap(claim["metric"], card["difference"]),
            "Period ending": claim["period_end"] or "\u2014",
            "Claim": _shorten(claim["quote"], 80),
        })
    return rows


def guidance_rows(result):
    rows = []
    for item in result["guidance"]:
        guidance = item["guidance"]
        rows.append({
            "Outcome": guidance_label(item),
            "Covers": _covers(guidance),
            "Metric": METRIC_LABELS.get(guidance["metric"], guidance["metric"]),
            "Guided": format_range(guidance["metric"], guidance["low"], guidance["high"]),
            "Result": _guidance_result(item),
            "Issued with results for": guidance["issued_in_period_ending"] or "\u2014",
            "Latest statement": {True: "Yes", False: "No"}.get(item.get("is_final"), "\u2014"),
        })
    return rows


def guidance_label(item):
    if _is_long_term(item["guidance"]):
        return "Long-term target"
    return OUTCOME_LABELS.get(item["outcome"], item["outcome"])


def card_sections(card, cik=None):
    claim = card["claim"]
    headline = VERDICT_LABELS.get(card["verdict"], card["verdict"])
    if card["difference"] is not None:
        headline += f" \u2014 {format_gap(claim['metric'], card['difference'])} from the filed figure"
    return {
        "headline": headline,
        "reason": _safe(card.get("abstention_reason")),
        "excerpt": escape_markdown(card["claim_source"]["excerpt"] if card.get("claim_source") else claim["quote"]),
        "source_line": _source_line(card.get("claim_source")),
        "range_line": _range_line(claim["metric"], card.get("accepted_range"), card.get("stated_precision")),
        "filed_lines": _fact_lines(card.get("filed_fact"), card.get("prior_fact"), cik),
        "notes": [escape_markdown(note) for note in card.get("rules_applied") or []],
    }


def guidance_sections(item, cik=None):
    guidance = item["guidance"]
    notes = [escape_markdown(note) for note in item.get("rules_applied") or []]
    if item.get("superseded_by"):
        notes.append(f"Replaced by the statement in filing {item['superseded_by']}.")
    actual = item.get("actual") or {}
    accepted = {"low": guidance.get("accepted_low"), "high": guidance.get("accepted_high")}
    return {
        "headline": f"{guidance_label(item)} \u2014 {_covers(guidance)}",
        "reason": _safe(item.get("reason")),
        "excerpt": escape_markdown(item["guidance_source"]["excerpt"] if item.get("guidance_source") else guidance["quote"]),
        "source_line": _source_line(item.get("guidance_source")),
        "range_line": _range_line(guidance["metric"], accepted, None) if actual else None,
        "filed_lines": _fact_lines(actual.get("fact"), actual.get("prior_fact"), cik),
        "notes": notes,
    }


def _safe(text):
    return escape_markdown(text) if text else None


def _shorten(text, limit):
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def _is_long_term(guidance):
    end = guidance.get("guided_period_end")
    issued = guidance.get("issued_in_period_ending")
    if not end or not issued:
        return False
    return int(end[:4]) - int(issued[:4]) > LONG_TERM_YEARS


def _covers(guidance):
    kind, end = guidance.get("guided_period_kind"), guidance.get("guided_period_end")
    if not kind or not end:
        return "Unknown period"
    return f"{kind.capitalize()} ending {end}"


def _guidance_result(item):
    guidance = item["guidance"]
    if item["outcome"] == "withdrawn_superseded":
        return "Replaced by a later statement"
    if item["outcome"] in ("met", "exceeded", "missed") and item.get("actual"):
        actual = format_value(guidance["metric"], item["actual"]["value"], precise=True)
        if item["outcome"] == "met":
            return f"Actual {actual}, within the range"
        direction = "above" if item["outcome"] == "exceeded" else "below"
        return f"Actual {actual}, {format_gap(guidance['metric'], abs(item['difference']))} {direction} the range"
    return item.get("reason") or "\u2014"


def _range_line(metric, accepted, precision):
    if not accepted or (accepted.get("low") is None and accepted.get("high") is None):
        return None
    low, high = accepted.get("low"), accepted.get("high")
    if low is None:
        span = f"up to {format_value(metric, high, precise=True)}"
    elif high is None:
        span = f"at least {format_value(metric, low, precise=True)}"
    else:
        span = f"{format_value(metric, low, precise=True)} to {format_value(metric, high, precise=True)}"
    basis = f"The claim is stated {precision}, so f" if precision else "F"
    return escape_markdown(f"{basis}iled figures from {span} are consistent with it.")


def _source_line(source):
    if not source:
        return "No citation: the quote could not be located in the filing text, so no verdict is given."
    return (
        f"Press release in filing {source['accession_number']}, characters {source['start']} to {source['end']}: "
        f"[open on sec.gov]({source['document_url']})"
    )


def _fact_lines(fact, prior, cik):
    if not fact:
        return ["No filed figure was matched for this statement."]
    lines = [_fact_line("Filed", fact, cik)]
    if prior:
        lines.append(_fact_line("Prior year", prior, cik))
    return lines


def _fact_line(label, fact, cik):
    value = escape_markdown(format_value("revenue", fact["value"], precise=True))
    text = (
        f"{label}: {value} for {fact['start_date']} to {fact['end_date']}, "
        f"{escape_markdown(fact['form'])} filed {fact['filed_date']}"
    )
    if cik:
        accession = fact["accession_number"].replace("-", "")
        return f"{text} \u2014 [filing]({ARCHIVE_URL.format(cik=int(cik), accession=accession)})"
    return f"{text} ({fact['accession_number']})"
