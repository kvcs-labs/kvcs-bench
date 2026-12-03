# Synthetic adversarial mystery-novel stress benchmark

This benchmark exercises the five narrative edge cases that motivated KVCS—identity twists,
epistemic scopes, multi-hop alibi retraction, mid-chapter anti-spoiler boundaries, and
quote-stripped publication export—on a single **100% synthetic** fixture
(`fixtures/synthetic/narrative-stress/corpus.json`, zero copyrighted text).

## Invariants tested

| Check                         | Result | Kernel invariant                                                   |
| ----------------------------- | ------ | ------------------------------------------------------------------ |
| `split_ch3_unified`           | Pass   | `SPLIT_ENTITY` does not rewrite Ch1–Ch3 history (K-4)              |
| `split_ch4_separated`         | Pass   | Ch4 splits `m2` + `ast:ch2_alibi` to `ent:twin_b` (K-2, K-3)       |
| `scope_isolated_and_cited`    | Pass   | Embedded diary scope isolated from main; `CITE_SCOPE` preserved    |
| `tms_3hop_exact`              | Pass   | Retracting Ch2 alibi flags 3/3 downstream deductions (`ded_1..3`)  |
| `tms_ctrl_untouched`          | Pass   | Independent Ch3 gardener clue excluded from impact set (K-8)       |
| `char_prefix_exact`           | Pass   | Ch6 `max_char_end` matches physically clipped repo (K-6)           |
| `doctor_with_blocks_ok`       | Pass   | Authoritative block text hashes verified by `run_doctor` (K-5)     |
| `publication_quotes_stripped` | Pass   | `export_state(publication=True)` removes all verbatim `quote` keys |
| `fail_closed_on_violation`    | Pass   | Corrupted doc reference blocks `export_state` via `doctor` (K-9)   |

KVCS (`1f0f4a9`) passed **9/9** checks. By contrast, a destructive-split graph leaks the
Ch4 twin split into Ch3 historical views; an ordinal-only store without `max_char_end`
and `justifications` leaks the Ch6 end-of-chapter confession at mid-chapter and misses
all 3/3 downstream deduction alerts; and naive latest retrieval fails both historical
and scope isolation.

## Reproduce

From `kvcs-bench/.worktrees/kvb-0001`:

```sh
export UV_NO_SYNC=1 PYTHONPATH="$PWD/src"
export UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
uv run --frozen python -m kvcs_bench narrative-stress \
  --fixture fixtures/synthetic/narrative-stress/corpus.json \
  --json reports/narrative-stress.json
```

`tests/test_narrative_stress.py` verifies all 9 assertions offline under `pytest`.
