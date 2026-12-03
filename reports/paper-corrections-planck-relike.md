# Planck and RELIKE correction pilot

## What this case tests

The Planck corrigendum corrects Eq. (87b), an upper bound on early optical depth, from
0.007 to 0.023. The pinned RELIKE v1 preprint uses the old result in several comparisons,
but its separately calculated PCA upper bound of 0.020 is not a downstream numerical
consequence of 0.007. Eq. (87a) is also corrected, from 0.006 to 0.018 under a different
prior. It is represented in the ledger but is not the review root. See the
[sources and proposed labels](../fixtures/paper-corrections/PLANCK-RELIKE-PROVENANCE.md).

The six review units are paraphrased claims from one real downstream preprint: four
comparisons to review and two independent estimates not to flag for this correction.
They are not six independently sampled papers. The labels and supplied edges were
derived from the same source assessment; this is a developmental case, not a blind
human-annotated evaluation or a test of automatic dependency extraction.

## Results

Each row shows the same field and ordinal filters, shared retrieval candidates between
arms, and identical exact-bound matching. Each triplet is true flags / false flags /
misses. The clean graph columns have the same results for plain graph and KVCS.

| Ranker | `k` | Candidates | Retrieval + exact | Clean graph, matched | Clean graph, expanded | Missing edge, expanded | Noisy edge, expanded |
| ------ | --: | ---------: | ----------------- | -------------------- | --------------------- | ---------------------- | -------------------- |
| BM25   |   3 |          3 | 1/0/3             | 2/0/2                | 4/0/0                 | 3/0/1                  | 4/1/0                |
| Qwen3  |   3 |          3 | 2/0/2             | 2/0/2                | 4/0/0                 | 3/0/1                  | 4/1/0                |
| BM25   |   6 |          5 | 3/0/1             | 4/0/0                | 4/0/0                 | 3/0/1                  | 4/1/0                |
| Qwen3  |   6 |          6 | 3/0/1             | 4/0/0                | 4/0/0                 | 3/0/1                  | 4/1/0                |

Both rankers retrieve the independent PCA result first, but it is not flagged by the
exact-bound rule or the clean graph. At `k=3`, BM25 retrieves the abstract's implicit
comparison, which the exact-bound rule misses because that sentence has no literal 0.007.
Qwen3 retrieves the explicit two-step comparison instead. With the larger budget both
retrieve the abstract; removing its edge makes both expanded graph arms miss it. Adding
the wrong edge flags the independent PCA estimate. At `k=6` the candidate counts differ
because BM25 drops zero-score cards; no matched-budget claim is made across rankers there.

All four runs select the right historical and corrected evidence cards for both equations
(four of four, zero wrong versions). The field and ordinal filters leave one eligible card
per query. This is a filter check, not a retrieval result or a KVCS advantage.

## Same-edge control

The plain control builds an adjacency list from the validated fixture edges and performs
directed breadth-first traversal. An edge is available when its dependent record has been
disclosed. A retired premise or intermediate remains traversable; eligibility for review
is applied after traversal. Construction and traversal take `O(V + E)` time and space,
before scoring review candidates.

Exact affected assertion IDs agree with KVCS for all four edge variants in each Planck
run and for the earlier Figure 5C case at BM25 `k=3`. The control uses the same candidates
and exact-bound rule in the matched and expanded views. Expansion can improve review
recall, but it uses candidates outside the retrieval budget. This experiment isolates the
value of recorded edges, not a KVCS-specific advantage. A subsequent comparison should
test historical replay and provenance maintenance under sequential corrections with an
equally informed versioned baseline.

## Case selection for an expanded evaluation

1. Freeze an original claim, its public correction, and a pinned downstream version with
   an exact anchor for the candidate use. Shared data, an ordinary citation, or a later
   criticism of the old claim does not establish reliance.
2. Include positive, unaffected, and insufficient-evidence units. Have two reviewers
   annotate independently from the sources, without seeing system results or supplied
   graph edges; record disagreement and adjudicate before scoring held-out cases.
3. Separate claims within one paper from independent citation chains when aggregating.
   The current suite has two real correction notices, only one with a verified real
   downstream reuse. Figure 5C remains a synthetic downstream control.

## Reproduce

Fixture SHA-256: `22b312f53b0fc0616e7b8cb8aea3b91f08a3461af8b157a97cfb8af34c5b2810`.
Use the local GGUF and environment from the [Figure 5C protocol](paper-corrections.md).

```sh
fixture=fixtures/paper-corrections/planck-relike.json
for k in 3 6; do
  uv run --frozen python -m kvcs_bench paper-corrections \
    --fixture "$fixture" --top-k "$k" --plain-graph \
    --json "reports/paper-corrections-planck-relike-bm25-k$k.json"
  uv run --frozen python -m kvcs_bench paper-corrections \
    --fixture "$fixture" --top-k "$k" --plain-graph --ranker llama-cpp \
    --embedding-model "$MODEL" --embedding-gpu-layers all \
    --json "reports/paper-corrections-planck-relike-embedding-k$k.json"
done
```

Figure 5C traversal parity can be checked without overwriting its historical report:

```sh
uv run --frozen python -m kvcs_bench paper-corrections \
  --fixture fixtures/paper-corrections/fig5c.json --top-k 3 --plain-graph
```
