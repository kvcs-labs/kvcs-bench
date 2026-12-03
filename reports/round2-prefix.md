# Character-boundary replay inside one bulletin

In the original synthetic field bulletin, four entries share one disclosure ordinal.
A baseline that can see the entire ordinal returns the final state too early. The
fixture fixes nine character boundaries: the empty prefix, then immediately before and
at the end of each entry. A completed correction retires the first reading; the
independent second-station measurement remains a separate assertion. Source anchors,
including hashes, are verified against a single common text block in each ledger.

| Read method                                                          | Exact active and retired ID sets |
| -------------------------------------------------------------------- | -------------------------------: |
| KVCS projection with character cutoff                                |                              9/9 |
| Physical KVCS repository holding only complete entries in the prefix |                              9/9 |
| Ordinary table filtered by end offset                                |                              9/9 |
| Entire ordinal, no character cutoff                                  |                              1/9 |

`compute_tms_impact_set` accepts a disclosure ordinal, but not this character cutoff.
Using it unchanged would return downstream assertion B before its span completes in
four views (including two before the premise has been fully disclosed). This is a
scope difference, not a failure against the API's actual ordinal-only contract.
Do not expose its unfiltered results as character-safe impact evidence. The test covers
specific assertion/status and impact ID outputs in a single block; it does not certify
all exported fields, multiple blocks, or different revisions against information leaks.

The [nine queries and gold](../fixtures/synthetic/round2-prefix/bulletin.json) and
[per-boundary results](round2-prefix.json) are recorded. No answer model runs here.

```sh
uv run --frozen python -m kvcs_bench.round2_prefix \
  --fixture fixtures/synthetic/round2-prefix/bulletin.json --json "$NEW_REPORT"
```
