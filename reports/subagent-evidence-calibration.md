# Cross-family subagent v3 evidence calibration (`live-subagent-v1`)

**Status:** Measured synthetic control via isolated `antigravity-subagent` invocations
(`gemini-pro-subagent`), compared against OpenRouter `deepseek/deepseek-v4.1-flash-1017`.
Because DeepSeek did not qualify on v3 annotation or audit, [OPERA H01](holdout-01-opera.md)
remains strictly gated at **0/4** reference labels.

## Harness and isolation boundaries

- **Harness label:** `antigravity-subagent` (`research` subagents, `Model: pro`), **not**
  an OpenRouter API capture and **not** human gold adjudication.
- **Isolation:** Each of the six frozen v3 prompts (three `annotate`, three `audit` from
  `cases.json` via `prompt.jq`) ran in a separate, fresh subagent instructed not to call
  any tools, inspect files, or wrap JSON in code fences. No subagent saw `key.json` or
  other calls.
- **Blind rationale scoring:** A seventh fresh `research` subagent (`27835bcd`, `Model: pro`,
  zero tool calls) evaluated `live-subagent-v1/reason-view.json` with call IDs and
  returned labels hidden.
- **Strict validation:** `references/model-evidence-calibration-v3/score_subagent.py`
  applies the exact `pairs`/`bad_constant` JSON rules and frozen `key.json` checks from
  `run.py` and `run_openrouter.py`.

## Comparison across models

| System / harness                                 | Role       | Strict | Valid IDs | Correct | Necessary refs | Grounded | Full passes | Qualified |
| ------------------------------------------------ | ---------- | -----: | --------: | ------: | -------------: | -------: | ----------: | --------- |
| OpenRouter DeepSeek (`high`)                     | Annotation |    9/9 |       9/9 |     9/9 |            7/9 |      8/9 |         7/9 | No        |
| OpenRouter DeepSeek (`max`)                      | Annotation |    9/9 |       9/9 |     9/9 |            7/9 |      6/9 |         5/9 | No        |
| `antigravity-subagent` (`gemini-pro-subagent`)   | Annotation |    9/9 |       9/9 |     9/9 |            9/9 |      9/9 |         9/9 | **Yes**   |
| OpenRouter DeepSeek (`high`)                     | Audit      |  12/12 |     12/12 |   12/12 |          12/12 |    11/12 |       11/12 | No        |
| OpenRouter DeepSeek (`max`)                      | Audit      |   8/12 |      8/12 |    8/12 |           8/12 |     8/12 |        8/12 | No        |
| `antigravity-subagent` (`gemini-pro-subagent`)   | Audit      |  12/12 |     12/12 |   11/12 |          12/12 |    12/12 |       11/12 | No        |

On annotation, `gemini-pro-subagent` passed all 9/9 checks including the `P94` transitive
citation requirements (`M37`, `M84`, `M50`, `M92` on `T33`; `M06`, `M19`, `M92` on `T77`)
where DeepSeek omitted citations at both `high` and `max`. On audit, `gemini-pro-subagent`
passed 11/12 (`B81` was marked `unsupported` for omitting `M37`/`M84`/`M50` from the reply's
refs, whereas the frozen key marks `B81` `supported` because `M06`/`M19`/`M92` already
establish the unmapped alternative origins).

## H01 gate status

OPERA H01 remains locked at **0/4** reference labels. Under the reference protocol, a
two-model reference label requires two independent, qualified model families plus an
independent predictor. Neither OpenRouter DeepSeek (`7/9` annotate, `11/12` audit) nor
`gemini-pro-subagent` (`9/9` annotate, `11/12` audit) satisfied both qualification gates,
so no H01 payload was dispatched or scored.

## Reproduce offline

From `references/model-evidence-calibration-v3/`:

```bash
set -euo pipefail
sha256sum --strict -c inputs.sha256
sha256sum --strict -c live-subagent-v1/results.sha256
python3 -B score_subagent.py blind live-subagent-v1 | cmp live-subagent-v1/reason-view.json -
python3 -B score_subagent.py score live-subagent-v1 | cmp live-subagent-v1/score.json -
```
