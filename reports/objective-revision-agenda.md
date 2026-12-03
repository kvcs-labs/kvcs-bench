# Research focus: verifiable answers under revision

**Proposed primary question:** after evidence changes, can a reader reproduce the old
decision, compute the new one, and identify exactly which recorded premises explain the
difference? Correctness here refers to a specified evidence ledger and disclosure
policy. Whether a published scientific conclusion is true is a separate question.

## First benchmark: paired change audits

Freeze a history, a query, and two disclosure cutoffs. Choose cases before running any
system. Include changes that must alter the answer and changes that must leave it alone:
an unrelated correction, a later disclosure, and an independent measurement with the
same numeric value as a retired premise. Derive expected answers independently of the
KVCS projector, and check historical reads against physically truncated histories.

| Audit task                       | Machine-checkable answer                                                                                                                                                                          |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Reproduce an earlier decision    | Value or status, version, and source span available at the old cutoff; later appends must not change this answer.                                                                                 |
| Apply a retroactive correction   | Compare the same valid date before and after the notice is disclosed; distinguish what was knowable from what is now effective.                                                                   |
| Find affected downstream records | Exact active review set for the supplied reliance edges, including transitive paths; preserve independent records. Accept any valid witness path rather than requiring arbitrary traversal order. |
| Withhold an unsupported value    | Return the declared reason: no eligible evidence, conflicting active values, or ambiguous request. Include an answerable neighbor so always abstaining cannot win.                                |

An ordinary citation is not automatically a reliance edge, and a span hash establishes
source identity, not entailment. Measure reliance annotation and evidence support
separately from executing a query over verified records. Independent human or domain
review is needed to claim accuracy against human judgments. When that is not available,
the [LLM reference protocol](holdout-01-llm-annotation.md) supports a separately labeled
model-reference study. Report coverage and unresolved cases as well as agreement; do not
treat a model vote, even a unanimous one, as independent scientific verification.

## Controls and outcomes

Compare KVCS to an equally informed version table and dependency graph as the execution
control. Compare retrieval systems both with their ordinary indexes and with the same
cutoff and version metadata. In a separate end-to-end arm, give each system only the
original releases and account for extraction and annotation work. Include unchanged,
directly stated facts as controls for which ordinary retrieval should do well.

Report complete before/after answer pairs with resolving evidence, future-version leaks,
missing and superfluous review items, false answers and false abstentions. Report update
latency and the human effort to maintain the record and reproduce a decision alongside
correctness. Do not pool unrelated task denominators. An exact tie with the table is a
semantic result; an engineering advantage requires a measured cost or audit benefit.

The [structured-query results](standalone-paired.md) motivate this protocol: under
curation, both stores achieved 30/30. The [cost study](round2-cost.md) identifies a
tradeoff for the same research question: maintaining a general ledger did not make
the measured update-and-query workload faster. Neither study yet measures analyst time.
