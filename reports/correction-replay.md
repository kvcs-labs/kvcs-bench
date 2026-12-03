# Sequential correction replay

## Protocol

This offline pilot uses a synthetic calibration bound with three versions (8, 12, then
10 units), a revised downstream note, and later reuse of both old and current evidence.
The original cards, two bound corrections, one downstream revision, and five dependency
edges are disclosed at seven ordinals. No model, retrieval ranking, or network is used.
The fixture includes separate expected active assertion IDs and review sets at every
ordinal. These expectations are hand-authored, not independently human-annotated.

The two systems get the same cards, disclosure ordinals, replacements, and edges. KVCS
writes assertion and supersession operations and queries the projected state and TMS.
The comparison uses ordinary version records and an adjacency list; it can see the
same information and is explicitly horizon-aware. Both are evaluated on the same
normalized view: assertion status, disclosure ordinal, evidence span/hash, supersession
evidence, reachable IDs, traversed edges, and one deterministic shortest evidence path
per active review item. Historical impact includes superseded dependents; the active
review lists exclude them, but their edges can still lead to an active dependent.

For each query, a separate KVCS database is built from only the disclosed cards,
edges, and corrections. The full-ledger view at that horizon must match this physical
prefix after normalization. Comparison excludes generated commit IDs and timestamps.
Gold checks independently compare the active assertion IDs and review sets, so equal
outputs alone do not pass the benchmark. Evidence offsets and hashes refer to synthetic
fixture cards; the report contains no card text.

## Results

| Check                                                     | Passed |
| --------------------------------------------------------- | -----: |
| KVCS matches hand-authored expectations                   |    7/7 |
| Version-table baseline matches hand-authored expectations |    7/7 |
| Full KVCS history matches the physical prefix             |    7/7 |
| Normalized baseline and KVCS views agree                  |    7/7 |

- At ordinal 4, the first correction flags the first review note and the survey rollup.
- At ordinal 5, the old note is superseded and no longer needs review, but the rollup still
  does. Its evidence path remains `bound-v1 -> note-v1 -> rollup`.
- At ordinal 6, the second correction flags the revised note. The later appendix is absent
  until ordinal 7, when its use of the now-superseded first correction also needs review.
  The separate analysis that uses the latest bound is not flagged for that correction.

This is a semantic regression, not a speed or accuracy win over an equally informed
baseline. It tests a single linear synthetic history at ordinal granularity, not branches,
character cutoffs, valid-time queries, automatic edge extraction, real successive
corrections, or measured authoring and maintenance costs. Building physical prefixes
repeats the ingestion and doctor checks; this verification harness is not a throughput
measurement or a production query design.

## Reproduce

```sh
uv run --frozen python -m kvcs_bench correction-replay \
  --fixture fixtures/paper-corrections/sequential-replay.json \
  --json reports/correction-replay-sequential.json
```

See the [Figure 5C protocol](paper-corrections.md) for the worktree environment. A gold
or parity mismatch returns a nonzero exit status while retaining the diagnostic report.
