# Merge checkpoints must match the ordered replay prefix

**Status:** Reproduced on kernel `1f0f4a9`; candidate repair verified in unmerged kernel
worktree `KVS-0001`. This is a synthetic regression, not a public benchmark score.

Begin at a shared base, then fork. Commit the sibling assertion at disclosure ordinal 2 and
the main assertion at ordinal 3. Materialize checkpoints at the base and the main assertion.
Merge the two tips at ordinal 4. In the merge revision's canonical replay order, the sibling
commit precedes the main commit. The checkpoint built at the main tip does not include that sibling.

| Revision and disclosure limit | Expected, excluding shared base | Original cached | Original uncached / repaired cached |
| ----------------------------- | ------------------------------- | --------------- | ----------------------------------- |
| Pinned main tip, ordinal 3    | Main                            | Main            | Main                                |
| Pinned merge, ordinal 3       | Main, sibling                   | Main            | Main, sibling                       |
| Pinned merge, ordinal 4       | Main, sibling, merge            | Main, merge     | Main, sibling, merge                |

At a pinned merge revision, the query filters the selected ancestry by ordinal, not the historical
ref itself. The earlier-disclosed sibling can therefore be included at ordinal 3 even when the
merge operation is hidden. To replay the earlier ref's actual history, pin its earlier revision.

The repair compares the checkpoint's recorded applied commit IDs with the exact ordered prefix of
the selected chain; it skips a mismatched checkpoint and tries an earlier one. This adds an ordered
prefix comparison per inspected checkpoint: comparing a prefix of length `k` takes `O(k)` time,
and the expected commit-ID list occupies `O(n)` space for `n` selected commits. Matching IDs do
not prove that a previously persisted checkpoint contains correct state; regenerate derived
checkpoints from verified uncached history when validating old repositories. The guard does not
change ref disclosure policy. Both new regression cases fail on the original code and pass on the
repair. The prior 60-query branch replay also remains 60/60 on the repair in both projection modes.

## Reproduce

From the isolated kernel repair worktree, use the existing kernel environment:

```sh
export UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
PYTHONPATH="$PWD/src" just check
PYTHONPATH="$(realpath ../../src)" uv run --frozen pytest -q tests/test_checkpoint_merge.py
```

The repair's gate must pass. The last command intentionally substitutes the original kernel and
must fail at the assertion set check in both cases. See `tests/test_checkpoint_merge.py` in
`KVS-0001`. The companion workspace Lean model
`knowledge-base/review-first/formal/KVCSTraceBoundary.lean` checks the abstract resumption law and
an ancestor-checkpoint counterexample; it does not verify the Python implementation.
