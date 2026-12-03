# Experiment catalog

Start here for benchmark reports, machine-readable results, and reproducibility instructions.
Reports are the entry points for their inputs, runner, controls, and limitations. Do not hand-edit
generated JSON. The catalog describes this review worktree, not what has been published.

## Historical projection and replay

The [merge checkpoint regression](merge-checkpoint.md) records a second checkpoint discrepancy
and its verified, unmerged repair.

| Study                                               | Results and status                                                                                                                           |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| [Synthetic v0](v0-summary.md)                       | Measured: [KVCS](v0-kvcs.json), [visible latest](v0-visible-latest.json), [naive latest](v0-naive-latest.json), and [oracle](v0-oracle.json) |
| [Sequential corrections](correction-replay.md)      | Measured: [seven replay horizons](correction-replay-sequential.json)                                                                         |
| [Forked revisions and valid time](branch-replay.md) | Measured: [original checkpoint discrepancy](branch-replay.json) and [isolated repair](branch-replay-fixed.json); repair is not merged        |
| [Character-level prefix](round2-prefix.md)          | Measured: [physical-truncation comparison](round2-prefix.json)                                                                               |
| [Replay and storage cost](round2-cost.md)           | Measured: [matched version-store comparison](round2-cost.json)                                                                               |
| [Synthetic narrative stress](narrative-stress.md)   | Measured: [9/9 mystery-novel invariant checks](narrative-stress.json)                                                                        |
| [Structural ablation & cost](ablation-summary.md)   | Measured: [7-variant ablation](ablation-summary.json) + cross-study cost synthesis                                                           |

To regenerate the synthetic v0 reports:

```sh
for baseline in oracle visible-latest naive-latest kvcs; do
  uv run python -m kvcs_bench run \
    --corpus fixtures/synthetic/company-policy/corpus.json \
    --tasks tasks/v0.jsonl \
    --baseline "$baseline" \
    --json "reports/v0-$baseline.json" >/dev/null
done
```

The corpus hash and task count are recorded in `tasks/v0.meta.json`.

## Scientific correction review

| Study                                                     | Results and status                                                                                                                                       |
| --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Figure 5C](paper-corrections.md)                         | Measured: real correction, synthetic downstream notes; report links BM25, embedding, and graph results                                                   |
| [Planck and RELIKE](paper-corrections-planck-relike.md)   | Measured developmental pilot: one authentic downstream paper and same-edge traversal controls                                                            |
| [Muon and CODATA](downstream-screening-muon.md)           | Source-screened candidate chain; not an independently human-labeled accuracy result                                                                      |
| [Dependency perturbations](round2-edges.md)               | Measured: [missing and noisy edges](round2-edges.json)                                                                                                   |
| [Prospective human evaluation](real-review-evaluation.md) | [Blank review kit](../harness/human-review/README.md) and [label freeze process](review-freeze.md); independent human labels pending                     |
| [OPERA holdout](holdout-01-opera.md)                      | [Selection protocol](holdout-01-selection.md); four-arm preflight only; [LLM annotation pilot](holdout-01-llm-annotation.md) yielded no reference labels |

The [H01 v2 calibration](holdout-01-llm-calibration.md) measured schema compliance
and semantic support separately. Neither model qualified, and H01 remains unscored.
The [DeepSeek Flash calibration](deepseek-evidence-calibration.md) measured `high`
and `max` on fresh synthetic packets (both in the initial OpenCode Go partial run and
the complete 12/12 OpenRouter replication). Neither effort qualified.
The [subagent v3 calibration](subagent-evidence-calibration.md) compares an isolated
`antigravity-subagent` control (`9/9` annotate, `11/12` audit) against OpenRouter DeepSeek;
OPERA H01 remains locked at 0/4 eligible reference labels.
The [Haiku 5.5 comparison attempt](haiku-evidence-calibration.md) records the
per-request price tiers and HTTP 403 on the first-party, Bedrock, and Vertex routes;
no answers were scored.

## Retrieval, synthesis, and decision models

The [Pi annotation calibration](pi-annotation-calibration.md) is a measured synthetic-only
OpenCode Go run, separate from the human review and the hosted replication protocol.
The [Pi fact-card development pilot](pi-annotation-development.md) reports label agreement and
evidence completeness on two previously inspected real chains; it is not human or holdout scoring.

| Study                                                     | Results and status                                                                                                                                                  |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Paired local model decisions](decision-review-local.md)  | Measured: [protocol](decision-review-protocol.md), [synthetic](decision-synthetic-run.json), [Planck](decision-planck-run.json); evidence support scored separately |
| [Typed Decider](decider-synthetic.md)                     | Measured: [protocol](decider-protocol.md), [synthetic live results](decider-synthetic-live.json)                                                                    |
| [Hosted decision replication](hosted-decision.md)         | Measured synthetic-only OpenRouter runs (`none` 8/8 `both`, `low` truncated at 256 cap); Planck withheld pending source clearance                                   |
| [Round 2 comparison](round2-summary.md)                   | Measured: [common protocol](round2-protocol.md), [passage QA](round2-rag.md), and [global synthesis](round2-global.md), with separate denominators                  |
| [Round 2 hosted (`deepseek`)](round2-rag-openrouter.md)   | Measured 7-arm OpenRouter comparison (`20, 21, 22, 22, 23, 22, 22` / 30; `$0.000489`): [openrouter JSON](round2-rag-openrouter.json)                             |
| [End-to-end LLM extraction](e2e-extraction.md)            | Measured OpenRouter chronological extraction (`0.8485` combined F1, `1` K-5 catch) + `curator-repair` branch (`11 -> 0` stale): [JSON](e2e-extraction-openrouter.json) |
| [Official GraphRAG (`local`)](graphrag-official-local.md) | Measured local pilot: [audit](graphrag-official-local.json), [snapshot exporter](round2-graphrag-inputs.md); supersedes the [initial blocker](round2-graphrag.md)   |
| [Official GraphRAG (`deepseek`)](graphrag-official-openrouter.md) | Measured OpenRouter 3.3.0 (`11/30` full, `14/30` as-of; `$0.014085` 5-rebuild index): [JSON](graphrag-official-openrouter.json)                             |

## Standalone structured queries

| Study                                           | Results and status                                                                                                          |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| [Paired standalone study](standalone-paired.md) | Measured: [30 measurement questions](standalone-paired.json) without an embedding index or generator                        |
| [Language boundary](standalone-boundaries.md)   | Measured: [intent and execution scores](standalone-boundaries.json)                                                         |
| [Spacing stress test](standalone-spacing.md)    | Measured: [perturbation](standalone-spacing.json) and [offset-preserving normalization](standalone-spacing-normalized.json) |

## Public datasets

- [BEAR-B Daily replay](bear-replay.md): measured against official answers and independent snapshots for 26 lookup patterns across 89 snapshots. The report links the runner and local result location.
- [VersionQA snapshot routing](versionqa.md): measured on 43 software and 60 legal questions. The report links the runner and lists the local frozen inputs and results with hashes. This is snapshot retrieval, not answer scoring.
- [ALFRED GDPC1 replay](alfred-replay.md): measured across 15 `(cutoff, as_of)` bitemporal cells on all three pinned vintages (`15/15` parity, `15/15` prefix match, `0` future leaks).
- [MQuAKE multi-hop replay](mquake-replay.md): measured separately on `MQuAKE-T` (1,868 cases) and `MQuAKE-CF-3k-v2` (3,000 cases) against a matched SQLite table + BFS control, no-dependency baseline, and naive latest baseline.
- [MQuAKE-T hosted E2E QA](mquake-e2e-qa.md): measured OpenRouter 4-arm QA on stratified `n=60` cases across `H1` and `H2` (`120/120` KVCS/table parity; `$0.002009`).
- [TimeQA hosted valid-time eval](timeqa-eval.md): measured OpenRouter valid-time `as_of` BM25 evaluation keeping Easy (`n=50`) and Hard (`n=50`) strictly separate.
- Interactive Web explorer: launch via `uv run --frozen python -m kvcs_bench web-demo --help` (zero hardcoded paths, ports, or model endpoints).

## Study planning

The [objective revision research agenda](objective-revision-agenda.md) defines the paired audit:
reproduce an old answer, explain a change, and preserve unaffected claims. Keep plans separate
from measured results, and register new experiments here with the report and result location.
