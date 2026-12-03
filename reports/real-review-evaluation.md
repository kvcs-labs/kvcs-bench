# Prospective comparison against independently reviewed claims

This document covers the human-reference track. The separate
[LLM reference policy](holdout-01-llm-annotation.md#reference-policy) permits explicitly
LLM-referenced evaluation without waiting for human annotations.

## What can be scored

The two existing packets contain six RELIKE units and three CODATA units. They were
selected during development for known downstream reuse. Freeze reader responses before
any new model run on these cases. Independent judgments on these cases do not convert
them into a held-out or representative corpus. Do not change a packet, decision rubric,
threshold or candidate pool in response to a new result and then call it a replication.

| Question                                    | Reference                                   | Denominator                                                         |
| ------------------------------------------- | ------------------------------------------- | ------------------------------------------------------------------- |
| Did the readers independently agree?        | Original A/B responses, before adjudication | Valid paired responses per chain; report missing/invalid separately |
| Did the model choose the adjudicated label? | Frozen consensus or adjudicated human label | Frozen units per chain, with failed predictions counted explicitly  |
| Do cited IDs resolve at the horizon?        | Versioned card and source manifest          | Predictions, with empty evidence sets shown separately              |
| Does the cited evidence justify the answer? | Separately reviewed evidence annotations    | Not measured by the current labels alone                            |

A reader's source locator explains their reasoning; it is not an exhaustive list of all
evidence that could justify the same answer. Do not derive a strict required-card set
from those locators without a separate annotation protocol. Likewise, an intentional
`uncertain` label is a valid human decision, not a missing response. Report the original
reader vocabulary for agreement and use the documented label mapping only for export.

## Freeze order

1. Verify both blank packets and the pinned source versions. Give readers separate copies.
   Keep proposed edge labels, prior model predictions and coordinator materials private.
2. Preserve both original returns and their digests. Compute agreement first; retain
   disagreements before any adjudicator resolves them. Do not fill blanks from a model.
3. For each chain, lock the final human label file, its digest, the unit-to-card mapping,
   horizon, candidate pool, graph and version facts. Reuse archived model predictions
   only when their unit boundaries and inputs match, and identify them as pre-existing.
4. Before a new run, record the model and prompt hashes, endpoint and budget, evidence
   threshold and four context conditions. Keep the same candidate pool in all arms.
   For hosted runs, verify clearance for the actual payload independently of whether a
   model is free. The existing synthetic-only free runner does not admit paper fixtures.
5. Report counts by chain, by gold label, and by paired change from text alone to full
   context. Always include coverage: assigned units, frozen units and scored predictions.
   Do not pool nine claims as nine independent correction chains. Separate disagreements
   between two readers from disagreements between a model and the final human label.

Use the [coordinator guide](../harness/human-review/README.md) to assign the readers,
the [receipt and export instructions](review-freeze.md) to freeze their judgments, and
the [synthetic Decider protocol](decider-protocol.md) for the earlier model experiment.
