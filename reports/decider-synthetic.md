# Decider V1.3 on synthetic corrections

## Observed results

All 32 scheduled requests to the specified free endpoint returned verified responses;
their reported costs sum to zero. Four candidates at two disclosure horizons make eight
paired units per arm. No paper material or human labels were sent.

| Context | Correct labels | Correct with required evidence | Needs review | Unaffected | Insufficient evidence |
| ------- | -------------: | -----------------------------: | -----------: | ---------: | --------------------: |
| Text    |            5/8 |                            5/8 |          1/3 |        2/3 |                   2/2 |
| Paths   |            6/8 |                            6/8 |          2/3 |        2/3 |                   2/2 |
| History |            6/8 |                            6/8 |          1/3 |        3/3 |                   2/2 |
| Both    |            7/8 |                            5/8 |          2/3 |        3/3 |                   2/2 |

With both kinds of context, two labels changed from wrong to right and none regressed.
At horizon 4, paths helped identify the orange invoice as dependent. At horizon 5,
version history helped identify the revised indigo sheet as independent. The remaining
miss was the orange invoice at horizon 5: the model chose insufficient evidence even
with the dependency path present. More correct labels did not produce more decisions
with the full required evidence than text alone. Neither observation generalizes to
unseen papers or measures a storage-backend advantage.

The [zero-call plan](decider-synthetic-preflight.json) and [live decisions](decider-synthetic-live.json)
record the schedule and request hashes; the latter also records per-card probabilities,
per-class results and paired decisions. Reproduce from the benchmark worktree with the
existing environment and a new output path. `--preflight` requires no key or network.

```sh
uv run --frozen python -m kvcs_bench.decider --preflight \
  --fixture fixtures/paper-corrections/decision-synthetic.json \
  --endpoint https://openrouter.ai/api/alpha/decisions \
  --model perplexity/pplx-decider-v1.3:free --max-calls 32
```

For a separately authorized repeat, use `--run --json "$NEW_REPORT"` instead of
`--preflight`, with the provider credential supplied only through the environment.

## How to interpret this case

The [fixed protocol](decider-protocol.md) compares four presentations of the same eight
claim-at-horizon units. Gold describes the dependency in the full disclosed ledger. It
is held constant when a condition withholds part of that ledger from the model. On an
ambiguous text-only input, abstention can therefore be a reasonable answer even when it
does not match the full-ledger label. The experiment measures recovery of that label,
not whether it is always possible to infer it from text alone.

Two contrasts distinguish the tasks. The orange invoice (`eb34a90`) depends on a slip
that omits the workshop name. A supplied dependency path disambiguates which ledger it
uses. The indigo sheet (`e39ac64`) starts by copying the corrected ledger. At horizon 5,
a new version uses an independent measurement. A historical dependency alone does not
establish that the current version still needs review. In contrast, the green sheet gives
an independent basis and the violet sheet leaves its source unspecified; the identical
number in those claims is not enough to infer that both used the corrected ledger.

The [local Qwen report](decision-review-local.md) used exactly the same synthetic
candidate pool and card packets. Its JSON-chat protocol rejected malformed references
before recording a label. Decider supplies typed answers for predefined IDs, so a direct
comparison changes both the model and the response interface. Use within-model paired
differences for the context comparison. No expert-labeled paper claims are in this pilot.
