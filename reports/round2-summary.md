# What changed when retrieval respected revisions?

**The measured gain was from using revision and dependency information. The equally
informed table matched KVCS.** The primary passage study is a local experiment on five
synthetic research domains. The official Microsoft GraphRAG implementation was not run.

## Same generator, 30 paired questions

All arms excluded future releases. The unprojected arms could still retrieve a claim
superseded by that date or a downstream claim relying on a superseded premise. Both
projected systems received the same supplied revision/dependency annotations. The
retrieval graph is a separate text-based method, not Microsoft's community index.

| Retriever                         | Only disclosure cutoff | Plus KVCS | Plus version table | Stale output: cutoff / KVCS / table |
| --------------------------------- | ---------------------: | --------: | -----------------: | ----------------------------------- |
| BM25 + local dense embeddings     |                  15/30 |     18/30 |              18/30 | 6 / 0 / 0                           |
| Graph-augmented passage retrieval |                  15/30 |     17/30 |              17/30 | 7 / 0 / 0                           |

Scores above come from the **separately frozen schema-constrained repeat**. A correct
number needed the correct evidence ID; a correct abstention needed no citation. The
first JSON-object run yielded no strictly valid answers because the model did not return
bare allowed citation IDs. Both runs are preserved. In the repeat, citation options
came from retrieved IDs, not gold. All arms used the same three-passage limit and the
same local answer model. Each run had 180 arm/task evaluations but only 91 real
generations; the other 89 reused identical request bytes. KVCS/table requests matched
in 30/30 tasks for each retriever. There was no positive contribution from the choice
of store on these model-facing inputs.

Hybrid retrieval with KVCS gained four answers and lost one; graph retrieval with KVCS
gained three and lost one. Both projected retrievers included the gold anchor on 20/20
answerable tasks, but **none of the six arms abstained correctly on the ten remaining
tasks**. Zero stale or future evidence does not by itself teach a generator to abstain.
See [the original run](round2-rag.json), [the repeat](round2-rag-repair.json) and
[the paired audit](round2-rag-repair-audit.json) for domain/category breakdowns.

## Other experiments

| Question                                                       | Observable result                                                                                                                                                                                                                                | Scope                                                                                                                                             |
| -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Does selecting related passages improve cross-paper synthesis? | With dates enforced, paired selection supplied both needed passages for 11/21 theme opportunities versus 6/21 for lexical selection. Correct themes with both citations were 3/21 versus 1/21.                                                   | Four synthetic programs, 24 briefs, eight questions, one generator. This is a retrieval comparison, not a KVCS result. [Report](round2-global.md) |
| How sensitive is review to bad edges?                          | KVCS and BFS reached exactly the same IDs across all 35 perturbations. One missing intermediate edge could hide two of three affected items.                                                                                                     | Two development cases, including one with synthetic downstream notes. Not a measured extraction error rate. [Report](round2-edges.md)             |
| Can a reader replay a prefix within a release?                 | Character-clipped KVCS, physical prefixes and an offset-filtered table each matched 9/9 gold views. Reading the whole ordinal matched 1/9.                                                                                                       | A single bulletin; the native impact API still has ordinal-only scope. [Report](round2-prefix.md)                                                 |
| What does a revision cost?                                     | Both stores passed 3,680 repeated answer checks across eight workloads. With 2,048 assertions on a fanout-12 diamond, adding a late edge and serving the first answer took median 27.91 ms on KVCS versus 9.76 ms on the indexed SQLite control. | Shared local machine, not independent research questions, online concurrency tests, or enterprise scale. [Report](round2-cost.md)                 |

## Interpretation and remaining comparison

This suite supports version-aware evidence selection for changing findings and exposes
its costs. It does not establish superior learned extraction, global synthesis, lower
maintenance effort, or a KVCS-specific accuracy advantage over a comparably informed
system. Do not combine the denominators above. The prospective real-paper H01 case
remains sealed and unscored. A direct [Microsoft GraphRAG head-to-head](round2-graphrag.md)
requires an authorized compatible runtime; its absence is not a score of zero.
