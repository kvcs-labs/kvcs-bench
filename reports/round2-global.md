# Round two: can the model synthesize recurring findings across papers?

**A better evidence set did not yield a reliable synthesis.** With publication-date filtering, paired selection put both supporting passages in context for 11 of 21 eligible themes; lexical top-six did so for 6. The same local model returned a correctly described, exactly cited theme for only 3 and 1, respectively. No answer recovered the entire gold set without error. At the early cutoff, unfiltered retrieval exposed future passages in all four programs, and the model used them even though its prompt stated the cutoff.

## What was compared

Four distinct, original synthetic research programs cover ceramic glaze defects, ferry wayfinding, astronomical timing bias and room acoustics. Each has six two-passage research briefs. Each question asks for _all_ recurring specific findings across that program, assessed on December 31, 2024 (four papers) and December 31, 2025 (six). A single-paper observation is insufficient: each gold theme has exactly two independent supporting papers and two named passage anchors. There are eight questions and 21 horizon-specific theme opportunities (8 early, 13 current). The experiment tests accumulating evidence, not revision or retraction.

`lexical` ranks the raw passages by BM25 against the question. `paired` builds a graph over raw passages with cross-paper TF-IDF cosine edges. It greedily chooses three disjoint edges, balancing similarity, mean question relevance and redundancy with earlier edges. This is **mechanical evidence selection**: no graph edge, summary, theme name or gold label is shown to the model. Both arms present the six chosen verbatim passages sorted by anchor. `blind` indexes all releases; `dated` excludes future papers before computing even corpus statistics. Both prompts contain the actual cutoff and source dates. This is a local experiment, not Microsoft GraphRAG, an official graph implementation, an H01 evaluation, or a comparison to a learned hybrid retriever.

Only findings and citations in the final answer are model-generated. The model had a common 384-token evidence ceiling (actual 259-268), 240-token output ceiling, temperature 0, seed 71 and the same unlabeled JSON schema in every arm. Full prompts were 426-440 tokens. There were 32 arm/question evaluations and 24 actual completions: each current blind/dated pair had byte-identical prompts and reused one reply; early prompts were all distinct. All calls used local `Qwen3VL-2B-Instruct-Q4_K_M.gguf`, SHA-256 `089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae`, via llama.cpp build 12359 (`b1b770d`), six CPU threads, device `none`, zero GPU layers, and no KV or operator offload. The run took 190 seconds including startup.

## Results by horizon

Available = enough evidence to answer the theme (both gold anchors in context). Covered = distinct eligible theme with a matching description **and** both correct shown anchors. Unsupported includes wrong pairs, irrelevant claims and themes not yet established; it does not necessarily mean the claim is factually false. Four measures must be read together: evidence availability, supported answer coverage, item errors and invalid outputs. All denominators retain invalid trials.

| Horizon | Retrieval       | Available/gold | Covered/gold | Unsupported/parsed items | Invalid/queries | Future passages shown | Parsed items citing future passages |
| ------- | --------------- | -------------: | -----------: | -----------------------: | --------------: | --------------------: | ----------------------------------: |
| Early   | Lexical, blind  |            1/8 |          0/8 |                    11/11 |             1/4 |                     8 |                                   7 |
| Early   | Lexical, dated  |            4/8 |          1/8 |                    11/12 |             1/4 |                     0 |                                   0 |
| Early   | Paired, blind   |            4/8 |          0/8 |                      7/7 |             2/4 |                     9 |                                   6 |
| Early   | Paired, dated   |            5/8 |          2/8 |                    13/16 |             0/4 |                     0 |                                   0 |
| Current | Lexical, either |           2/13 |         0/13 |                      4/4 |             3/4 |                     0 |                                   0 |
| Current | Paired, either  |           6/13 |         1/13 |                      5/6 |             2/4 |                     0 |                                   0 |

One correctly grounded but duplicate item in early paired/dated counts as a parsed item, not additional coverage or an unsupported item. For example, in the early astronomical timing question, blind lexical retrieval showed a 2024 shutter-lag observation (`C13`) and a 2025 confirmation (`C67`). The generated answer paired them to claim recurrence in 2024. Filtering prevented the citation leak but did not by itself teach the model that one early observation was insufficient: there were 3 early out-of-horizon theme mentions in valid lexical/dated replies and 2 in paired/dated, despite zero future anchors in evidence or answers.

## Results by program

Each cell gives **covered/gold; unsupported items; invalid answers; parsed items citing future anchors** over the program's two horizons. For the full numerator/denominator breakdown, see `summary` and the original replies in [the machine-readable report](round2-global.json).

| Program                 | Lexical blind | Lexical dated | Paired blind | Paired dated |
| ----------------------- | ------------- | ------------- | ------------ | ------------ |
| Ceramic surface defects | 0/5; 4; 1; 3  | 0/5; 0; 2; 0  | 0/5; 4; 1; 4 | 1/5; 2; 1; 0 |
| Ferry wayfinding        | 0/5; 0; 2; 0  | 1/5; 4; 1; 0  | 0/5; 0; 2; 0 | 1/5; 4; 1; 0 |
| Stellar transit times   | 0/5; 3; 1; 2  | 0/5; 4; 1; 0  | 0/5; 3; 1; 0 | 0/5; 6; 0; 0 |
| Room acoustics          | 0/6; 8; 0; 2  | 0/6; 7; 0; 0  | 1/6; 5; 0; 2 | 1/6; 6; 0; 0 |

**Invalid does not mean leak-free.** Nine of 24 distinct completions reached the 240-token limit (14 of 32 rows after identical current replies were reused). No truncation was repaired or retried. Invalid responses earn zero coverage and are excluded from parsed item counts. As a separate post-run audit, scanning their raw quoted IDs revealed future ferry anchors `B08` and `B35` in both blind early replies and future transit anchors `C27` and `C89` in the paired blind early reply. Including these fragments, **4/4 early raw replies in each blind arm contained a future anchor; 0/4 in each dated arm did**. A valid-only comparison would understate leakage and make ferry's zero unsupported items look better than they are.

## Reproduction and limits

The [fixture](../fixtures/synthetic/round2-global/PROVENANCE.md) separates hand-authored exhaustive tag sets and exact supporting anchors from the model inputs. Fixed regex conjunctions map a generated description to a tag; only an unambiguous match with the exact supporting anchor pair is credited. This is a mechanical operational definition, not an independent human judgment of paraphrase or entailment. With six evidence slots the current room-acoustics question's four disjoint evidence pairs cannot all fit. These eight constructed questions, one small model, one decoding budget and overlapping early/current gold do not establish a population-level or product ranking.

Before generation, `freeze.json` pinned dataset, gold, scorer/runner, settings and all per-arm prompt hashes. Gold SHA-256: `b8951c5d39973e8e51bccf22239052d7fb42692ea0934f191cfc32064c78296b`. Freeze SHA-256: `d0a702b1c30e1a2e0331878b6998c702b8376926605eabf1cebda2997e23a137`, recorded in KVB-0001 CarryCtx note `PX-0030`. The JSON includes selected anchors, exact generated responses (including truncated ones), completion provenance, model identity, token usage, per-item scoring and all grouped counts. No network fetch or model installation is required. From the worktree root, use an already installed compatible llama.cpp server and set `MODEL` to the verified GGUF:

```sh
PYTHONPATH=src python3 -m kvcs_bench.round2_global verify
DECISION_GPU_LAYERS=0 PYTHONPATH=src python3 -m kvcs_bench.round2_global run \
  --threads 6 --model "$MODEL" --output /tmp/round2-global-rerun.json
```

The focused tests replay retrieval and grading against the stored answers without calling the generator. `run` verifies the freeze before making any request, starts a private loopback-only CPU server, enforces the evidence cap with that model's tokenizer, and stops the server afterward.
