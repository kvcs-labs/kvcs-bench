# MQuAKE-T hosted end-to-end QA (`deepseek/deepseek-v4.1-flash-1017`)

**Status:** Measured on OpenRouter (`deepseek/deepseek-v4.1-flash-1017`, `reasoning=none`,
`temperature=0`, `seed=17`, `max_tokens=128`) over a frozen stratified sample of **n = 60** cases
from MIT `MQuAKE-T.json` (`sample_sha256: cfdc38a5849cbb5f5044634727acf5124db27676766c455347831740027e4497`),
spanning pre-edit horizon `H1` and post-edit horizon `H2` (`60 x 2 x 4 = 480` decisions, `240`
live API calls, `240` byte-identical replays, total cost `$0.002009`). Machine-readable artifact:
[mquake-e2e-qa.json](../../../references/public-benchmarks/results/mquake-e2e-qa.json).

## 1. Results across H1 (pre-edit) and H2 (post-edit)

| Arm | H1 correct (`n=60`) | H1 future leaks | H2 correct (`n=60`) | H2 stale leaks | Overall (`n=120`) | Request parity vs KVCS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `unfiltered-all` | 60 (1.0000) | 0 | 59 (0.9833) | 1 | 119 (0.9917) | - |
| `append-only-cutoff` | 60 (1.0000) | 0 | 59 (0.9833) | 1 | 119 (0.9917) | - |
| `kvcs-projected` | 60 (1.0000) | 0 | 58 (0.9667) | 1 | 118 (0.9833) | 120/120 (`table-matched`) |
| `table-matched` | 60 (1.0000) | 0 | 58 (0.9667) | 1 | 118 (0.9833) | 120/120 |

All `60` per-case `KvcsRepository` ledgers passed `run_doctor` (`doctor_all_ok: true`), and
`kvcs-projected` matched `table-matched` byte-for-byte on **120/120** canonical requests.

## 2. Error and ceiling-effect analysis

1. **Per-case compact fact pool with horizon tags:** In this per-case 2-to-4-hop formulation,
   every prompt contained only 3–5 concise fact lines tagged `[f_h1_k; horizon 1]` or
   `[f_h2_k; horizon 2]`. Under those compact, explicitly horizon-tagged prompts,
   `deepseek/deepseek-v4.1-flash-1017` followed the horizon instruction directly at `H1` even in
   `unfiltered-all` (`60/60`, `0` future leaks), exhibiting a ceiling effect relative to dense
   multi-document retrieval (`round2-rag-openrouter`, where `hybrid/unfiltered` leaked `17/30`
   future passages and `3/30` future outputs).
2. **Cascaded multi-hop bridge omitted by `requested_rewrite`:** Both H2 failures (`case 1072` and
   `case 1365`) trace to MQuAKE-T's single-edit schema where `requested_rewrite` updates hop 1
   (`Paul Farmer -> Harvard Medical School`; `Lebensborn -> Munich`) without supplying the updated
   downstream hop-2 bridge (`Harvard Medical School -> Boston`; `Munich -> Dieter Reiter`) present in
   `new_single_hops`. On `case 1072`, all four arms fell back to stale `Cambridge`; on `case 1365`,
   `kvcs-projected` and `table-matched` returned intermediate `Munich`, while `unfiltered-all` and
   `append-only-cutoff` guessed `Dieter Reiter` from parametric memory.

## 3. Reproduce

```bash
cd kvcs-bench/.worktrees/kvb-0001
export UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
export PYTHONPATH="$PWD/src:$(realpath ../../../kvcs/src)"
uv run --frozen python -m kvcs_bench.mquake_e2e_qa \
  --data ../../../references/public-benchmarks/mquake/MQuAKE-T.json \
  --sample-size 60 --seed 42 \
  --model deepseek/deepseek-v4.1-flash-1017 \
  --json ../../../references/public-benchmarks/results/mquake-e2e-qa.json
```
