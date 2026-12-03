# Round 2: cost of a verified correction answer

The indexed version table and the pinned KVCS kernel agreed with independent gold on **3,680/3,680 answers**. On the 2,048-assertion diamond graph with fanout 12, appending a late dependency took a median **7.68 ms for the table and 8.36 ms for KVCS**. Reading the first complete, provenance-bearing answer brought the respective totals to **9.76 and 27.91 ms**. The update alone understates the cost of serving this query.

## Across corpora

Each timing cell is **table / KVCS**, in milliseconds. Ready means initialization, all durable load batches, and the first transitive answer. The last two timing columns concern the late edge. Gold edges count the edges returned by that query, not every edge in the database.

| Initial assertions | Shape   | Fanout | Gold edges |   Ready, median | Update to answer, median | Warm query, median | Closed database bytes, table / KVCS |
| -----------------: | :------ | -----: | ---------: | --------------: | -----------------------: | -----------------: | ----------------------------------: |
|                256 | Tree    |      4 |         21 |  68.38 / 184.96 |             8.00 / 13.13 |        0.26 / 4.87 |                   204,800 / 425,984 |
|                256 | Diamond |      4 |         37 |  80.94 / 222.74 |             7.83 / 12.47 |        0.39 / 4.95 |                   245,760 / 466,944 |
|                256 | Tree    |     12 |        157 |  80.71 / 187.18 |             9.56 / 20.69 |       1.89 / 12.26 |                   204,800 / 434,176 |
|                256 | Diamond |     12 |        301 |  85.45 / 195.10 |            10.13 / 21.88 |       1.89 / 15.49 |                   262,144 / 479,232 |
|              2,048 | Tree    |      4 |         21 | 336.99 / 647.50 |             7.86 / 26.23 |       0.21 / 17.23 |               1,216,512 / 2,052,096 |
|              2,048 | Diamond |      4 |         37 | 346.92 / 631.62 |             8.01 / 25.96 |       0.37 / 16.85 |               1,581,056 / 2,355,200 |
|              2,048 | Tree    |     12 |        157 | 328.73 / 654.77 |             8.84 / 30.62 |       1.50 / 25.64 |               1,241,088 / 2,068,480 |
|              2,048 | Diamond |     12 |        301 | 347.63 / 698.55 |             9.76 / 27.91 |       1.92 / 18.93 |               1,675,264 / 2,437,120 |

Increasing the diamond corpus from 256 to 2,048 assertions at fanout 4 kept the answer fixed at 22 nodes and 37 edges. Warm query medians were 0.39 and 0.37 ms on the table, versus 4.95 and 16.85 ms on KVCS. These are measured local costs for the stated interfaces and query, not scaling curves or a comparison with Microsoft GraphRAG.

## Where the time went

The following tables use the 2,048-assertion, fanout-12 diamond case (3,906 stored edges). Each cell is **median / p95**, milliseconds; totals are summarized per observation, not computed by adding independently summarized columns.

| Phase                                      |           Table |            KVCS |
| :----------------------------------------- | --------------: | --------------: |
| Initialize an empty database               |   37.71 / 42.41 | 119.10 / 129.26 |
| Load 32 batches, excluding init and read   | 309.60 / 319.11 | 551.61 / 575.59 |
| First query after load                     |     2.18 / 3.00 |   24.29 / 27.85 |
| Initialization to first usable answer      | 347.63 / 361.96 | 698.55 / 706.42 |
| Correct root: append only                  |     7.57 / 7.65 |     8.63 / 9.38 |
| Correct root: append and first answer      |    9.66 / 10.95 |   34.62 / 36.12 |
| Retract dependent: append only             |     7.51 / 7.92 |     8.20 / 8.48 |
| Retract dependent: append and first answer |    9.65 / 10.10 |   27.79 / 35.91 |
| Late edge: append only                     |     7.68 / 7.84 |     8.36 / 8.96 |
| Late edge: first query after append        |     2.08 / 2.95 |   19.77 / 27.65 |
| Late edge: append and first answer         |    9.76 / 10.79 |   27.91 / 35.90 |
| SQLite WAL truncate checkpoint             |    9.09 / 10.23 |     6.74 / 9.75 |

The table maintains its version and adjacency indexes inside the seal transaction and needs no offline rebuild. KVCS maintains its ledger and justification index at seal and, by default, materializes compressed state every tenth commit. The 32-batch load hit native checkpoints at 10, 20 and 30. Those 15 checkpoint-bearing seals had median/p95 of 34.54/54.90 ms versus 7.45/13.42 ms for 145 ordinary seals. These are inclusive seal costs, not isolated checkpoint construction times. None of the three subsequent updates triggered a kernel checkpoint. KVCS still projected state at read time: median 11.06 ms of the 19.77 ms first late-edge query, and median 10.66 ms of the 18.93 ms warm query.

| Query after final append           |  Table cold |     KVCS cold |  Table warm |     KVCS warm |
| :--------------------------------- | ----------: | ------------: | ----------: | ------------: |
| Historical, pre-correction         | 2.06 / 3.13 | 18.69 / 26.56 | 1.93 / 2.97 | 19.02 / 27.92 |
| Corrected, before retraction       | 2.22 / 3.00 | 19.59 / 27.56 | 1.89 / 2.88 | 19.14 / 29.52 |
| After retraction, before late edge | 2.86 / 2.98 | 19.13 / 28.01 | 1.93 / 2.79 | 18.75 / 27.99 |
| Late edge, transitive              | 2.11 / 3.70 | 19.20 / 27.68 | 1.92 / 3.19 | 18.93 / 27.80 |
| Late edge, direct only             | 0.26 / 0.47 | 18.53 / 26.92 | 0.13 / 0.27 | 18.57 / 26.65 |
| Retracted premise as root          | 0.42 / 0.65 | 12.67 / 18.59 | 0.24 / 0.42 | 12.05 / 19.95 |
| Unrelated replacement, no edges    | 0.15 / 0.20 | 11.42 / 17.38 | 0.03 / 0.04 | 11.54 / 17.70 |

Cold means first query on a fresh SQLite connection, after closing and checkpointing the writer. It excludes opening the connection; the late-edge connection open itself was 0.27/0.38 ms (table) and 0.43/0.60 ms (KVCS). OS caches were not flushed. Warm means five repetitions on that connection, with no application-level answer cache. The table uses a direct index lookup or recursive SQL closure; KVCS uses public `project_state` and `compute_tms_impact_set`. For direct-only answers the latter traverses the closure before the adapter filters to one hop. Neither method receives precomputed answers. This measures the cost of those choices, not a lower bound on either representation.

## Storage and durability

Both stores used SQLite WAL, `synchronous=FULL`, 4,096-byte pages, a 1,000-page WAL autocheckpoint, and identical input batches. Both durably stage a batch, then read and seal it in a second transaction. Stage includes serialization in both stores plus native validation and operation ID assignment in KVCS. Seal includes durable index updates; KVCS also records its commit, manifest and refs. Native schema creation and kernel checkpoint transactions were allowed to differ and their cost was included. SQLite and filesystem synchronization were requested through the same settings; hardware flush counts were not instrumented.

Median logical file lengths in bytes, same diamond case. Live means after updates and first answers, before explicit truncation. These are point-in-time lengths, not peak space, physical blocks, compressed size or bytes written.

| Point                 | Store |        DB |       WAL |    SHM |     Total |
| :-------------------- | :---- | --------: | --------: | -----: | --------: |
| Live                  | Table | 1,122,304 | 4,309,552 | 32,768 | 5,464,624 |
| Live                  | KVCS  | 1,765,376 | 4,194,192 | 32,768 | 5,992,336 |
| After SQLite truncate | Table | 1,675,264 |         0 | 32,768 | 1,708,032 |
| After SQLite truncate | KVCS  | 2,437,120 |         0 | 32,768 | 2,469,888 |
| Writer closed         | Table | 1,675,264 |         0 |      0 | 1,675,264 |
| Writer closed         | KVCS  | 2,437,120 |         0 |      0 | 2,437,120 |

## Workload and gold

- Synthetic assertions arrive in topological order, 64 per load batch. Each full component contains one root, `f` parents and `f²` leaves. Tree leaves have one parent; diamond leaves have two adjacent parents, wrapping at the end. Components repeat until the requested size; the last assertion starts isolated. A seeded permutation (`42017`) assigns opaque IDs. Sizes and topology are crossed so corpus size and local fanout can change independently.
- Three subsequent batches (one commit each) add a replacement and supersede the original root; retract one first-level dependent; then disclose a root-to-previously-isolated-leaf edge through a `CORROBORATED` transition on that leaf. Both endpoints already existed. The leaf is terminal: this does not test a late transition that introduces a whole new subtree. Historical dependents remain discoverable after retraction; a retracted answer is labeled as such. The query does not infer truth or discover citations from prose.
- The public KVCS API and table receive the same typed operations, payloads, references and source anchors, never the oracle output. One branch, linear commits and explicit ordinal horizons only. The query returns the root plus all reachable assertions (or one hop), status at the horizon, creation and most recent change evidence, and every qualifying edge with its disclosure ordinal, relation and evidence. It excludes engine-generated commit/operation IDs, manifests, unqueried payload fields and branch DAGs. Each anchor includes document, block, character range and SHA-256 of the synthetic text `Synthetic evidence: {block_id}.` No raw external text is needed.
- Independent gold replays the prefix in Python, then repeatedly scans visible edges until the reachable set stops growing. Tests also hand-enumerate an eight-node fixture, including a late edge with an independently specified hash. Post-load and post-update online answers must match; after closing and reopening, every cold and warm answer must still match. An import error, dirty/wrong kernel, rejection, durability-setting discrepancy, incomplete SQLite checkpoint or answer mismatch fails the run. Source generation, independent gold and validation are outside timers; materializing normalized result objects is inside. No transport or JSON response serialization is timed.
- The [machine-readable report](round2-cost.json) includes per-case input hashes, explicit gold, raw observations, store order, kernel checkpoints, SQLite settings and median/nearest-rank p95 for all phases and queries. In `gold.queries`, `nodes` and `edges` index the corresponding `gold.catalog` rows; expand non-null anchor keys via `gold.anchors`. Node rows are `[id, creation_horizon, creation_anchor, status, last_change_horizon, last_change_anchor]`; edges are `[source, target, relation, disclosure_horizon, disclosure_anchor]`. `answer_sha256` hashes the sorted-key compact JSON of the expanded answer. IDs, ordinals and anchors can be checked against the seeded generator without using either store.

## Reproduce

From the benchmark checkout, use a provisioned Python 3.14 environment exposing this benchmark and the **clean original** `kvcs-core` checkout at `1f0f4a9691f43a0aa6c115a8c80d992ca39119ec`. The runner checks the actual imported source and Git state. No kernel repair or package install was used. On the measured linked worktree:

```sh
export UV_PROJECT_ENVIRONMENT="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.venv"
export UV_NO_SYNC=1 UV_OFFLINE=1 PYTHONPATH="$PWD/src" PYTHONHASHSEED=0 CUDA_VISIBLE_DEVICES=''
taskset -c 6 uv run --frozen python -m kvcs_bench.round2_cost \
  --sizes 256 2048 --fanouts 4 12 --shapes tree diamond --batch 64 \
  --seed 42017 --trials 5 --warm 5 --scratch /tmp/opencode --json reports/round2-cost.json
uv run --frozen pytest -q tests/test_round2_cost.py
```

Use an existing disk-backed scratch directory and an allowed CPU on another host. Each of eight cases rebuilt five fresh database pairs, alternating which store ran first. Both saw the same seeded query permutation per trial. Each store in each trial answered 4 online queries plus 7 reopened queries (1 cold + 5 warm each). Build, update and cold distributions have 5 samples per case/store; their nearest-rank p95 is the sample maximum. Warm percentiles pool 25 measurements; they are not 25 independent builds. Per-batch seal distributions pool load batches. No empirical tail or complexity claim is implied beyond those samples.

Measured December 1, 2026 UTC: Linux 6.18.65, Intel Core i7-14650HX, one logical CPU (6 of 24), Python 3.14.10, SQLite 3.54.0, Btrfs with Zstandard compression on SSD. Single-process CPU-only execution, with no GPU or network calls. Other host work, including concurrent GPU benchmarking, was not excluded; CPU pinning does not isolate I/O, thermals or OS caches. One-minute host load rose from 3.67 to 6.71. These timings describe this machine and run.
