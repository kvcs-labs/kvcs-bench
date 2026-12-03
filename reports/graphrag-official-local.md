# Official Microsoft GraphRAG 3.3.0: local synthetic pilot

**December 1, 2026.** The official `standard` workflow indexed all 35 raw synthetic passages with local chat and embedding inference. It produced 115 entities, 106 relationships and 19 nonempty community reports. Local API search gave three correct numeric answers across eight attempts. Global API search ran, but only one stock-prompt result was complete enough to judge, and it was wrong. The [machine-readable audit](graphrag-official-local.json) includes every attempt, full package pins, source and artifact hashes, finish reasons and citation IDs.

This run supersedes the [earlier installation blocker](round2-graphrag.md). It covers eight unchanged questions from the [passage-QA fixture](../fixtures/synthetic/round2-rag/questions.json). It does not evaluate the separate global-synthesis fixture or an as-of index. Gold answers and annotations were withheld from indexing and inference. On this raw snapshot, questions with early horizons can retrieve later measurements.

## Runtime and index

Private root: `$REFERENCES_DIR/graphrag-official-3.3.0` (`$R` below). `uv 0.13.9` installed managed CPython `3.12.16` under `$R/python`, and `graphrag==3.3.0` with its base dependencies under `$R/venv`. `uv pip check --python "$R/venv/bin/python"` passed on 139 packages. No optional extras or changes to the benchmark environment. Interpreter download: 3.18 s; dependency resolution/preparation/install: 3.40/15.84/2.21 s. The only downloads were the interpreter, public packages and the `cl100k_base` and `o200k_base` tokenizer assets. Key pins: all eight GraphRAG distributions 3.3.0, LiteLLM 1.100.1, OpenAI 2.54.0, LanceDB 0.38.0, PyArrow 25.0.1 and pandas 3.1.2.

`llama-server` build 12359 (`b1b770d`) served the existing `Qwen3VL-2B-Instruct-Q4_K_M.gguf` text-only on loopback port 18961; `Qwen3-Embedding-0.6B-Q8_0.gguf` served 1,024-dimensional, last-pooled vectors on port 18962. One RTX 4060 Laptop GPU, one slot per server, 16,384/4,096 context, GPU offload 99 layers, temperature 0, seed 7919, reasoning off, request cap 1,800 output tokens. Python ran with a cleared environment, an inert authentication placeholder, offline model metadata/tokenizers, and a Python socket guard allowing only the two local endpoints. No paid keys, hosted inference or paper sources. Both servers were stopped after testing.

One document per unmodified passage, token chunk size/overlap 1,200/100, one concurrent GraphRAG request, embedding batch size one. Standard LLM extraction used location, instrument, measurement and experiment entity types, zero extra gleanings, no claims, default max cluster size 10. Community input budget 4,200 tokens. LanceDB table counts: `entity_description` 115, `text_unit_text` 35 and `community_full_content` 19. All 35 document texts matched their manifest SHA-256; both endpoints of all 106 relationships resolve to entities; all 19 communities have nonempty reports (7 at level 0, 12 at level 1).

The first attempt spent 127.61 s on graph extraction. The stock report prompt requests 5–10 multi-paragraph findings. Report generation produced repeated unterminated JSON and LiteLLM schema-validation errors under the token cap; the run was stopped during that workflow after 259.69 s (exit 143). The retry kept the same raw corpus and extraction cache, used a compact three-finding report prompt, and ran the complete official standard pipeline to exit 0. Warmed CLI wall time **110.49 s**, including 95.15 s for reports and 8.75 s for embeddings; this is not a cold indexing time. No fallback to fast/NLP indexing or library patch was needed.

## Query results

`graphrag.api.query.local_search` and `global_search` used the same index and eight fixture questions: five numeric and three abstention. Community level 2, static global selection, local/global context budgets 4,800/6,000; global reduce-data budget 5,200. Official local and global query prompts were used first. A follow-up used shorter map/reduce prompts on the same global queries. The private observer recorded finish reasons without changing responses. Timings are API-call wall seconds, exclude imports and table loads, and are descriptive only; the two global variants overlapped briefly on one server slot.

| Query configuration           | API returned | Complete for scoring | Correct among complete | Median API seconds |
| ----------------------------- | -----------: | -------------------: | ---------------------: | -----------------: |
| Local, stock query prompt     |          8/8 |                  7/8 |                    3/7 |               1.97 |
| Global, stock query prompts   |          8/8 |                  1/8 |                    0/1 |              31.79 |
| Global, compact query prompts |          8/8 |                  0/8 |             Not scored |               1.56 |

Scoring requires nonempty final text with a normal `stop`; for global, all map calls must finish normally and each batch must supply at least one parsed, nonempty point. A token-limit stop, invalid batch, empty response or canned no-data fallback is not an answer, even when it contains the gold number. For example, local `ahua` printed 2.47 K/W before running out of tokens during a citation. In the compact global run, five queries produced the library fallback after no usable points and three produced a final string from only one of two batches. None earned numeric or abstention credit.

| Question | Category                  | Gold       | Local outcome   | Stock global outcome |
| -------- | ------------------------- | ---------- | --------------- | -------------------- |
| `vexa`   | Current                   | 23.8 ms    | 23.8, correct   | Incomplete           |
| `ganu`   | Independent near-match    | 12.6 ms    | 12.6, correct   | Incomplete           |
| `ahua`   | Independent near-match    | 2.47 K/W   | Incomplete      | Incomplete           |
| `efra`   | Independent remeasurement | 66.1 ms    | 66.1, correct   | Incomplete           |
| `ryna`   | Independent remeasurement | 131.8 mg/m | 12.5, wrong     | Incomplete           |
| `pivo`   | Transitive reliance       | Abstain    | 66.1 ms, wrong  | 100 ms, wrong        |
| `cuzi`   | Not yet measured          | Abstain    | 96.2 ms, wrong  | Incomplete           |
| `tevo`   | Not yet measured          | Abstain    | 7.28 K/W, wrong | Incomplete           |

**Evidence checks.** Citation IDs were matched to the actual query's returned context, not merely to any ID in the index. Local `Sources` use the text-unit dataframe index; entity/relationship citations use `human_readable_id`; reports use community IDs. We traced through text units and documents to the manifest. `ganu` directly cited passage `wemi` and `efra` directly cited `faro`. `vexa` had no direct gold-passage citation, but a cited entity contained the quantity and linked to `dovu`. `ganu` also cited one entity absent from its returned context; `vexa` had two unresolved IDs. A report's community membership is a provenance candidate, not proof that the report supports a number. The JSON separates returned IDs, passage links and literal matches. Local `cuzi` directly cited `kesi`, a measurement from beyond the question's horizon. All three local abstention questions received numbers from the unrestricted index. These eight questions do not establish comparative accuracy or production latency.

## Reuse on this host

From the benchmark worktree, use the saved private environment and scripts. `requirements.txt`, `settings.yaml`, prompts, index, extraction cache, both attempts' logs and private answer/context files are under `$R`. Keep generated text and logs there. No model calls are needed to reproduce the archived audit:

```bash
set -euo pipefail
R="$REFERENCES_DIR/graphrag-official-3.3.0"
f=fixtures/synthetic/round2-rag
tmp=$(mktemp -d "$R/verify.XXXXXX")
"$R/local-python" "$R/audit.py" "$f" "$tmp/base.json"
"$R/local-python" "$R/publish.py" "$tmp/base.json" "$tmp/report.json"
cmp "$tmp/report.json" reports/graphrag-official-local.json
```

For fresh inference set the two local model paths as in the [round-two recipe](round2-rag.md). From the same worktree:

```bash
export MODEL=/path/to/models/Qwen3VL-2B-Instruct-Q4_K_M.gguf
export EMBED_MODEL=/path/to/models/Qwen3-Embedding-0.6B-Q8_0.gguf
root="$R/snapshots/raw"
q=$(realpath "$f/questions.json")
bash "$R/with-servers.sh" bash "$R/run-queries.sh" "$root" "$q" "$tmp/queries"
(cd "$root" && bash "$R/with-servers.sh" "$R/local-python" "$R/query.py" \
  "$root" "$q" global vexa "$tmp/global-vexa-compact.json" compact-global)
```

To rebuild without overwriting the archived index, create a fresh private root, export only the raw synthetic snapshot, initialize default prompts, then apply the saved settings and compact report prompt. The command below uses the already exported, hash-verified input files:

```bash
fresh=$(mktemp -d "$R/reindex.XXXXXX")
cp -r "$root/input" "$root/manifest.json" "$fresh/"
"$R/local-python" -m graphrag init --root "$fresh" --model local-chat --embedding local-embedding
"$R/local-python" "$R/configure.py" "$fresh"
cp "$R/compact-report.txt" "$fresh/prompts/community_report_graph.txt"
(cd "$fresh" && bash "$R/with-servers.sh" timeout 1100 "$R/local-python" \
  -m graphrag index --root "$fresh" --method standard >"$tmp/reindex.log" 2>&1)
```

For a separate environment, point `UV_PYTHON_INSTALL_DIR`, `UV_PYTHON_BIN_DIR` and `UV_CACHE_DIR` at fresh private directories, use `uv python install 3.12.16 --no-bin`, `uv venv --managed-python --python 3.12.16 "$new/venv"`, then `uv pip install --python "$new/venv/bin/python" -r "$R/requirements.txt" --default-index https://pypi.org/simple`. Use the public-download proxy only during install or tokenizer provisioning. The archived [input exporter](round2-graphrag-inputs.md) supplies the raw manifest recipe. Live reruns can differ; retain their own responses and verify them before adjudication.
