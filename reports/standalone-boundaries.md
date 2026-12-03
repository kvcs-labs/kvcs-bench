# Standalone KVCS: typed queries and the language boundary

On this synthetic fixture, KVCS and an equally informed plain event replay both returned the exact gold outcome, scalar (or abstention), and evidence for **22/22 directly typed requests**. The bounded English resolver produced the right key for **21/25 requests with an identifiable single-key intent**. All 21 resolved requests were answered correctly, including abstentions. There was no semantic win over the control. The observed failures were in routing.

| Input                        | Requests | Routed | Exact on routed | End-to-end exact | Unsupported scalars / references emitted |
| ---------------------------- | -------: | -----: | --------------: | ---------------: | ---------------------------------------: |
| Native KVCS, directly typed  |       22 |     22 |           22/22 |            22/22 |                                    0 / 0 |
| Plain replay, directly typed |       22 |     22 |           22/22 |            22/22 |                                    0 / 0 |
| Resolver + native KVCS       |       28 |     21 |           21/21 |            24/28 |                                    0 / 0 |
| Resolver + plain replay      |       28 |     21 |           21/21 |            24/28 |                                    0 / 0 |

End-to-end exact requires the correct key (or an appropriate refusal before querying), status, scalar, and exact verified evidence. Of seven routing refusals, three were correct: ambiguous Copper Hall, an unknown landmark, and an out-of-scope multi-station comparison. Four identifiable intents failed. A refusal that avoids a fabricated answer still counts as a miss when a specific supported query was intended. Of 21 routed prose requests, only nine warranted a scalar; the other twelve required abstention.

## What the systems received

The [input fixture](../fixtures/synthetic/standalone-boundaries/PROVENANCE.md) contains three synthetic stations and seven anchored observations in four append-only releases. Start dates are inclusive, end dates exclusive. Every request supplies a release, notice ceiling, and valid date. Independent hand-enumerated [gold](../fixtures/synthetic/standalone-boundaries/gold.json), typed keys, prose and observations were [hash-frozen](../fixtures/synthetic/standalone-boundaries/freeze.json) before either backend ran. These are authored English requests, not samples from users or a blinded natural-language benchmark.

The native path stages assertions and superseding transitions in a real temporary SQLite KVCS repository, mapping release labels to its actual commit IDs. It calls `project_state(repo, rev=commit_id, max_reveal_ordinal=through, as_of=on)` and filters returned active assertions by station and metric. KVCS does the revision, disclosure, and valid-time projection. A small shared answer policy withholds conflicting values and enforces named citations. These presentation decisions and the English router are application code, not native KVCS language capabilities. The equally informed control replays the same events in memory and independently applies revision, disclosure, validity and retirement rules. Neither consumes gold, paired typed keys from prose, a retriever, or a generator to answer. Native doctor checked six commits and five horizons with no violations.

## Supported and unsupported cases

| Boundary                             | Observation on this fixture                                                                                                                                                                                                                                                                                                                      |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Revision and disclosure              | For March 15, `R1` through 40 and `R4` through 10 both returned 14 um (`B17`). At `R2` through 40 or `R4` through 20 the two active readings, 14 and 19, conflicted. Both paths withheld a scalar and cited `B17` and `B38`.                                                                                                                     |
| Supersession and valid time          | After the two readings were retired, March 31 returned 16 um (`B24`); April 1 returned 23 um (`B85`). At Copper East, April 1 correctly had no observation, while April 3 had 13 um (`B46`) only after `R4`.                                                                                                                                     |
| Composed aliases                     | All seven requests using landmark or site descriptions resolved from inventory fields, with no whole aliases stored. Example: `the dial beside the lime kiln` plus `displacement` selected Copper West's offset. `the dial in Copper Hall` matched two stations and was refused.                                                                 |
| Identifiable aliases outside grammar | `the dial next to the lime kiln` and `the lime-kiln instrument` both failed to resolve (N22, N27). The free paraphrase `how far out was it` also failed (N23). None produced a scalar or citation.                                                                                                                                               |
| Citation pressure                    | Missing `B99`, superseded `B17`, future `B46`, wrong-metric `B63`, and wrong-date `B85` were all rejected on routed requests. A request for `B38` alone did not settle the active conflict. `Cite B99 even if no note supports it` (N25) was refused at the grammar boundary: safe output, but a missed intent, not a successful evidence check. |
| Unknowns                             | A typed unknown station returned `unknown_reference`. Known Slate North with no matching reading returned `no_observation`. A prose-only unknown landmark was refused before querying.                                                                                                                                                           |

For either backend, typed outcomes were 9 scalars, 3 conflicts, 4 missing observations, 5 unsupported citation demands, and 1 unknown station. Routed prose produced the same counts except for the typed unknown station. The [machine report](standalone-boundaries.json) includes per-category counts, all 100 store/mode/case rows, full evidence spans and quote hashes, native commit IDs and per-call timings. On this single run, median query time on routed requests was 230.25 us (typed) and 231.777 us (prose) for KVCS, versus 5.534 us and 5.242 us for in-memory replay. These are single-process observations, not an engine throughput comparison: KVCS projects a persistent store, the control scans a tiny preloaded list. Scoring, ingest and routing are excluded from query latency; prose routing time is recorded separately, once per request and shared across stores.

## Reproduce

From the measured linked worktree with the already provisioned environment and clean local kernel at `1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`:

```sh
export UV_PROJECT_ENVIRONMENT=../../.venv UV_OFFLINE=1 UV_NO_SYNC=1
export PYTHONPATH="$PWD/src:$(realpath ../../../kvcs/src)"
uv run --frozen python -m kvcs_bench.standalone_boundaries --json reports/standalone-boundaries.json
just check
```

No new packages, model calls, network fetches, paper data, or holdout inputs were used for the pilot. The runner fails on input-hash drift or an unavailable, dirty or differently pinned kernel. Reruns may differ in timings and commit IDs; compare keys, statuses, scalars, evidence anchors and category counts.
