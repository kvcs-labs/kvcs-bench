# Can a model decide what to recheck after a correction?

A local instruction model actually made the review decisions. The experiment did not
establish that adding version and dependency context improves real-paper accuracy. On
the Planck/RELIKE chain, both text alone and full context flagged all six claims: all
four comparisons were caught, but both independently estimated bounds were overflagged.
The same-input version-table/BFS control reproduced the KVCS context at all three tested
horizons. These results do not distinguish KVCS storage from that control.

## Paired results

The [pre-inference analysis protocol](decision-review-protocol.md) fixes the comparison.
Each cell below is **correct labels / expected labels**; invalid outputs count as wrong.
The next two columns apply to _full context_ only. The synthetic case repeats four
candidates at two horizons; the real case contains six claims in one preprint.

| Case               | Text | Paths | History | Both | Full-context valid references | Full-context correct with required support |
| ------------------ | ---: | ----: | ------: | ---: | ----------------------------: | -----------------------------------------: |
| Synthetic revision |  1/8 |   3/8 |     3/8 |  3/8 |                           8/8 |                                        1/8 |
| Planck/RELIKE v1   |  4/6 |   3/6 |     3/6 |  4/6 |                           6/6 |                                        0/6 |

On the synthetic case, text-to-both changed two wrong decisions to correct and zero in
the other direction. Both gains were on `needs_review` items. The full context got all
three review positives, none of three unaffected cases, and neither of the two
insufficient-evidence cases. Its label accuracy was the same as always predicting
`needs_review`. On RELIKE the text and both conditions got exactly the same four claims
right; that case has **no** gold `insufficient_evidence` units. The historical supplied-edge
control on the whole real pool found the four positives with no false positives. Its edges
were annotated with knowledge of the case; this is not an automatic extraction comparison.

Invalid outputs (text / paths / history / both): **2 / 1 / 0 / 0** on synthetic and
**0 / 2 / 1 / 0** on RELIKE. The strict support score requires the right label, the
predeclared reference set (including permitted optional citations), and any context that
the annotation says is necessary. It is not independent human entailment scoring. On
RELIKE, text alone passed that test for one claim; full context passed for none, even
though every full-context decision referred to an existing, disclosed evidence card.

## Artifacts and reproduction

- Live: [synthetic decisions and class scores](decision-synthetic-run.json) and
  [RELIKE decisions and class scores](decision-planck-run.json). Each contains paired
  outcomes, response hashes, input digests, schedules, projections and token usage.
- Zero-call plans: [synthetic](decision-synthetic-preflight.json) (32 calls) and
  [RELIKE](decision-planck-preflight.json) (24). No retries or paid calls were used.
- Weights: `Qwen3VL-2B-Instruct-Q4_K_M`, GGUF SHA-256
  `089d75c52f4b7ffc56ba998ffc50aae89fcafc755f9e7208aacca281dca6c2ae`.
- Runtime: llama.cpp build 12359 (`b1b770d`), RTX 4060 Laptop GPU, all layers
  offloaded, one slot, 8,192-token server context, reasoning off, text only.
- The model saw opaque identifiers. The same pool, instructions, four-arm rotation,
  temperature zero, seed 17, 256-token output cap and 8,192-byte message-content cap
  were used throughout. Message hashes, not equal input token counts, identify inputs.

From the benchmark worktree, use the environment documented in the [Figure 5C
protocol](paper-corrections.md). Set `MODEL` to the verified local GGUF and `OUT_DIR`
to an empty local directory. For a zero-call plan use `--preflight` instead of `--run`.

```sh
export MODEL OUT_DIR
bash harness/local-decision-server.sh bash -c '
  set -eu
  for name in synthetic planck; do
    out="$OUT_DIR/decision-$name.json"
    test ! -e "$out"
    uv run --frozen python -m kvcs_bench decision-review --run \
      --fixture "fixtures/paper-corrections/decision-$name.json" --json "$out" >/dev/null
  done'
```

The loopback service is temporary. The recorded port is operational metadata, not a
reproduction requirement. No claim of byte-identical model output across hardware is made.
Both cases are developmental. Reserve new chains and freeze independent human labels
before using any result for a held-out comparison.
