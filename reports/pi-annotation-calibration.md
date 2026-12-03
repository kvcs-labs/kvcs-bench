# Pi annotation calibration

**Status:** One live synthetic calibration through OpenCode Go. No real-paper annotations or
human reference labels were produced. This provider configuration is specific to this run.

Pi 1.6.0 used `opencode-go/deepseek-v4.1-flash` with thinking off. The only task input was a
[fictional five-card packet](../fixtures/paper-corrections/pi-annotation-calibration.txt).
The [calibration labels and required evidence IDs](../fixtures/paper-corrections/pi-annotation-calibration-gold.json)
were set before inference and not sent. The run returned one completed model turn, with 376
input tokens, 151 output tokens, and zero reasoning tokens. Pi did not report provider billing
data; a zero-valued local cost field is not evidence that the run was free.

| Unit | Expected and returned label | Returned evidence | Required evidence present |
| ---- | --------------------------- | ----------------- | ------------------------- |
| U1   | `needs_review`              | A, B, C           | Yes                       |
| U2   | `not_flagged`               | B, D              | Yes                       |
| U3   | `uncertain`                 | B, E              | Yes                       |

The three rows are from one prompt, not independent trials. Evidence scoring verifies card IDs
and required-card inclusion, not semantic sufficiency. It does not penalize additional valid card
IDs. No accuracy or reliability claim about scientific corrections follows from this calibration.

## Runtime and reproduction

The isolated agent directory declared an OpenAI-compatible provider at
`https://opencode.ai/inference/go/openai/v1` with `apiKey` set to the environment reference
`$OPENCODE_GO_API_KEY`. The model entry had `id: deepseek-v4.1-flash`, `reasoning: true`,
`contextWindow: 1000000`, `maxTokens: 1024`, and `compat` values `thinkingFormat: deepseek`,
`supportsReasoningEffort: false`, `maxTokensField: max_tokens`. Agent and provider retries
were disabled. The run used fresh directories, with no global Pi configuration changes.

For a separately authorized replay, set `PI_CODING_AGENT_DIR` to the isolated agent directory,
`PI_TELEMETRY=0`, use an empty working directory and point `FIXTURE` at the synthetic packet.
Save JSON events in a new private local path. This command makes a live inference call:

```bash
timeout 45s pi --offline --no-approve --no-tools --no-extensions --no-mcp \
  --no-skills --no-prompt-templates --no-context-files --no-themes --no-session \
  --provider opencode-go --model opencode-go/deepseek-v4.1-flash --thinking off \
  --system-prompt 'You are a blinded annotation assistant. Follow the supplied rubric and return only the requested JSON.' \
  --mode json --print "$(<"$FIXTURE")"
```

Raw events, isolated configuration and the verified score are under the workspace's local
`references/pi-annotation-calibration-v1/`. The events SHA-256 is
`f0859b97985b2f16d68f2af08ea745dfd5f6864b9952dc184f0ed71deee21ae6`; the score SHA-256 is
`5a20baea4b098f5e7895d4f198016850379508876bceb6f87a338db4565ce722`.

## Real-paper review boundary

Real-paper inference requires separate clearance for the actual payload. The human-review
packets and the prospective OPERA holdout were not sent. Keep future model labels in a separate
AI-assisted review record and never substitute them for either independent reader's response.
Use the [prospective human review protocol](real-review-evaluation.md) for human gold and to
avoid tuning a holdout after viewing predictions.
