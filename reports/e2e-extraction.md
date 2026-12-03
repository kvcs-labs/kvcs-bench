# End-to-end LLM extraction, K-5 rejection audit, and branched repair

**Status:** Measured on OpenRouter (`deepseek/deepseek-v4.1-flash-1017`, `reasoning=low` for
chronological extraction over 35 passages; `reasoning=none` for 30-question E2E QA paired with
local GPU `Qwen3-Embedding-0.6B-Q8_0.gguf`, total pipeline cost `$0.002694`). Machine-readable
artifact: [e2e-extraction-openrouter.json](e2e-extraction-openrouter.json).

## 1. Chronological extraction & KVCS K-5 validation (`n = 35` passages)

Passages were presented in strictly non-decreasing release order (`ordinal = 1..6`) so the
extractor never saw future passages during graph construction.

| Relation / Check | Predicted | Gold | TP | FP | FN | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `depends` | 10 | 10 | 10 | 0 | 0 | **1.0000** | **1.0000** | **1.0000** |
| `supersedes` | 8 | 5 | 4 | 4 | 1 | 0.5000 | 0.8000 | 0.6154 |
| Combined edges | 18 | 15 | 14 | 4 | 1 | 0.7778 | 0.9333 | **0.8485** |

- **Verbatim grounding:** `35/35` extracted `evidence_quote` strings matched exact contiguous
  substrings inside their source passages (`char_start`, `char_end`, `quote_sha256`).
- **K-5 validation catch (`1` rejection):** At ordinal 4 (`pexo`), the model generated a typoed
  target ID `'fenui'` instead of `'fenu'`. KVCS rejected and logged the malformed edge
  (`INVALID_OR_FUTURE_SUPERSESSION`) rather than silently corrupting the graph, producing the single
  `supersedes` false negative (`["fenu", "pexo"]`).
- **Semantic false positives (`4`):** At ordinal 6, the extractor tagged four independent
  remeasurements (`noba`, `xaru`, `sajo`, `lezu`) as `supersedes` targets on prior reliance leaves
  (`daki`, `juve`, `tumo`, `zoru`).

## 2. End-to-end QA before vs after append-only branched repair (`n = 30`)

Because committing the `fenu -> pexo` fix at ordinal 6 would remain hidden behind horizon 4 under
KVCS's non-interference rule (K-6), the repair step branches `"curator-repair"` from ordinal 4,
appends the human `TRANSITION_ASSERTION` at `reveal_ordinal = 4`, and replays ordinals 5–6 plus the
4 `ord=6` restorations (`5` repair ops total, `main` commits preserved verbatim).

| View / Arm | Correct (`n=30`) | Anchor retrieved (`n=20`) | Ctx stale | Ctx future | Out stale | Doctor |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `hybrid/cutoff` (no edges) | 21 | 18 | 18 | 0 | 0 | - |
| `hybrid/kvcs-auto-extracted` (pre-repair, `main`) | 22 | 20 | **11** | 0 | 0 | `ok` (`7` commits) |
| `hybrid/kvcs-auto-extracted` (`curator-repair` branch) | **22** | **20** | **0** | **0** | **0** | `ok` (`10` commits total) |
| Curated `hybrid/kvcs` ([round2-rag-openrouter.md](round2-rag-openrouter.md)) | 22 | 20 | 0 | 0 | 0 | `ok` |

All `11/30` pre-repair stale context leaks stemmed directly from the rejected `'fenui'` supersession
typo failing to retire `fenu -> sivu -> daki` at horizon 4. Branching cleanly from ordinal 4 dropped
stale context leaks from **11/30 to 0/30** while preserving all `7/7` original `main` commits and
their manifest hashes verbatim (`prior_commits_preserved_verbatim: true`, `doctor_ok: true`).

## 3. Reproduce

```bash
cd kvcs-bench/.worktrees/kvb-0001
export UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT="$(realpath ../../.venv)"
export PYTHONPATH="$PWD/src:$(realpath ../../../kvcs/src)"
uv run --frozen python -m kvcs_bench e2e-extraction \
  --fixture-dir fixtures/synthetic/round2-rag \
  --embedding-model /path/to/models/Qwen3-Embedding-0.6B-Q8_0.gguf \
  --embedding-gpu-layers all \
  --model deepseek/deepseek-v4.1-flash-1017 \
  --reasoning low \
  --json reports/e2e-extraction-openrouter.json
```
