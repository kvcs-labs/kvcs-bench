# Forked correction replay

Default KVCS projection matched **56 of 60** hand-frozen answers. An independent version
table matched **60 of 60**. Four queries expose **one checkpoint-dependent withdrawal
discrepancy**, not four independent defects. Replaying the same KVCS database with
`use_checkpoints=False` matched all 60. The kernel under test was
`1f0f4a9691f43a0aa6c115a8c80d992ca39119ec` (clean checkout).

## What changes the answer?

The [synthetic fixture](../fixtures/paper-corrections/branch-retroactive.json) contains
five named commits. A base publication at ordinal 10 forks into two actual KVCS refs. At
20 each branch appends its own version-pinned citation. At 40 main appends an erratum
superseding the published original with a lower-authority revision, effective February 1;
the audit sibling instead withdraws the original without a replacement. Both actions are
disclosed June 10. Withdrawal has no valid-time interval: once disclosed on its branch,
the version is withdrawn at every valid date. A base checkpoint is requested explicitly.

The matrix crosses **five revisions × three disclosure ordinals × four valid dates**.
The query inputs are independent: a high ordinal cannot expose a descendant at an old
revision; a late revision does not bypass a low ordinal. Dates include both boundaries
of the citations' half-open validity intervals. Gold is a fixture lookup, frozen by hand
before execution. Neither store reads that lookup. All 60 results, including mismatches,
are in [the JSON report](branch-replay.json); view labels resolve through its `views` map.

| At valid date February 1                     | Horizon | Selected     | Visible citations needing review |
| -------------------------------------------- | ------: | ------------ | -------------------------------- |
| Main erratum tip, before disclosure          |      20 | original     | none                             |
| Same tip and date, after disclosure          |      40 | revised      | main-note                        |
| Earlier main revision (`submitted`)          |      40 | original     | none                             |
| Audit revision before withdrawal (`audited`) |      40 | original     | none                             |
| Audit withdrawal tip, gold and version table |      40 | none         | audit-note                       |
| Same query, default KVCS                     |      40 | **original** | **none**                         |

On the main erratum tip at horizon 40, moving the date back to January 31 restores the
original. On April 1 the main note is no longer valid; the still-valid erratum note cites
the revision and needs no review. Neither sibling's citations appear in the other
sibling's projection. Old citations remain pinned to the original even after an erratum.

## Discrepancy and API boundary

The four failures are confined to `withdrawn`, ordinal 40, on January 31, February 1,
March 1 and April 1, 2020. Default projection simultaneously selects `original` and lists
it as withdrawn. On February 1 this also causes the benchmark to miss `audit-note`.
The identical revision, horizon and date without checkpoint restoration yield no selected
version. The runner records both outputs and returns status 1; the tests assert the
observed signature and exercise the intended semantics as four strict expected failures.

`project_state(rev=..., max_reveal_ordinal=..., as_of=...)` selects the document and
visible assertions. The benchmark then flags visible citations whose pinned version differs
from the selection (including no selection). This rule is implemented in each adapter;
it is **not** native TMS reassessment, nor a claim that a flagged citation is invalid.

`compute_tms_impact_set` was called independently on the original **document version**.
It accepts the ordinal, not a revision or valid date. Its output matched the unfiltered
version-table citation scan and frozen gold at all three horizons: no citations at 10;
both `audit-note` and `main-note` at 20 and 40. This is the correct repository-wide
answer to that API call. It cannot serve as branch- or valid-date-specific impact.

## Representation and cost

Both stores receive the same synthetic sources, revision parents, ordinals, version IDs,
validity bounds, citations, supersession and withdrawal. KVCS persists typed operations,
immutable branch history, per-operation evidence spans and hashes, and version-targeted
justifications. The control retains the input rows and their source strings grouped by
revision; their row position identifies the same source block. Its own parent walk,
date filters, supersession/withdrawal sets and authority ordering produce its answers.
It uses no KVCS output or projection helper. It does not implement merges, checkpoints,
general transitive impact, or KVCS's validation and audit machinery. This benchmark
compares selected answers, not serialized store equivalence or extraction accuracy.

For a single-parent lineage of `A` commits and `R` visible-ordinal rows on that path,
the table scans `O(A + R)` inputs per query, with `O(R)` working space; sorting the `K`
reported withdrawal/review IDs adds up to `O(K log K)` time. The table retains all rows,
linear in input size. Its separate ordinal-only citation query scans all repository rows.
In this kernel revision, projection walks the ancestor DAG, orders ancestors, scans
visible operations for supersessions, then replays applicable operations. Checkpoints
can shorten replay but still require the ancestor and supersession passes. Normalizing
the projected answer scans visible assertions and retractions and sorts reported IDs.
The benchmark builds one repository, issues 120 native projections (60 per mode),
60 table projections and three ordinal-only queries per store. No timing or authoring,
maintenance or storage superiority is inferred from these results.

## Reproduce

Run from the benchmark worktree with its dependencies provisioned:

```sh
uv run --frozen python -m kvcs_bench.branch_replay --json reports/branch-replay.json
```

The known discrepancy intentionally produces exit code 1 after writing the JSON. For a
nested worktree using the main checkout's environment, set `PYTHONPATH="$PWD/src"`,
`UV_NO_SYNC=1`, and `UV_PROJECT_ENVIRONMENT` to that checkout's existing `.venv`.
`just check` runs the repository gates, including the strict expected-failure tests.

## Isolated repair verification

Kernel worktree `KVS-0001` repairs checkpoint restoration: the version index and the
version history again refer to the same mutable record, so a later withdrawal reaches
document selection. Its kernel gate passed 34 tests. With the **same fixture, oracle,
and runner**, default KVCS, checkpoint-disabled KVCS, and the version table each matched
60/60. See the [fixed-kernel result](branch-replay-fixed.json). The original failure
above still reproduces on the original checkout; the repair is not merged. To verify
the repair, prepend the repair worktree's `src` to `PYTHONPATH` and use a separate output
file. This change does not extend the ordinal-only TMS API.
