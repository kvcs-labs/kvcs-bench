# Round 2 hosted comparison (`deepseek/deepseek-v4.1-flash-1017`)

**Status:** Measured on OpenRouter (`deepseek/deepseek-v4.1-flash-1017`, `reasoning=none`,
seed `17`, `temperature=0`, `max_tokens=256`, total cost `$0.000489`, 110 live API calls, 100
identical-request replays) paired with local GPU `Qwen3-Embedding-0.6B-Q8_0.gguf`. Machine-readable
trace: [round2-rag-openrouter.json](round2-rag-openrouter.json).

## 1. Overall 7-arm results (`n = 30` paired questions)

| Retrieval / view | Correct | Gold anchor retrieved (`n=20`) | Stale ctx | Future ctx | Stale out | Future out | Correct abstain (`n=10`) | False abstain (`n=20`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `hybrid/unfiltered` | 20 | 18 | 18 | 17 | 0 | 3 | 10 | 7 |
| `hybrid/cutoff` | 21 | 18 | 18 | 0 | 0 | 0 | 10 | 9 |
| `hybrid/kvcs` | 22 | 20 | 0 | 0 | 0 | 0 | 10 | 8 |
| `hybrid/table` | 22 | 20 | 0 | 0 | 0 | 0 | 10 | 8 |
| `graph/cutoff` | 23 | 17 | 18 | 0 | 0 | 0 | 10 | 7 |
| `graph/kvcs` | 22 | 20 | 0 | 0 | 0 | 0 | 10 | 8 |
| `graph/table` | 22 | 20 | 0 | 0 | 0 | 0 | 10 | 8 |

Key observations:

1. **Zero leakage and 100% anchor recall under KVCS/Table:** Both `hybrid/kvcs` and `graph/kvcs`
   achieved `20/20` gold evidence retrieval with `0/30` stale context leaks, `0/30` future context
   leaks, `0/30` stale output leaks, and `0/30` future output leaks, matching the equally informed
   `hybrid/table` and `graph/table` baselines byte-for-byte on `30/30` canonical request hashes.
2. **Disclosure leakage without horizon filtering:** `hybrid/unfiltered` suffered `17/30` future
   context leaks, `18/30` stale context leaks, and `3/30` future answer-value leaks (predicting later
   revisions on pre-correction tasks).
3. **Stale context exposure without supersession/TMS:** `hybrid/cutoff` and `graph/cutoff` eliminated
   future leaks (`0/30`) via release-ordinal filtering, but retained `18/30` stale context leaks and
   retrieved the gold evidence on only `18/20` and `17/20` answerable tasks respectively.
4. **Abstention shift relative to local `Qwen3VL-2B-Instruct-Q4_K_M`:** Unlike the local 2B model in
   [round2-rag.md](round2-rag.md) (`0/10` correct abstentions, `18/30` hybrid KVCS, `15/30` hybrid
   cutoff), `deepseek/deepseek-v4.1-flash-1017` achieved `10/10` correct abstentions across all 7
   arms (`implicit reliance` 2/2, `transitive reliance` 3/3, `not yet measured` 5/5). However, it
   exhibits conservative over-abstention (`false_abstain` 7–9 out of 20 answerable tasks) when
   distractor passages appear. Even when KVCS removes all superseded/impacted passages (`20/20` gold
   anchor retrieved), distractors from parallel devices cause `8/20` false abstentions (1 `current`, 3
   `pre-correction`, 4 `independent near-match`), while `graph/cutoff` accidentally drops one
   near-match question differently (`23/30`, net +1 over `graph/kvcs` on `orli/iavu/acuq` vs
   `vexa/unba`) at the cost of `18/30` stale context leaks and `17/20` anchor retrieval.

## 2. Category breakdown (`correct / n`)

| Category | `n` | `hybrid/unfiltered` | `hybrid/cutoff` | `hybrid/kvcs` | `hybrid/table` | `graph/cutoff` | `graph/kvcs` | `graph/table` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `current` | 5 | 3/5 | 3/5 | 4/5 | 4/5 | 3/5 | 4/5 | 4/5 |
| `historical derivative` | 2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| `implicit reliance` | 2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| `independent near-match` | 5 | 1/5 | 1/5 | 1/5 | 1/5 | 3/5 | 1/5 | 1/5 |
| `independent remeasurement` | 3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| `not yet measured` | 5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| `pre-correction` | 5 | 1/5 | 2/5 | 2/5 | 2/5 | 2/5 | 2/5 | 2/5 |
| `transitive reliance` | 3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |

## 3. Token and cost ledger

- Prompt tokens: `37,001`
- Completion tokens: `1,638`
- Total OpenRouter API cost: `$0.000489` across `110` unique live requests (`100` exact-request
  replays, `0` schema invalids).
