# H01 LLM reference annotation pilot

**Status:** Measured annotation pilot. Two model returns; zero eligible reference labels.
No four-arm predictions or human annotations were produced.

## Reference policy

LLM annotators may provide the reference for development and explicitly labeled model-reference
evaluations when human reviewers are unavailable. Report agreement with an LLM reference, not
human accuracy. The [human protocol](real-review-evaluation.md) remains a separate optional
track, and its forms and original outcomes are not filled from model replies.

Freeze units, sources, instructions, evidence rules, and model configurations before the
first call. Have different model families work separately without access to other replies,
system predictions, or the evaluated dependency graph. Retain the original returns and report
format failures, label agreement, and evidence support separately. Reference labels require
both valid returns to agree and both explanations to be supported. A disagreement, missing
return, or unsupported rationale leaves the reference unset; it is not an `uncertain` vote.
Evidence review can also use an LLM: give a separate reviewer the claim and cited cards,
without annotator or system-arm identity. If a third-model adjudication policy is used in a
future round, freeze it in advance and mark adjudicated rows separately from original agreement.
Do not score a predictor against a reference it helped produce. Independent calls on a shared
packet can still have correlated errors.

## H01 result

Two isolated requests used the same eight coordinator-written factual cards and four bounded
units from the [OPERA case](holdout-01-opera.md). Pi 1.6.0 called OpenCode Go
`deepseek-v4.1-flash` with thinking off. Local llama.cpp build 12359 ran
`Qwen3VL-2B-Instruct-Q4_K_M` with temperature zero, seed 17, and reasoning off. Both caps were
1,024 output tokens. There were no model retries or prompt revisions. Only the fact cards,
source locators, and review instructions were sent to Go. The originals, human packets,
analyst graph, and prepared system requests remained local. Both model turns completed.

| Unit                                   | Pi / DeepSeek  | Qwen diagnostic only | Frozen LLM reference |
| -------------------------------------- | -------------- | -------------------- | -------------------- |
| U01: general threshold expression      | `uncertain`    | `needs_review`       | None                 |
| U02: electron-speed precision          | `not_flagged`  | `not_flagged`        | None                 |
| U03: reduced expression                | `uncertain`    | `not_flagged`        | None                 |
| U04: conditional numerical application | `needs_review` | `not_flagged`        | None                 |

DeepSeek supplied all four rows in the prescribed object. Qwen supplied a bare array, so it
failed the frozen envelope rule. Strict paired coverage is **0/4** and strict agreement is
undefined. Reading the array without treating it as valid gives **1/4** diagnostic agreement.
All cited IDs in both readable outputs resolve. Semantic support was not separately scored;
there were no strictly valid pairs to qualify for reference labels. Notably, Qwen's U04 label
and its explanation point in different directions, and its discussion treats the numerical
values for two differently defined speed parameters as a discrepancy. Fixing an envelope
alone would not solve these issues.

Pi recorded 1,145 input and 327 output tokens, with zero reasoning tokens and no provider
billing data. The local turn recorded 1,181 input and 748 output tokens. The four units come
from one paragraph of one paper; they are not independent replications.

## Reproduce offline

In local `references/holdout-01-llm-v1/`, the pre-call `inputs.sha256` pins the packet,
model digest, settings, and design. `results.sha256` pins the original captures and scoring.
The score SHA-256 is `75eba43fb0babef979991b6db075dbaec10e75a1a1eeef6433e661034e9845fe`.

```bash
set -euo pipefail
sha256sum --strict -c inputs.sha256
sha256sum --strict -c results.sha256
jq -ne --rawfile rubric rubric.txt --rawfile packet_raw packet.json \
  --slurpfile packet packet.json --slurpfile events pi.events.jsonl \
  --slurpfile qwen_request qwen.request.json --slurpfile qwen_response qwen.response.json \
  -f score.jq | cmp score.json -
```

In a subsequent round, separate schema conformance, calibration-label correctness, and
evidence support. Retain the original capture: any new annotation of H01 follows
inspection of these results and is not a new held-out case. No human annotation is
required to attempt another explicitly LLM-referenced study; the gates for a downstream
comparison are documented in the [H01 protocol](holdout-01-opera.md#eligibility-for-a-four-arm-comparison).

The [v2 calibration](holdout-01-llm-calibration.md) was run separately. It did not
qualify a second annotator or a third-model adjudicator, so neither the original
returns nor the reference coverage changed.
