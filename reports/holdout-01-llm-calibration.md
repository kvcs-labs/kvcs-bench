# H01 structured annotation and blind audit calibration

**Status:** Measured, local only. Neither model qualified. H01 has **0/4** eligible
LLM reference labels and no four-arm predictions. The original annotation remains
in the [v1 report](holdout-01-llm-annotation.md).

## Protocol and results

The v2 protocol was frozen before the new calls but after inspection of v1, so it
is exploratory for H01. A schema-constrained Qwen3VL-2B annotation covered six
synthetic units, two per class. A distinct MiniCPM5-1B model first judged four units
without seeing the candidate replies, then audited one sound and one deficient
reply per unit in anonymized order. The candidates were authored calibration
examples, not outputs of either annotator. The rubric, input and model hashes,
reply order, token caps and gate thresholds were fixed before inference.
Calibration required correct labels or support verdicts, valid citations, all
necessary evidence, and a grounded explanation. Coordinator rationale checks
were frozen for replay, but were not independent human gold.

| Calibration stage             | Strict responses | Correct labels or verdicts | Necessary IDs present | Passed all semantic checks |
| ----------------------------- | ---------------: | -------------------------: | --------------------: | -------------------------: |
| Qwen annotations              |              1/1 |                        3/6 |                   6/6 |                        0/6 |
| MiniCPM independent judgments |              3/4 |                        2/4 |                   3/4 |                        0/4 |
| MiniCPM reply audits          |              4/4 |                        1/8 |                   6/8 |                        0/8 |

One Qwen response covered six units; each audit covered two candidates. The Qwen
envelope and citations passed mechanical checks, but the justifications did not
establish the labels. Both `uncertain` units were misclassified. MiniCPM failed
to reject any of the four deficient replies. One independent judgment hit the
frozen output cap and was counted as invalid. The failures were not explained
by format or truncation alone. Format success on a different packet does not
isolate the effect of schema constraints relative to the original H01 turn.

## Consequence for OPERA

The failed gates disabled the new Qwen annotation and eight MiniCPM reference
calls on H01. The old Pi/DeepSeek response remains format-valid, but its labels
were not promoted. Strict paired agreement remains undefined. The fixed
diagnostic on U04 did run: with anonymized versions of the two readable v1
replies, MiniCPM endorsed a `not_flagged` reply while its own reason described
why the numerical application warranted a recheck. This diagnostic could not
promote a reference under the protocol. It does not show how a qualified judge
would decide U04 or other units.

The [four-arm evaluation](holdout-01-opera.md#eligibility-for-a-four-arm-comparison)
remains gated. Do not treat unresolved or ineligible rows as `uncertain` labels,
and do not lower the threshold after inspecting these outcomes. If another model
is tested, freeze a new calibration with fresh controls for unsupported
rationales and explicit conditional claims before reusing H01.

The subsequent [DeepSeek Flash calibration](deepseek-evidence-calibration.md)
compared `high` and `max` on new synthetic packets. Neither effort passed the
annotation gate and both audit runs were incomplete. No new H01 inference ran.

## Reproduce offline

The local archive is `references/holdout-01-llm-v2/` at the workspace root.
It holds `protocol.md`, `study.py`, the frozen request and result manifests,
the captured returns and the rationale assessments. There were **10** new local
completions and no hosted calls, retries, or installs. Replaying the scorer
verifies captured results; it does not regenerate the completions.

From that archive directory:

```bash
set -euo pipefail
sha256sum --strict -c inputs.sha256
sha256sum --strict -c gate-decision.sha256
sha256sum --strict -c results.sha256
python3 study.py review-view | cmp calibration-review-view.json -
python3 study.py gates | cmp calibration-gates.json -
python3 study.py score | cmp score.json -
```

Score SHA-256: `37b9aab34c1540b0273b28eded8e3eca7932b14ae5e8e8cce5c0028761e56724`.
