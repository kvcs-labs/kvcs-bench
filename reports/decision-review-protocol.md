# Does evidence context change a model's correction decisions?

## Question and unit

Given the same correction and the same downstream claim, does supplying the model with
recorded dependency paths or version history change whether it correctly requests review?
The unit is one **claim at a specified disclosure horizon**, not a retrieved passage or a
whole paper. Review is a request to recheck reliance on the corrected premise. It is not
a judgment that the claim is false. The pilot uses a development fixture with all three
labels and the existing Planck/RELIKE example. These are descriptive, within-case results.

## Paired conditions

| Condition | Shared evidence text | Disclosed dependency paths | Disclosed version history |
| --------- | -------------------- | -------------------------- | ------------------------- |
| Text      | Yes                  | No                         | No                        |
| Paths     | Yes                  | Yes                        | No                        |
| History   | Yes                  | No                         | Yes                       |
| Both      | Yes                  | Yes                        | Yes                       |

Fix the candidate pool before prediction. Use the same model weights, instructions,
decoding parameters, output allowance and decision schema in every condition. Run each
prediction without previous chat turns or another prediction as context. A condition can
add tokens; an equal output allowance does **not** imply identical input length or
inference cost. Retrieval recall is outside the scope of this comparison.

Use the fixture's `needs_review`, `unaffected`, or `insufficient_evidence` target.
Missing evidence is not itself affirmative evidence of independence. Give the model
opaque evidence identifiers; withhold gold labels, support sets, and benchmark object
names. A path is an annotation supplied to the model, not an independently inferred fact.
An equally informed version table and graph are the appropriate control for attributing
any gain to KVCS specifically. The historical exact-match and graph-only results remain
separate controls, not the text-only model's score.

## Analysis fixed before inference

1. Report all attempts and invalid decisions, keeping failures in the denominator.
   Distinguish an intentional `insufficient_evidence` answer from a malformed response
   or nonexistent citation. Treat service failure as a failure, not a successful run.
2. For each case and condition, give correct/total and results by gold label. Show when
   a class has zero support instead of claiming perfect recall for it. Do not average
   six claims from RELIKE as if six independent publications had been sampled.
3. Compare matched predictions, especially **text vs both**: count wrong-to-right and
   right-to-wrong changes. Equal totals can mask opposite changes on different claims.
4. Report verifiable citation IDs separately from whether they support the judgment.
   A hash proves the identity of a span. Matching a hand-authored support set is still
   not independent expert certification of entailment.
5. Retain hashes, labels, sanitized evidence references and runtime configuration. Keep
   source text, prompts, free-form model responses and host-specific paths out of reports.
   Do not select a better seed or edit targets after inspecting the predictions.

## Scope of the run

The local text-only inference pilot and the requested hosted DeepSeek replication are
distinct runs. The latter needs source-transfer clearance and an explicit call budget;
local results cannot stand in for that model. The separate five-paper synthesis experiment
measures another task and is not part of the correction-review call count.
