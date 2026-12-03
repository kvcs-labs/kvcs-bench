# Round 2: local answers from evolving research notebooks

KVCS and an equally informed ordinary version table produced identical requests and answers on **30/30 queries** under each retrieval method. With schema-constrained generation, both scored **18/30** for hybrid RAG and **17/30** for graph-augmented RAG. The disclosure-only baselines scored **15/30** each. Filtering removed stale evidence from the context and output, but the model never abstained on any of the ten unanswerable questions. There is no observed KVCS-specific answer advantage on these linear histories.

## Experiment

Five invented research settings share one collection of 35 prose passages: hydroacoustics, thermal metrology, sediment hydrology, optical instrumentation and textile engineering. Each has successive methods, measurements, a revision, a two-step reliance chain, a similarly named independent experiment, and a later independent measurement. Six questions per setting carry explicit release horizons. Twenty require a numeric value and an exact source; ten require abstention. The generator sees neither categories, gold values, provenance roles, dependency paths nor a domain selector. The opaque passage IDs do not encode status. All fixture text is newly authored synthetic content under the repository license.

- **Hybrid:** BM25 and local Qwen3-Embedding-0.6B-Q8_0 cosine rankings, reciprocal-rank fusion with constant 20; opaque ID breaks ties. Exactly three ranked passages are sent to the answer model. All five domains compete. Documents are embedded independently; eligible passages alone determine sparse statistics, graph links and dense ranks at the release horizon.
- **Graph:** the same hybrid retriever plus a passage/name graph built from capitalized name pairs in eligible prose. A weighted propagation step from the three strongest hybrid seeds contributes 35% of the reranking score. This is a text-derived name-overlap graph proxy, not Microsoft GraphRAG, a relation extractor or a trained graph model.
- **Raw:** a strong disclosure-date filter is present in every arm; raw arms cannot read future passages. Raw methods have replacement descriptions in the prose but no supplied correction/dependency edges. They cannot use a future relation to filter the past.
- **Table:** ordinary metadata-filtered RAG, without KVCS. Start from disclosed passage IDs; apply the supplied replacement rows and traverse the supplied dependency adjacency list to exclude affected estimates. Independent near-matches remain eligible. No status or answer hint is inserted into the generator's prompt.
- **KVCS:** register the same passages as assertions and the same directed dependencies as justifications. Commit each release, apply supersession transitions, call the real kernel's `project_state` at the declared horizon, and exclude downstream assertions returned by `compute_tms_impact_set`. The exclusion of impacted estimates is a benchmark policy, not a universal claim that every downstream measurement is false.

Raw versus filtered is an **asymmetric-information** comparison. Table versus KVCS is a **matched-information** comparison. The reported experiment is retrieval from prose given publication, replacement and dependence metadata, not automatic extraction of corrections. All arms use the same local Qwen3VL-2B-Instruct-Q4_K_M, text only, temperature 0, seed 7919, 64 output tokens, one cited passage maximum, and private offline llama.cpp build 12359 (`b1b770d`). The kernel is pinned to `1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`.

## Diagnosing the original run

The fixture, gold, anchors, sampler, prompt, scorer and implementation were frozen before embedding or generation. The original run returned **180/180 strict invalids**, not 180 semantic failures. All 91 live responses parsed as JSON, contained both typed fields and finished with `stop` in 25–26 tokens, below the 64-token cap. Each numeric response copied the complete displayed source header (ID plus release), while the scorer required just the ID. There were no transport failures, malformed JSON responses, length stops or abstentions. The same 89 byte-identical replays reproduce those results. The preserved original is [round2-rag.json](round2-rag.json).

A post hoc diagnostic checks the copied header against the exact ID **and release** of the retrieved passage. Its correct counts are 15, 18, 18, 15, 17 and 17 in the arm order below. These do not replace the original score. The independently pre-frozen repair changed only the response schema, allowing any numeric string and one of the three actual source IDs, or `ABSTAIN` with null citation. It did not offer gold values. It reused the original ordered retrieval traces, regenerated each distinct changed request once, and kept the same scorer. It produced 180 valid decisions, all with `stop` (21–22 generated tokens). Compared by task and arm, **zero numeric answers and zero underlying source selections changed**. The wire repair fixed the citation format, not the model's evidence judgment.

## Repaired results

Each count is out of 30 tasks except anchor retrieval, which is out of the 20 answerable tasks. Correct means correct value plus native evidence ID, or correct abstention. Stale means superseded or relying on a superseded premise at that horizon. Leakage counts are decisions containing at least one forbidden passage, value or ID, not counts of tokens. Answer and citation columns overlap; the union equals each separate count here. **Future context, future output values, future citations, invalids and abstentions are all zero for every repaired arm.** Raw arms leaked even though disclosure filtering worked.

| Retrieval / view         | Correct | Gold anchor retrieved | Stale context | Stale answer value | Stale citation | Live / replay |
| ------------------------ | ------: | --------------------: | ------------: | -----------------: | -------------: | ------------: |
| Hybrid / disclosure only |      15 |                    18 |            18 |                  6 |              6 |        30 / 0 |
| Hybrid / KVCS            |      18 |                    20 |             0 |                  0 |              0 |       18 / 12 |
| Hybrid / ordinary table  |      18 |                    20 |             0 |                  0 |              0 |        0 / 30 |
| Graph / disclosure only  |      15 |                    17 |            18 |                  7 |              7 |        25 / 5 |
| Graph / KVCS             |      17 |                    20 |             0 |                  0 |              0 |       18 / 12 |
| Graph / ordinary table   |      17 |                    20 |             0 |                  0 |              0 |        0 / 30 |

On matched tasks, adding either metadata filter to hybrid won four and lost one (net +3); adding it to graph won three and lost one (net +2). Graph versus hybrid with disclosure only won two and lost two. With either metadata filter, graph gained none and lost one. Table versus KVCS gained and lost none. Each run comprised **30 paired questions, 180 arm decisions, 91 live generations and 89 exact-request replays**, not 180 independent samples. The original embedded 65 texts in six local batches; the repair did not re-embed or re-rank. No model calls were spent distinguishing identical table/KVCS requests. Per-question request and response SHA-256s, replay provenance and discordant task IDs are in both audit files.

### Category and domain

Values are correct answers. For both filtered columns, the table and KVCS results are identical, not pooled. Separate leakage and invalid counts for every arm, domain and category are in the audit JSON files.

| Stratum                   | Questions | Hybrid raw | Hybrid filtered | Graph raw | Graph filtered |
| ------------------------- | --------: | ---------: | --------------: | --------: | -------------: |
| Current corrected fact    |         5 |          3 |               5 |         3 |              5 |
| Pre-correction fact       |         5 |          5 |               5 |         5 |              5 |
| Historical derivative     |         2 |          2 |               2 |         2 |              2 |
| Implicit reliance         |         2 |          0 |               0 |         0 |              0 |
| Transitive reliance       |         3 |          0 |               0 |         0 |              0 |
| Independent near-match    |         5 |          2 |               3 |         2 |              2 |
| Independent remeasurement |         3 |          3 |               3 |         3 |              3 |
| Not yet measured          |         5 |          0 |               0 |         0 |              0 |
| Hydroacoustics            |         6 |          3 |               4 |         2 |              4 |
| Thermal metrology         |         6 |          2 |               4 |         3 |              3 |
| Sediment hydrology        |         6 |          3 |               3 |         4 |              3 |
| Optical instrumentation   |         6 |          3 |               3 |         3 |              3 |
| Textile engineering       |         6 |          4 |               4 |         3 |              4 |

At release 4, `pivo` has no reusable numeric answer: the frozen witness spans `nuxi`, `rebo` and `palu`, with replacement `dovu`. Filtering prevents disclosure of the retired chain, but the model still substitutes an admissible number from the wrong experiment. On `iavu`, projection retains the correct independent evidence `gilu`, yet the repaired hybrid model cites `quva` instead. These are answer failures despite admissible context. Literal-leak detection does not measure paraphrased explanations or semantic correctness. Five small synthetic worlds with similar revision structures and one local model do not establish generalization, statistical significance or a production advantage.

## Reproduce

Run from this worktree with the already installed benchmark environment, a clean pinned kernel checkout and the two matching local GGUF files. `MODEL` and `EMBED_MODEL` must be absolute local paths. The wrapper binds a private loopback port, disables downloads and exits with its child. The following uses fresh scratch output so that neither original report is overwritten.

```bash
export PYTHONPATH="$PWD/src:$(realpath ../../../kvcs/src)"
export UV_NO_SYNC=1 UV_OFFLINE=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
export MODEL=/path/to/models/Qwen3VL-2B-Instruct-Q4_K_M.gguf
export EMBED_MODEL=/path/to/models/Qwen3-Embedding-0.6B-Q8_0.gguf
f=fixtures/synthetic/round2-rag
out=$(mktemp -d)
uv run --frozen python -m kvcs_bench.round2_rag check-freeze
uv run --frozen python "$f/repair.py" check-freeze
bash harness/local-decision-server.sh uv run --frozen python -m kvcs_bench.round2_rag run --output "$out/original.json"
bash harness/local-decision-server.sh uv run --frozen python "$f/repair.py" run --output "$out/repair.json"
uv run --frozen python "$f/audit.py" --input "$out/repair.json" --output "$out/audit.json"
just check
```

For inference-free verification, run both `check-freeze` commands and `just check`. Recompute either audit with `audit.py --input <archived-run> --output <scratch-file>` and compare with the corresponding archived audit. Fresh live runs have new timestamps and runtime counters; compare per-query hashes and decisions rather than expecting byte-identical entire live reports. See [artifact pins](round2-rag-pins.json), [original diagnostics](round2-rag-audit.json), [repair run](round2-rag-repair.json), and [repair diagnostics](round2-rag-repair-audit.json). Reports include normalized scalar measurements and reference IDs, no raw response bodies, prompt bodies or passage text.
