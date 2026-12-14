# Architecture

Principle: **an LLM extracts, deterministic code verifies, and every verdict is traceable to evidence.**

## Flow

1. **SEC data** (`core/ingestion/sec_store.py`). Every SEC response is stored under its content hash with its URL and fetch time. Live mode refreshes data older than the configured limit and refuses to silently use outdated data. Snapshot mode replays a frozen set of sources exactly.
2. **Facts** (`core/ingestion/xbrl.py`). Revenue facts keep their taxonomy and a basis derived from it. Only facts with a GAAP basis are ever matched to claims.
3. **Release text and context** (`core/extraction/periods.py`). The release's own period end, fiscal year and quarter are read from its opening paragraph.
4. **Passages** (`core/extraction/passages.py`). The whole release is split into overlapping, sentence-aware passages with stable ids and original character offsets. Passages with no revenue or guidance signal, and number-heavy tables, are skipped.
5. **Raw model replies** (`core/extraction/cache.py`). Only the model's raw reply is cached, keyed by release, passage, model, prompt, call settings and the passage text. Nothing derived is cached.
6. **Parse** (`core/extraction/claims.py: parse_claims`). Structural validation only.
7. **Post-process** (`core/extraction/claims.py: postprocess_claims`), always re-run from the raw reply:
   - locate the quote in the text (span);
   - parse the numbers in the quote and confirm the model's values against them (`numbers.py`);
   - resolve the basis: quote, number context, section label, then the release's other measures (`basis.py`);
   - resolve the period: current, prior year, prior quarter, fiscal label, or ambiguous (`references.py`).
8. **Verification** (`core/verification/checker.py`). The claim's own stated precision gives an accepted range (`precision.py`). Inside is supported, outside is contradicted, and a contradiction needs an established basis.
9. **Guidance** (`core/guidance/scoring.py`, `tracker.py`). Scored against the filed actual using the same stated-precision rule, then grouped by period so only the latest statement counts.
10. **Run result** (`core/pipeline.py`). Evidence cards, tracked guidance, a run summary, every failure and skip, and the SEC data version, saved as JSON for the interface.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LLM_MODEL`, `LLM_API_KEY` | | model and key (LiteLLM) |
| `LLM_TEMPERATURE` | unset | pass a temperature to the model |
| `LLM_REASONING_EFFORT` | unset | pass a reasoning effort to the model |
| `EXTRACTION_MODE` | `full` | `full` reads the whole release in passages; `head` reads only the first 5,000 characters |
| `SEC_USER_AGENT` | required for live fetches | identifies you to the SEC |
| `SEC_CACHE_MODE` | `live` | `live` or `snapshot` |
| `SEC_CACHE_TTL_HOURS` | `24` | live mode refreshes saved SEC data older than this |
| `SEC_SNAPSHOT_ID` | | snapshot to replay in snapshot mode |
| `SEC_STORE_DIR` | `cache/sec_store` | where SEC data is stored |

## Reproducing a run

```python
from core.ingestion.sec_store import make_sec_client
from core.pipeline import analyze_company, save_run

client = make_sec_client()
result = analyze_company("CRM", releases=4, client=client)
client.freeze("crm-2026-12")
save_run(result)
```

Later, `SEC_CACHE_MODE=snapshot SEC_SNAPSHOT_ID=crm-2026-12` replays exactly the SEC data that run used. The model's raw replies are cached too, so with the same model, prompt and settings the whole run repeats without any model calls.

## Failure handling

- A passage whose model call fails is recorded and the rest of the release is still processed (status `partial`).
- A release that fails is recorded and the other releases are still processed.
- A release that cannot be downloaded is recorded as skipped with the reason.
- Each failure is classified: `transient` (rate limits, timeouts, connection and server errors, retried with doubling waits), `permanent` (rejected requests, bad keys, not retried) or `invalid_response` (the model never returned usable JSON).
- A user interrupt is never swallowed. `checkpoint=` lets a caller save partial results after every release.
