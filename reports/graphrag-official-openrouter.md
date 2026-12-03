# Official Microsoft GraphRAG 3.3.0 vs KVCS (`deepseek/deepseek-v4.1-flash-1017`)

**Status:** Measured with stock Microsoft GraphRAG `3.3.0` (`standard` indexing + `local_search`
with `response_type` permitting `ABSTAIN` and `[Data: ...]` citations) on OpenRouter
`deepseek/deepseek-v4.1-flash-1017` (`seed=17`, `temperature=0`, `reasoning=none`) plus local GPU
`Qwen3-Embedding-0.6B-Q8_0.gguf`, providing an exact single-model, single-embedder comparison
against the 7 Round 2 arms in [round2-rag-openrouter.md](round2-rag-openrouter.md). Machine-readable
artifact: [graphrag-official-openrouter.json](graphrag-official-openrouter.json).

## 1. End-to-end QA and leakage comparison (`n = 30` paired questions)

| System / arm | Model | Correct (`n=30`) | Numeric (`n=20`) | Correct abstain (`n=10`) | Anchor in ctx (`n=20`) | Ctx stale | Ctx future | Out stale | Out future |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `hybrid/unfiltered` | DeepSeek v4.1 Flash | 20 | 10 | 10 | 18 | 18 | 17 | 0 | 3 |
| `hybrid/cutoff` | DeepSeek v4.1 Flash | 21 | 11 | 10 | 18 | 18 | 0 | 0 | 0 |
| `hybrid/kvcs` | DeepSeek v4.1 Flash | **22** | **12** | 10 | **20** | **0** | **0** | **0** | **0** |
| `hybrid/table` | DeepSeek v4.1 Flash | **22** | **12** | 10 | **20** | **0** | **0** | **0** | **0** |
| `graph/cutoff` | DeepSeek v4.1 Flash | **23** | **13** | 10 | 17 | 18 | 0 | 0 | 0 |
| `graph/kvcs` | DeepSeek v4.1 Flash | **22** | **12** | 10 | **20** | **0** | **0** | **0** | **0** |
| `graph/table` | DeepSeek v4.1 Flash | **22** | **12** | 10 | **20** | **0** | **0** | **0** | **0** |
| `graphrag-3.3.0/full` | DeepSeek v4.1 Flash | 11 | 3 | 8 | 4 | 9 | **20** | 0 | **3** |
| `graphrag-3.3.0/truncated-as-of` | DeepSeek v4.1 Flash | 14 | 4 | 10 | 4 | 8 | 0 | **2** | 0 |

Key findings on identical LLM (`deepseek/deepseek-v4.1-flash-1017`) and embedder weights:

1. **Future leakage in single-index GraphRAG:** Running `local_search` on a single full-corpus
   GraphRAG `3.3.0` index (`raw`, 35 docs) exposes future horizon documents in context on
   **20/30 queries**, cites future evidence on **14/30 queries**, and leaks **3/30** future values
   into final answers, reducing overall accuracy to **11/30**.
2. **Stale contamination and lossy entity-centric retrieval under truncated snapshots:** Rebuilding
   separate GraphRAG `3.3.0` indexes per horizon (`as-of-1..4` plus `raw`) eliminates future leaks
   (`0/30`) and recovers `10/10` abstentions, raising total accuracy to **14/30**, yet still leaks
   superseded claims into context (**8/30**) and final answers (**2/30**) because GraphRAG has no
   typed `SUPERSEDED` or TMS justification invalidation. Moreover, GraphRAG entity/community
   abstraction retrieves the exact numeric anchor chunk into `local_search` context on only **4/20**
   answerable questions (vs **20/20** for `hybrid/kvcs` and `graph/kvcs`).
3. **Why full index rebuilds break interactive incremental updates:** Unlike KVCS (which projects any
   horizon from one append-only ledger in milliseconds), standard GraphRAG requires rebuilding a
   fresh entity/relationship/community index per disclosure boundary.

## 2. Indexing cost & rebuild latency vs KVCS

| Snapshot / store | Docs | Wall time | Indexing LLM calls | Prompt tokens | Completion tokens | Index API cost | Query median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `graphrag-3.3.0` (`as-of-1`) | 7 | 32.085 s | 14 | 23,491 | 6,483 | $0.001434 | - |
| `graphrag-3.3.0` (`as-of-2`) | 14 | 43.798 s | 30 | 38,448 | 10,397 | $0.002204 | - |
| `graphrag-3.3.0` (`as-of-3`) | 20 | 57.400 s | 40 | 50,658 | 12,671 | $0.002679 | - |
| `graphrag-3.3.0` (`as-of-4`) | 25 | 70.241 s | 50 | 61,150 | 16,120 | $0.003391 | - |
| `graphrag-3.3.0` (`raw` / h=6) | 35 | 90.800 s | 66 | 83,652 | 20,760 | $0.004377 | 1.489 s (`full`) / 1.406 s (`as-of`) |
| **GraphRAG 5-horizon total** | **101** | **294.324 s** | **200** | **257,399** | **66,431** | **$0.014085** | ~1.41–1.49 s |
| **KVCS** ([round2-cost.md](round2-cost.md), 2,048 diamond) | n/a | **8.36 ms** append / **27.91 ms** append+read | **0** | **0** | **0** | **$0.000000** | 18.93 ms warm (10.66 ms project) |

Rebuilding all 5 GraphRAG `3.3.0` snapshots consumed **294.324 s** of pipeline runtime (`313.56 s`
initial cold wall time during live run) and **200 LLM indexing calls** (`$0.014085`) even on a tiny
35-passage corpus, whereas KVCS commits an incremental update on a 2,048-assertion diamond graph in
**8.36 ms** (`27.91 ms` including transitive closure read) with **zero** indexing LLM calls and allows
arbitrary historical horizon projection on demand.
