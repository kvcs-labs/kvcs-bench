# Correction edges under single and combined faults

On the Figure 5C and Planck/RELIKE cases, the supplied clean graph recovers all known
review items. Across **35** clean or intentionally damaged graphs, KVCS and plain BFS
returned exactly the same reachable assertion IDs. Neither traversed undisclosed claims.
This is a test of the robustness of **supplied** edges at a fixed horizon, not a test of
graph extraction, generation, Microsoft GraphRAG, or the frequency of real-world errors.

| Case                                            | Eligible claims | Gold review | Clean sets | Correct after one deletion | Correct after one spurious link | Correct with both faults |
| ----------------------------------------------- | --------------: | ----------: | ---------: | -------------------------: | ------------------------------: | -----------------------: |
| Figure 5C (synthetic downstream claims)         |               6 |           3 |        1/1 |                        1/4 |                             0/3 |                     0/12 |
| Planck to RELIKE v1 (one real downstream paper) |               6 |           4 |        1/1 |                        0/4 |                             0/2 |                      0/8 |

Removing the Figure 5C premise-to-category edge loses **two** of the three review items:
the category note and the rollup that copies it. Removing the separate coefficient edge
has no effect for this particular correction. In RELIKE the four supplied dependencies
are direct; deleting any one loses one item. Each deliberately inserted edge is chosen
to point to a negative and yields one false flag. This last result sanity-checks the
intervention, rather than estimating a precision score for naturally noisy graphs.

The matched candidate pool here is the entire disclosed downstream pool. Unlike the
earlier retrieval-plus-rule pilot, this experiment predicts from reachability alone:
there is no lexical fallback, answer model or expanded candidate advantage. Labels were
frozen in the earlier development fixtures and are not independently human-adjudicated.
Cases and perturbations share claims; the 35 scenarios are not 35 source chains.

See the [fixed intervention rule](round2-protocol.md) and [per-change results](round2-edges.json).
From the benchmark worktree, with the environment in the Figure 5C report, run:

```sh
uv run --frozen python -m kvcs_bench.round2_edges \
  --fixtures fixtures/paper-corrections --json "$NEW_REPORT"
```

For `D` eligible deletions and `A` insertions the harness rebuilds `(D+1)(A+1)`
separate ledgers and runs both traversals. This is deliberately an offline correctness
check, not a performance measurement. BFS is linear in graph vertices and edges.
