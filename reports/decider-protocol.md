# Perplexity Decider: synthetic correction pilot

## Frozen before inference

Use only the original synthetic workshop fixture, SHA-256
`4100e623a305c1083222220517a547ec8b844dc7e0876aa86819052c896a03db`.
The four candidates at each of two horizons form eight units; they are not eight
independent papers. Freeze all units including two `insufficient_evidence` labels,
three `unaffected`, and three `needs_review`. Do not modify the historical Qwen run.

Keep each unit's horizon, target, correction, cards and opaque IDs identical to the
local pilot. Cross the presence of supplied paths and version history: text alone,
paths alone, history alone, both. The local trial builder counterbalances presentation
order. Its same-input version-table/BFS parity check must pass before transmission.

Use the [free Decider V1.3 model](https://openrouter.ai/perplexity/pplx-decider-v1.3:free)
through the [Decisions endpoint](https://openrouter.ai/docs/guides/features/decisions).
Each request asks one three-way `choice` and one `noul` question for each visible card.
Select cards with probability **at least 0.5**, independently of the winning label.
Do not insert missing references or force at least one selection. No score threshold is
tuned on the outputs. Four conditions on eight units schedule **32 requests**, containing
32 label questions and 272 evidence questions. No model substitutions or paid retries.

## Reporting

- Report correct labels with all scheduled units as the denominator for completed runs.
  An empty evidence set cannot undo a valid label; a correct label cannot certify the
  evidence. A failed or incomplete run is not a completed experiment.
- Report `needs_review`, `unaffected` and `insufficient_evidence` separately. Show
  text-to-both changes by unit. The always-review and most-frequent-class controls
  each achieve 3/8. Do not use an independent-samples significance test on these units.
- Report strict supported decisions using the frozen required/optional citations and
  context requirements. Typed card questions always use disclosed IDs, so merely
  returning an existing ID is not an evidence-quality gain over the chat protocol.
- Keep probability vectors for later inspection. This experiment cannot establish
  calibration, measure the benefit of KVCS over an equally informed table, or determine
  performance on real papers. A comparison with Qwen changes both model and interface.
- The inference payload contains only the visible synthetic state and generic questions.
  The key is used only for authentication; gold labels and required citation sets stay
  local. Keep reports to identifiers, scores, usage and digests. Do not send paper fixtures.
