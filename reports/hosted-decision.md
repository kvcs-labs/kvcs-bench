# Hosted decision-review replication

The hosted runner uses the local decision-review trial builder, arm order, messages,
decoding settings and scorer. The model and full endpoint are required inputs and must
match the replication allowlist. No model-availability claim is made by preflight.

## Offline preflight

From the benchmark root, run:

```sh
uv run --frozen python -m kvcs_bench.hosted_decision --preflight \
  --fixture fixtures/paper-corrections/decision-synthetic.json \
  --fixture fixtures/paper-corrections/decision-planck.json \
  --endpoint https://openrouter.ai/api/v1/chat/completions \
  --model deepseek/deepseek-v4.1-flash-1017 --reasoning none --max-calls 56
```

The fixtures schedule 32 and 24 calls, respectively. Preflight needs no key or source
clearance; it prints counts, makes no requests and produces no scores. Add `--json`
with a **new** path to retain the schedule and message hashes. The cap applies to all
fixtures together, and a smaller cap rejects the whole run before the first request.

## Explicit live run

Only after confirming transfer rights for **all** selected source cards, change
`--preflight` to `--run --source-cleared` and supply a new `--json` report path.
The credential is read from `OPENROUTER_API_KEY` only after those checks. No file is
overwritten. Requests are sequential, with one completion per trial and `none` or `low`
reasoning. Redirects, retries, model substitutions and provider fallbacks are disabled.

The report records the planned schedule size, dispatched attempts and verified responses.
A transport, protocol or model-identity failure stops the run with a nonzero exit; its
attempt counts against the budget. An unsuccessful run has `status: failed`, not a
completed score for all cases. Malformed decision content in a verified response is
scored by the local invalid-decision rules. The report contains no cards, raw response
text, reasoning traces, credentials or exception bodies. A fresh invocation has a fresh
budget; count earlier attempts when authorizing a rerun.

## Measured synthetic-only OpenRouter runs

**Status:** Measured on `fixtures/paper-corrections/decision-synthetic.json` (32 calls per
run) using `deepseek/deepseek-v4.1-flash-1017` at `--reasoning none` and `--reasoning low`.
`fixtures/paper-corrections/decision-planck.json` remains withheld pending paper-source
transfer clearance.

| Arm     | Local Qwen3VL-2B (`both`/arms) | OpenRouter `none` correct | OpenRouter `none` supported | OpenRouter `low` correct | OpenRouter `low` invalid (`truncated`) |
| ------- | -----------------------------: | ------------------------: | --------------------------: | -----------------------: | -------------------------------------: |
| `text`  |                            1/8 |                       6/8 |                         5/8 |                      4/8 |                                      3 |
| `paths` |                            3/8 |                       7/8 |                         7/8 |                      1/8 |                                      7 |
| `history` |                          3/8 |                       8/8 |                         6/8 |                      1/8 |                                      7 |
| `both`  |                            3/8 |                       8/8 |                         8/8 |                      1/8 |                                      7 |

- **`reasoning=none` (`hosted-decision-synthetic-none.json`):** All 32/32 calls returned
  valid JSON with zero invalid outputs (21,072 prompt tokens, 990 completion tokens).
  Adding explicit revision history and dependency paths (`both`) lifted accuracy from
  **6/8** (`text`) to **8/8** (`100%`) and required-support accuracy from **5/8** to
  **8/8**, unlike local `Qwen3VL-2B` which stalled at **3/8** (`supported_correct: 1/8`).
  Because KVCS and the same-input version-table/BFS control produce identical payloads,
  this measures the value of structured context, not a KVCS-only accuracy advantage.
- **`reasoning=low` (`hosted-decision-synthetic-low.json`):** Although all 32/32 calls
  completed HTTP 200, `local.SETTINGS` enforces `max_tokens: 256`. With `reasoning=low`
  enabled (`21,872` prompt tokens, `7,723` completion tokens), reasoning tokens exhausted
  the 256-token budget on **24/32** calls (`invalid_reason: "truncated"`), dropping `both`
  to **1/8** (`7` truncated). This demonstrates that fixed low-budget structured-JSON
  protocols (`max_tokens=256`) require `reasoning=none` (or an expanded output cap) when
  paired with reasoning models.

```sh
uv run --frozen python -m kvcs_bench.hosted_decision --run --source-cleared \
  --fixture fixtures/paper-corrections/decision-synthetic.json \
  --endpoint https://openrouter.ai/api/v1/chat/completions \
  --model deepseek/deepseek-v4.1-flash-1017 --reasoning none --max-calls 32 \
  --json reports/hosted-decision-synthetic-none.json
```
