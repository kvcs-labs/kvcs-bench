# kvcs-bench

**Reproducible evaluation suite for evolving-knowledge RAG, bitemporal replay, and horizon-safe QA.**

Core Kernel: [`kvcs`](https://github.com/kvcs-labs/kvcs) · Portal: [kvcs.xuepoo.xyz](https://kvcs.xuepoo.xyz) · Experiment Index: [Experiment Catalog](reports/README.md)

![Agentic RAG repeats search and inspection within a step limit; QCCE Fast selects eligible evidence before answer synthesis.](docs/figures/02-qcce-vs-agentic-rag-flow.svg)

Unlike static `Recall@k` suites, `kvcs-bench` jointly scores answer correctness, **pre-horizon context leakage**, stale-truth pruning, valid-time precision, and 3-run evidence-bundle reproducibility across matched baselines.

![Matched comparisons of selected MemoryAgentBench scores, query-stage token usage, and append-to-first-answer latency.](docs/figures/04-benchmark-3table-summary.svg)

## Key Tracks

| Suite                              | Focus                                     | Headline Signal                                                                |
| ---------------------------------- | ----------------------------------------- | ------------------------------------------------------------------------------ |
| **MemoryAgentBench** (`8` cols)    | Public continual memory (`gpt-4o-mini`)   | **63.55%** unweighted mean (`FC-SH` 96.25%, `FC-MH` 24.75%, `0` failed calls)  |
| **QCCE vs. Agentic RAG** (`n=120`) | Paired 3-model leak & repro study         | **0.00%** context leak vs. `70.0`–`84.2%`; `85`–`100%` 3-run bundle match      |
| **GraphRAG 3.3.0 & P0–P2**         | Incremental updates, TimeQA, 100k scale   | `0.014 ms` cached read @ 100k; `22.1 s` incremental audit; `29/30` tiered JTMS |
| **Public Bitemporal Parity**       | `BEAR-B`, `ALFRED`, `MQuAKE`, `VersionQA` | `1,157/1,157`, `15/15`, `3,000/3,000`, `0%` off-route leaks                    |

## Layout & Quick Start

```text
tasks/       # task instances and schemas
harness/     # runners, QCCE engine, scorers, reporters
baselines/   # hybrid RAG, ReAct agentic loops, GraphRAG, and KVCS adapters
fixtures/    # synthetic and rights-cleared corpora
reports/     # reproducibility reports and cost ledgers
```

```sh
uv sync
just check
uv run python -m kvcs_bench run \
  --corpus fixtures/synthetic/company-policy/corpus.json \
  --tasks tasks/v0.jsonl \
  --baseline kvcs
```

Every committed fixture is synthetic, public-domain, or explicitly rights-cleared. Raw copyrighted texts, credentials, and paper PDFs are excluded.

## License

Code is licensed under **Apache-2.0** (see [LICENSE](LICENSE)); synthetic tasks and fixtures under `fixtures/` are dedicated to the public domain under **CC0-1.0** (see [NOTICE](NOTICE)).
