# Spacing sensitivity of the standalone measurement importer

This development stress test changes only the separator between a numeric value and
its unit in the existing synthetic notebook. Values, intended meanings, questions,
dependencies in the text, and original scoring references are unchanged. The plain
version table and KVCS emit identical full answers on all runs using identical imports.

| Condition                             | Modified cards | Original importer: facts /35 | Original: correct /30 | Offset-preserving normalization: facts /35 | Normalized: correct /30 |
| ------------------------------------- | -------------: | ---------------------------: | --------------------: | -----------------------------------------: | ----------------------: |
| Unchanged                             |              0 |                           35 |                    26 |                                         35 |                      26 |
| Two spaces in every third card        |             12 |                           23 |                    19 |                                         35 |                      26 |
| Nonbreaking space in every third card |             12 |                           23 |                    19 |                                         35 |                      26 |
| Nonbreaking space in every card       |             35 |                            0 |                    10 |                                         35 |                      26 |

All ten apparently correct answers with an empty import are abstentions; all 20 numeric
queries fail. An empty index must not receive credit for understanding missing evidence.
The normalization replicate collapses horizontal whitespace into a search copy, retains
original character boundaries, and re-hashes the actual immutable source slice. This
uses linear time and memory in input length for the mapping and leaves the frozen
baseline untouched. It does not repair missing semantic qualifiers or incorrect entity
bindings. These correlated perturbations are not independent samples of real OCR errors.

From the benchmark worktree, use the [standalone environment](standalone-paired.md).
Run once per condition group with a new output file:

```sh
uv run --frozen python -m kvcs_bench.standalone_spacing --json "$FIRST_NEW_REPORT"
uv run --frozen python -m kvcs_bench.standalone_spacing --normalize --json "$SECOND_NEW_REPORT"
```

See the [original](standalone-spacing.json) and [normalized](standalone-spacing-normalized.json)
domain-level counts for correct and false abstentions and wrong numerical answers.
