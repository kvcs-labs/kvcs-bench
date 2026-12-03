# TimeQA valid-time projection evaluation (`deepseek/deepseek-v4.1-flash-1017`)

**Status:** Measured on OpenRouter (`deepseek/deepseek-v4.1-flash-1017`, `reasoning=none`,
`temperature=0`, `seed=17`, `max_tokens=128`, `top_k=5` BM25) over frozen `n = 50` Easy and
`n = 50` Hard samples from BSD-3-Clause `TimeQA`, kept **strictly separate** in ingestion, scoring,
and reporting (`total_cost_usd: $0.002435`). Machine-readable artifact:
[timeqa-eval.json](../../../references/public-benchmarks/results/timeqa-eval.json).

## 1. Strictly separate split results

### TimeQA Easy (`n = 50`, `43` answerable + `7` unanswerable)

`sample_sha256: 371ee4013f7589d0b67119ac1d074f92df31774c56a2e0f8b9abbc57f4b4838e`, `doctor_all_ok:
true`, `99` live API calls (`$0.001242`), `50/50` byte-identical requests between KVCS and matched
table.

| Arm | EM (`n=50`) | EM Acc | Mean F1 | Answerable EM (`n=43`) | Answerable F1 | Unanswerable Abstain (`n=7`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `global-bm25` | 26 | 0.5200 | 0.5831 | 24 | 0.6315 | 2 |
| `kvcs-valid-time-bm25` | 26 | 0.5200 | 0.5646 | 23 | 0.5868 | 3 |
| `matched-table-bm25` | 26 | 0.5200 | 0.5646 | 23 | 0.5868 | 3 |

### TimeQA Hard (`n = 50`, `37` answerable + `13` unanswerable)

`sample_sha256: 9773b25f9a43b8b1b582e1dd8132aa3aefcdd32237575100f5607f30917e05f4`, `doctor_all_ok:
true`, `97` live API calls (`$0.001193`), `50/50` byte-identical requests between KVCS and matched
table.

| Arm | EM (`n=50`) | EM Acc | Mean F1 | Answerable EM (`n=37`) | Answerable F1 | Unanswerable Abstain (`n=13`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `global-bm25` | 22 | 0.4400 | 0.4705 | 13 | 0.3925 | 9 |
| `kvcs-valid-time-bm25` | 21 | 0.4200 | 0.4540 | 11 | 0.3433 | 10 |
| `matched-table-bm25` | 21 | 0.4200 | 0.4540 | 11 | 0.3433 | 10 |

## 2. Observations and limitations

1. **Zero-mismatch KVCS vs matched table (`50/50` Easy, `50/50` Hard):** `project_state(...,
   as_of=query_year)` reproduced the deterministic valid-time interval table byte-for-byte across
   all 100 examples with `doctor_all_ok: true`.
2. **Tradeoff of heuristic regex year extraction on uncurated Wikipedia prose:** Valid-time filtering
   improved abstention on unanswerable queries in both splits (`3/7` vs `2/7` Easy; `10/13` vs
   `9/13` Hard), and gained `3` Easy / `2` Hard EM cases where out-of-window distractors were
   removed. However, conservative per-paragraph `[min_year, max_year]` regex extraction missed
   answerable continuation paragraphs that referenced an event without repeating its year (`-3` Easy
   / `-3` Hard, yielding net `0` Easy EM and `-1` Hard EM). High-recall valid-time NLP annotation
   rather than regex intervals is therefore required before valid-time hard filtering improves raw
   Wikipedia prose retrieval.

## 3. Reproduce

```bash
cd kvcs-bench/.worktrees/kvb-0001
export UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
export PYTHONPATH="$PWD/src:$(realpath ../../../kvcs/src)"
uv run --frozen python -m kvcs_bench.timeqa_eval \
  --easy-data ../../../references/public-benchmarks/timeqa/test.easy.json \
  --hard-data ../../../references/public-benchmarks/timeqa/test.hard.json \
  --sample-per-split 50 --seed 42 --top-k 5 \
  --model deepseek/deepseek-v4.1-flash-1017 \
  --json ../../../references/public-benchmarks/results/timeqa-eval.json
```
