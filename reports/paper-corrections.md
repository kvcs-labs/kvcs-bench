# Paper correction pilot

## Case

[Li and Pan's article](https://doi.org/10.1371/journal.pone.0353687) reported `r = 0.28`
and `p < 0.01` for Fig. 5C. The [publisher's correction](https://doi.org/10.1371/journal.pone.0356799)
retains the coefficient and tightens the reported bound to `p < 0.001`. The old inequality
is still mathematically true; a note that copied the previous bound or classified it for a
review table may nevertheless need updating. The work was not retracted.

The primary correction is real. The evidence cards are paraphrases, and all downstream
notes and dependency annotations are synthetic. See the [fixture provenance](../fixtures/paper-corrections/PROVENANCE.md).

## Protocol

- Both arms use the same ordinal and version filtering, BM25 (`top_k=8`), and fixed
  rules for choosing an evidence card or flagging retrieved notes that repeat the old bound.
  No answer model is used.
- The KVCS arm appends the correction as an assertion transition and adds notes from the
  TMS impact set to the same lexical review list. It cannot remove flags from that list.
- The candidate-matched view counts only notes also retrieved by BM25. The expanded view
  allows traversal beyond those candidates and lists all outside-retrieval hits separately.
- The clean edges are supplied annotations, not model predictions. The no-edge control
  and the missing-edge and noisy-edge variants change only the edges, not the gold labels.
- BM25 scores the eligible cards in one pass over their tokens, then sorts candidates.
  For `N` eligible cards and `T` total tokens, time is `O(T + N log N)` and memory is
  `O(T + N)`, plus query terms. TMS uses the kernel's existing SQLite traversal; this
  pilot does not measure its scaling or latency.

## Results

All four shared evidence checks chose the expected card, with zero wrong-version
selections. The field and version filters left one eligible card per query, so this
is a filter sanity check, not evidence of retrieval accuracy or a KVCS advantage.

| Review arm                           | True flags | False flags | Missed | Precision | Recall |
| ------------------------------------ | ---------: | ----------: | -----: | --------: | -----: |
| Version-filtered BM25 + exact match  |          1 |           1 |      2 |       50% |    33% |
| KVCS, no edges                       |          1 |           1 |      2 |       50% |    33% |
| KVCS, clean edges, candidate-matched |          2 |           1 |      1 |       67% |    67% |
| KVCS, clean edges, expanded          |          3 |           1 |      0 |       75% |   100% |
| KVCS, one missing edge, expanded     |          1 |           1 |      2 |       50% |    33% |
| KVCS, one noisy edge, expanded       |          3 |           2 |      0 |       60% |   100% |

The clean graph finds the reporting-category note already in the candidate set. It
also follows that dependency to an aggregate review note that BM25 did not retrieve.
Removing the first dependency loses both hits. A false dependency flags an otherwise
unaffected background note. An independent use of the same bound remains a lexical
false positive in every arm. The unchanged coefficient and the future note are not flagged.

## Local embedding follow-up

The follow-up uses the same frozen fixture, queries, field and horizon filters,
exact-bound review rule, and supplied edges. Each retrieval method ranks the eligible
cards once per query; its lexical-only and graph-augmented arms share those candidates.
Run both rankers with `top_k=8` for continuity and `top_k=3` to enforce a budget below
the six eligible downstream cards. Report review results both within the shared
candidate set and with graph expansion. Do not compare an expanded arm with a fixed
budget as if their candidate counts matched.

The local run used Qwen3-Embedding-0.6B Q8_0 with `llama-embedding` build 12359
(`b1b770d`), last-token pooling, 1,024 dimensions, and cosine similarity. The encoder
received the same unmodified query and card texts as the BM25 comparison, with no
model-specific query instruction or threshold tuning. BM25 drops zero-score matches;
the dense ranker returns up to `k` cards without a similarity cutoff. `k` is therefore
an upper bound, not a guarantee of equal candidate counts across retrieval methods.

| Ranker    | `k` | Retrieved | Retrieval + exact | Clean KVCS, matched | Clean KVCS, expanded | Missing edge, expanded | Noisy edge, expanded |
| --------- | --: | --------: | ----------------- | ------------------- | -------------------- | ---------------------- | -------------------- |
| BM25      |   3 |         3 | 1/0/2             | 1/0/2               | 3/0/0                | 1/0/2                  | 3/1/0                |
| Embedding |   3 |         3 | 1/0/2             | 1/0/2               | 3/0/0                | 1/0/2                  | 3/1/0                |
| BM25      |   8 |         5 | 1/1/2             | 2/1/1               | 3/1/0                | 1/1/2                  | 3/2/0                |
| Embedding |   8 |         6 | 1/1/2             | 3/1/0               | 3/1/0                | 1/1/2                  | 3/2/0                |

Each score is true flags / false flags / missed notes. The no-edge control equals
the retrieval-only rule in all four runs. All runs retain the four evidence-selection
sanity checks with zero wrong-version selections.

At `k=3`, the rankers return the same three notes in the same order. The two clean-edge
hits come only from graph expansion. At `k=8`, dense retrieval includes the aggregate
review note that BM25 does not return. The matched graph arm can then flag it, but simply
changing the ranker leaves the exact-bound baseline unchanged. The expanded graph arm
produces the same result with both rankers. The supplied edges still drive the gain,
and the missing-edge and noisy-edge controls still expose their effect. This is not a
claim about dense retrieval quality at scale or about naturally occurring dependencies.

## Limits

This single case tests the behavior of supplied dependency links. It does not establish
performance on real citing papers, the accuracy of dependency extraction, or superiority
over a model-based RAG system or a plain traversal of the same graph. For a stronger
comparison, use several real correction chains with independently reviewed downstream
labels, match candidate budgets, and keep the ranker and decision rule fixed across
arms. Test a plain traversal baseline using the same supplied edges.

## Reproduce

```sh
uv run --frozen python -m kvcs_bench paper-corrections \
  --fixture fixtures/paper-corrections/fig5c.json \
  --top-k 8 --json reports/paper-corrections-fig5c.json
```

The local dense reports and the stricter BM25 comparison can be reproduced with:

```sh
uv run --frozen python -m kvcs_bench paper-corrections \
  --fixture fixtures/paper-corrections/fig5c.json \
  --top-k 3 --json reports/paper-corrections-fig5c-bm25-k3.json

for k in 3 8; do
  uv run --frozen python -m kvcs_bench paper-corrections \
    --fixture fixtures/paper-corrections/fig5c.json \
    --top-k "$k" --ranker llama-cpp --embedding-model "$MODEL" \
    --embedding-gpu-layers all --json "reports/paper-corrections-fig5c-embedding-k$k.json"
done
```

Set `MODEL` to a local GGUF path. The JSON reports record the exact model hash, runtime
build, and settings. Dense ranking encodes the query and its eligible cards per call,
with no persistent index. For `N` eligible cards and `D` embedding dimensions, post-encoder
ranking takes `O(ND + N log N)` time and `O(ND)` additional space. This run does not measure
inference latency or throughput.

Run from the benchmark repository. For a nested worktree using the main checkout's
environment, set `PYTHONPATH="$PWD/src"`, `UV_NO_SYNC=1`, and `UV_PROJECT_ENVIRONMENT`
to the absolute path of that checkout's `.venv`.
