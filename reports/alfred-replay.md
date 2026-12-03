# ALFRED GDPC1 bitemporal vintage replay

Pinned Python KVCS (`1f0f4a9`) matched an independent bitemporal SQLite control table,
physically truncated prefix repositories, and checkpointed projections on **15 of 15**
`(disclosure_cutoff, as_of)` grid cells across all three pinned ALFRED `GDPC1` vintages,
with **zero** future-vintage leaks and a clean `doctor` audit.

This is a small three-vintage bitemporal smoke benchmark verifying disclosure-horizon and
valid-time composition (K-6, K-7, K-11, K-12, K-14), not a large-scale macroeconomic study
or a claim of accuracy advantage over an equivalent relational bitemporal table.

## Workload and model

Inputs are the three pinned official [ALFRED GDPC1](https://alfred.stlouisfed.org/)
CSV vintages (`2024-04-25.csv`, `2024-05-30.csv`, `2024-06-27.csv`), each reporting one
observation dated `2024-01-01`: `22768.866`, `22749.846`, and `22758.752`, respectively.
Each CSV passes `references/public-benchmarks/SHA256SUMS`.

- **KVCS ledger (`GENERIC_PROFILE`):** One commit per vintage at `reveal_ordinal = YYYYMMDD`,
  executing `REGISTER_DOCUMENT` (`doc_id="alfred:GDPC1"`, `effective_from="2024-01-01"`),
  `SUPERSEDE_DOCUMENT` from the prior vintage, `TRANSITION_ASSERTION` (`SUPERSEDED`) for
  the prior observation assertion, and `ADD_ASSERTION` (`OBSERVED`,
  `effective_from="2024-01-01"`) anchored to the CSV line span and SHA-256 digest.
- **Control table:** An indexed SQLite table `alfred_vintages(series, vintage_date,
  reveal_ordinal, obs_date, value, quote_sha256)` queried by
  `reveal_ordinal <= cutoff AND obs_date <= as_of ORDER BY reveal_ordinal DESC LIMIT 1`.
- **Query grid:** 5 disclosure cutoffs (`20240424`, `20240425`, `20240530`, `20240627`,
  `20240628`) crossed with 3 valid-time `as_of` dates (`2023-12-31`, `2024-01-01`,
  `2024-01-02`), yielding 15 `(cutoff, as_of)` pairs.

## Grid results and latency

| Metric                                             | Value               |
| -------------------------------------------------- | ------------------- |
| Grid parity (KVCS uncached vs bitemporal table)    | 15/15               |
| Prefix non-interference (KVCS vs truncated repos)  | 15/15               |
| Checkpoint parity (KVCS cached vs uncached)        | 15/15               |
| Future-vintage leaks                               | 0                   |
| Kernel `run_doctor` status                         | `ok` (0 violations) |
| KVCS ingest / table ingest (ms)                    | 194.142 / 28.259    |
| KVCS grid batch / table grid batch median (ms, 25x)| 1.960 / 0.102       |
| SQLite file size: KVCS vs bitemporal table (bytes) | 180,224 / 12,288    |

At every `cutoff`, `as_of=2023-12-31` returns `(None, None)` because the observation is not
yet effective; at `cutoff=20240424`, all `as_of` dates return `(None, None)` because no
vintage has been disclosed yet (`as_of` never bypasses the disclosure horizon). As
expected for a full event-sourced DAG with manifest hashing and checkpoints, KVCS uses
more storage and wall-clock time on this tiny three-vintage history than a dedicated
three-row SQLite table.

## Reproduce

From `references/public-benchmarks/`, verify `sha256sum --strict -c SHA256SUMS`. Then run
from `kvcs-bench/.worktrees/kvb-0001`:

```sh
export UV_NO_SYNC=1 PYTHONPATH="$PWD/src"
export UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
uv run --frozen python -m kvcs_bench alfred-replay \
  --data ../../../references/public-benchmarks/alfred-gdpc1 \
  --json ../../../references/public-benchmarks/results/alfred-replay.json
```

The unit test suite `tests/test_alfred_replay.py` exercises the same replay harness on
purely synthetic CSV fixtures in `tmp_path` without touching `references/`.
