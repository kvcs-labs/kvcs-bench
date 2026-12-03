# BEAR-B Daily replay

Pinned Python KVCS matched the independent snapshot baseline and all comparable official
answers for **26 of 62 official lookup patterns** across **all 89 mirrored daily snapshots**.
This is a bounded history-replay correctness test, not a full BEAR score or an RDF archive
performance comparison. KVCS was run from a clean checkout at
`1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`, with checkpoints disabled for ingestion and projection.

## Workload

Inputs are the official [BEAR-B Daily](https://aic.ai.wu.ac.at/qadlod/bear.html)
independent-copy N-Triples archive, query lists, and six answer archives from the local
mirror. All nine input files passed the mirror's `SHA256SUMS` check. The replay scans
3,460,896 non-comment records and retains the union of complete IRI-only query matches:
3,121 distinct triples and 207,307 triple-version rows, with no duplicate selected rows.
It does not sample subjects or answers inside those patterns.

- `p` (subject and object bindings): official patterns 2, 13, 14, 32, 33, 36, 37, 38,
  40, 42, 43, 44 and 48 (13 of 49).
- `po` (subject bindings): all 13 official patterns.

Patterns were selected after inspecting the locally released formats, to admit complete
IRI-only queries that can be compared lexically without converting RDF literals to the
release's display strings. This is not a blinded or representative pattern sample. It
does not score the other 36 `p` queries, joins, hourly or instant variants. The restricted
parser does not apply RDF entailment or general N-Triples term normalization.

The independent baseline retains each filtered snapshot as an immutable set; it does
not ingest the KVCS deltas or consult the official answers. KVCS receives the same
filtered inputs as one append-only commit per snapshot, using 3,740 assertion additions
(619 reappearances) and 1,238 retraction transitions. Additions carry a source member
digest and line span/hash; retractions cite the complete current snapshot span/hash as
evidence of absence in that snapshot, not evidence that the underlying fact is false.
The adapter treats only projected `OBSERVED` assertions as active RDF triples. Both
systems use the same binding filter and set arithmetic after materialization. Deltas and
version enumeration are computed by the adapter, not by a native KVCS RDF query engine.

## Exact-set results

| Comparison                                                                               |         `p` |        `po` |
| ---------------------------------------------------------------------------------------- | ----------: | ----------: |
| Materialization: KVCS vs snapshot and vs official (each)                                 | 1,157/1,157 | 1,157/1,157 |
| Materialization: snapshot vs official                                                    | 1,157/1,157 | 1,157/1,157 |
| Adjacent signed delta: KVCS vs snapshot                                                  | 1,144/1,144 | 1,144/1,144 |
| Released jump delta: KVCS vs snapshot and vs official (each)                             |     221/221 |     221/221 |
| Released jump delta: snapshot vs official                                                |     221/221 |     221/221 |
| Full binding-to-version map on present versions: KVCS vs snapshot and vs official (each) |       13/13 |       13/13 |
| Full binding-to-version map on present versions: snapshot vs official                    |       13/13 |       13/13 |

Materialization is scored once per pattern per version, a delta once per pattern per
endpoint pair (both additions and deletions must match), and version enumeration once per
pattern (every binding and version must match). HEAD with each of 89 reveal cutoffs
returned the exact filtered triple set. Each of 89 historical revisions with the final
cutoff also returned its own exact set. HEAD at cutoff zero exposed no triples.

**Version alignment and limits.** Snapshot members `000001` through `000089` map to
official zero-based versions 0 through 88 and KVCS reveal ordinals 1 through 89. Mapping
the archive member numbers directly to official labels instead matches only 919/1,157
`p` and 1,119/1,157 `po` materializations. The official delta files compare the named
endpoint to version **0**, not to the previous endpoint. This interpretation agrees with
234/234 official delta versus official materialization checks in each family, including
the final jump to version 89. The archive has no `000090` member; official version 89 and
jump `0 -> 89` are not scored against either system. Official materialization and version
files contain identical parsed rows for these patterns, so their agreement is not an
independent second gold check. No discrepancies were found within the scored scope.

## Local timings

Single run with Python 3.14.10 on an Intel Core i7-14650HX. Times are wall-clock seconds;
there were no repeated trials or controlled cold-cache measurements.

| Phase                                                                 | Snapshot table (s) |       KVCS (s) |
| --------------------------------------------------------------------- | -----------------: | -------------: |
| Shared archive scan and filtering                                     |     2.507 (shared) | 2.507 (shared) |
| Prepare in-memory snapshot tuple / initialize repo and append commits |             <0.001 |          1.248 |
| Batch materialize 89 versions for 26 patterns                         |              0.581 |          3.650 |
| Batch deltas and version maps from materialized answers               |              0.078 |          0.069 |

The snapshot baseline's sets are already constructed by the shared input scan; the
snapshot preparation number only measures putting references to those sets in a tuple.
KVCS materializes one fresh kernel projection per cutoff and shares it across the 26
patterns. These phases do not include the separate revision audit or official-answer
scoring. This is an in-memory table versus an append-only SQLite repository, not a
like-for-like storage benchmark or a standalone per-operation latency comparison.

The shared scan is linear in archive bytes and retains one decompressed member at a
time plus all selected triple-version rows. Each system's binding filter scans the
retained or projected triples once per pattern per version. Without checkpoints, KVCS
also replays the operation prefix at each cutoff; the total projection work grows with
the sum of those prefix lengths (quadratic in the number of snapshots at a steady change
rate).

## Reproduce locally

From the local `references/public-benchmarks/` directory, verify the acquired inputs with
`sha256sum --strict -c SHA256SUMS`. Then run from the benchmark worktree using the preexisting
shared `uv` environment:

```bash
PYTHONPATH=src uv run --offline --frozen --no-sync --project ../.. \
  python -m kvcs_bench.bear_replay \
  --data ../../../references/public-benchmarks/bear-b-daily \
  --output ../../../references/public-benchmarks/results/bear-replay.json
```

The local output contains aggregate counts, timings, and pattern/version IDs for
mismatches, with no raw RDF or binding values. The test module makes synthetic archives
and does not require the local mirror. On a second run, all result fields other than wall-clock
timings reproduced byte-for-byte after canonical JSON serialization. No benchmark inputs are
included in Git.
