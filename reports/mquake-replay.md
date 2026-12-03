# MQuAKE-T and MQuAKE-CF-3k-v2 multi-hop revision replay

Pinned Python KVCS (`1f0f4a9`) matched an independent SQLite version-table and BFS
dependency control across **1,868/1,868** real-world edit chains in `MQuAKE-T` and
**3,000/3,000** counterfactual multi-edit chains in `MQuAKE-CF-3k-v2` (reported separately,
with zero pooled denominators). Every retired hop triggered `compute_tms_impact_set`
on its dependent multi-hop conclusion with **0** false flags on independent control
assertions.

This is a deterministic structured-ledger and dependency-propagation benchmark over
pinned MQuAKE triples, not an end-to-end LLM model-editing leaderboard score.

## Protocol

Each split is ingested into an isolated `KvcsRepository` (`GENERIC_PROFILE`, checkpoints
disabled) across two commits:

1. **Commit 1 (`reveal_ordinal=1`):** Registers every case's original hop triples as
   `OBSERVED` assertions, a derived `MULTI_HOP_ANSWER` assertion justified by
   `depends_on` edges to all original hops, and an independent `INDEPENDENT_CONTROL`
   assertion with no shared premises.
2. **Commit 2 (`reveal_ordinal=2`):** Transitions edited hops (and any downstream cascaded
   hops whose subject changed) to `SUPERSEDED`, adds the revised hop assertions, retires
   the old `MULTI_HOP_ANSWER`, and adds the revised post-edit conclusion.

Prefix truncation non-interference (`trunc_repo` with Commit 1 only vs full repo at
horizon 1) and `run_doctor` are verified on the first 100 cases per split.

## Separate split results

### `MQuAKE-T` (1,868 cases: 1,421 2-hop, 445 3-hop, 2 4-hop; all 1-edit)

| Comparator                | H1 exact    | H1 future leaks | H2 exact    | H2 stale unflagged | TMS recall  | Control false flags |
| ------------------------- | ----------: | --------------: | ----------: | -----------------: | ----------: | ------------------: |
| KVCS (`1f0f4a9`)          | 1,868/1,868 |               0 | 1,868/1,868 |                  0 | 1,868/1,868 |                   0 |
| Matched table + BFS       | 1,868/1,868 |               0 | 1,868/1,868 |                  0 | 1,868/1,868 |                   0 |
| No-dependency baseline    | 1,868/1,868 |               0 |           — |              1,868 |     0/1,868 |                   0 |
| Naive latest (no horizon) |     0/1,868 |           1,868 | 1,868/1,868 |                  0 |           — |                   — |

### `MQuAKE-CF-3k-v2` (3,000 cases: 1,135 2-hop, 1,136 3-hop, 729 4-hop; 1,073 1-edit, 1,046 2-edit, 568 3-edit, 313 4-edit)

| Comparator                | H1 exact    | H1 future leaks | H2 exact    | H2 stale unflagged | TMS recall  | Control false flags |
| ------------------------- | ----------: | --------------: | ----------: | -----------------: | ----------: | ------------------: |
| KVCS (`1f0f4a9`)          | 3,000/3,000 |               0 | 3,000/3,000 |                  0 | 3,000/3,000 |                   0 |
| Matched table + BFS       | 3,000/3,000 |               0 | 3,000/3,000 |                  0 | 3,000/3,000 |                   0 |
| No-dependency baseline    | 3,000/3,000 |               0 |           — |              3,000 |     0/3,000 |                   0 |
| Naive latest (no horizon) |     0/3,000 |           3,000 | 3,000/3,000 |                  0 |           — |                   — |

In both splits, the 100-case prefix audit passed (`prefix_truncation_parity: true`,
`doctor_ok: true`). As in the cost benchmark, KVCS and the matched SQLite table + BFS
control agree on 100% of answers and impact sets.

## Cost vs matched SQLite control

| Metric                               | `MQuAKE-T` (KVCS / table) | `MQuAKE-CF-3k-v2` (KVCS / table) |
| ------------------------------------ | ------------------------: | -------------------------------: |
| Ingest (s)                           | 0.9010 / 0.0915           | 1.9166 / 0.0936                  |
| Project / query H1 + H2 (s)          | 0.2724 / 0.0044           | 0.6686 / 0.0046                  |
| TMS / BFS impact across all cases (s)| 0.1027 / 0.0145           | 0.3322 / 0.0308                  |
| SQLite database size (bytes)         | 18,014,208 / 610,304      | 43,970,560 / 1,126,400           |

## Reproduce

From `references/public-benchmarks/`, verify `sha256sum --strict -c SHA256SUMS`. Then run
from `kvcs-bench/.worktrees/kvb-0001`:

```sh
export UV_NO_SYNC=1 PYTHONPATH="$PWD/src"
export UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
uv run --frozen python -m kvcs_bench mquake-replay \
  --data ../../../references/public-benchmarks/mquake \
  --json ../../../references/public-benchmarks/results/mquake-replay.json
```

`tests/test_mquake_replay.py` covers the full harness on synthetic fixtures in `tmp_path`
without touching `references/`.
