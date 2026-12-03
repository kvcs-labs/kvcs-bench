# Round 2: official Microsoft GraphRAG

**Unavailable on this host, December 1, 2026.** No official index was built, no official query ran, and no score, latency or cost is available. This is a missing baseline, not a zero or an estimate from a graph-inspired retriever.

## What was tested

| Probe                                          | Observed result                                                                                                                                                                                                                                                                                                                             |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `command -v graphrag`; `graphrag --version`    | No executable; shell exit 127 on invocation.                                                                                                                                                                                                                                                                                                |
| System Python and project virtual environments | System Python 3.14.10: `find_spec('graphrag')` returned `None`; package metadata raised `PackageNotFoundError`. All five runnable project environments found in the programming workspace, including this worktree and its main checkout, returned no import or distribution. Two other environment markers lacked a runnable `bin/python`. |
| uv tool environments and cache                 | `uv tool list` did not contain GraphRAG. No matching package, distribution or archive name under the reported uv cache or uv data directory.                                                                                                                                                                                                |
| Public Nix environments                        | No matching package name, `bin/graphrag`, Python `site-packages/graphrag` or matching distribution metadata in the store paths probed. All 20 named Nix Python environments and eight uv tool environments were also probed by import and distribution name; none had it.                                                                   |
| Existing source                                | No matching package directory, project declaration or official Git remote in the programming checkout search; no GraphRAG package layout under top-level Nix `*-source` roots.                                                                                                                                                              |

The pinned release requires Python `>=3.11,<3.14`; the benchmark's Python 3.14 environment is outside that range. No installation, model requests or GPU use were necessary to establish the blocker. Public release metadata and source were inspected, not executed.

## Opt-in local run

Use Microsoft's `graphrag==3.3.0`, tag `v3.3.0`, commit `5faaaf4f5685fa2056fa8c3bf9342cb089f2942f`. Select an already provisioned interpreter by absolute path in `MSGR_PY`. Archive the environment lock or package inventory, interpreter version, model artifact digests, tokenizer cache, server version and inference settings with a future result. No install is part of this recipe.

1. Run the [offline input export](round2-graphrag-inputs.md). Keep its `MSGR_WORK` value. Each snapshot has a separate root, manifest and `input/`. Never share a graph, generated reports, vector store or response cache between roots.
2. Set `MSGR_CHAT` and `MSGR_EMBED` to exact local model IDs, `MSGR_CHAT_BASE` and `MSGR_EMBED_BASE` to their respective HTTP loopback API bases including `/v1`, and `MSGR_DIM` to the embedding width. The endpoints must do inference locally, support OpenAI-compatible chat/structured output and embeddings respectively, and have no upstream fallback. Run CPU-only or after the primary GPU work, with external egress blocked and tokenizer assets already cached. Do not use hosted keys.
3. Initialize and index **one** snapshot at a time. Set `MSGR_ARM` to `raw` or an exported `as-of-N`. Run the following as a Bash block, using a fresh export for each replicate:

```bash
set -euo pipefail
: "${MSGR_PY:?}" "${MSGR_WORK:?}" "${MSGR_ARM:?}" "${MSGR_CHAT:?}" "${MSGR_EMBED:?}"
: "${MSGR_CHAT_BASE:?}" "${MSGR_EMBED_BASE:?}" "${MSGR_DIM:?}"
export MSGR_CHAT_BASE MSGR_EMBED_BASE MSGR_DIM
export GRAPHRAG_API_KEY=local-only NO_PROXY=127.0.0.1,localhost,::1
export no_proxy="$NO_PROXY"
[[ "$MSGR_ARM" == raw || "$MSGR_ARM" =~ ^as-of-[1-9][0-9]*$ ]] || exit 2
root="$MSGR_WORK/snapshots/$MSGR_ARM"
test -s "$root/manifest.json" && test -d "$root/input" || exit 2
"$MSGR_PY" -c 'import sys; from importlib.metadata import version; sys.exit(0 if version("graphrag") == "3.3.0" and (3, 11) <= sys.version_info[:2] < (3, 14) else 1)'
"$MSGR_PY" -m graphrag init --root "$root" --model "$MSGR_CHAT" --embedding "$MSGR_EMBED"
"$MSGR_PY" - "$root/settings.yaml" <<'PY'
import ipaddress
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import yaml  # Dependency of the provisioned GraphRAG environment.

def loopback(name):
    raw = os.environ[name]
    url = urlsplit(raw)
    if (url.scheme != 'http' or not ipaddress.ip_address(url.hostname).is_loopback
            or url.username or url.password or url.query or url.fragment
            or url.path.rstrip('/') != '/v1'):
        raise ValueError(f'{name} must be a numeric loopback HTTP /v1 endpoint')
    return raw.rstrip('/')

path = Path(sys.argv[1])
cfg = yaml.safe_load(path.read_text(encoding='utf-8'))
for group, ident, base in [('completion_models', 'default_completion_model', 'MSGR_CHAT_BASE'),
                           ('embedding_models', 'default_embedding_model', 'MSGR_EMBED_BASE')]:
    if set(cfg[group]) != {ident}:
        raise ValueError(f'Unexpected model entries in {group}')
    cfg[group][ident].update(model_provider='openai', api_base=loopback(base), api_key='local-only')
width = int(os.environ['MSGR_DIM'])
if width <= 0:
    raise ValueError('Invalid embedding dimension')
cfg['vector_store']['vector_size'] = width
cfg.update(concurrent_requests=1, async_mode='asyncio')
cfg['embed_text']['batch_size'] = 1
path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding='utf-8')
PY
"$MSGR_PY" -m graphrag index --root "$root" --method standard --no-cache
for table in documents text_units entities relationships communities community_reports; do
  test -s "$root/output/$table.parquet" || exit 1
done
```

### Query an indexed snapshot

Before querying, verify the document table maps to every exported filename and inspect row counts for graph tables. Empty entities, relationships or community reports on a small corpus are a reportable indexing outcome; file existence alone does not establish a usable graph. From the repository root, run local search for a selected fixture question (`MSGR_QID`); repeat on `raw` and its **matching** as-of root. Keep the original question unchanged:

```bash
set -euo pipefail
: "${MSGR_QID:?}" "${MSGR_PY:?}" "${MSGR_WORK:?}" "${MSGR_ARM:?}"
root="$MSGR_WORK/snapshots/$MSGR_ARM"
questions=fixtures/synthetic/round2-rag/questions.json
item=$(jq -ce --arg q "$MSGR_QID" '[.[] | select(.[0] == $q)] | if length == 1 then first else error("unknown or duplicate ID") end' "$questions")
horizon=$(jq -r '.[1]' <<<"$item")
test "$MSGR_ARM" = raw || test "$MSGR_ARM" = "as-of-$horizon" || exit 2
question=$(jq -r '.[2]' <<<"$item")
"$MSGR_PY" -m graphrag query --root "$root" --method local -- "$question"
```

Record failures by stage, attempted/completed denominators, exit status, timings and hashes of the settings, prompts and manifests. Store generated answers privately under their query IDs. The CLI prints the answer; use the pinned query API's returned `context_data` and index tables for citation-to-source mapping. Mark unresolved references as unresolved. Score against frozen gold **after** inference, separately by question category and arm, including temporal leaks. Global search on this passage corpus is not a result for the separate round-two synthesis fixture.

## Official references

- [Microsoft release and source commit](https://github.com/microsoft/graphrag/releases/tag/v3.3.0) and [published package metadata and files](https://pypi.org/project/graphrag/3.3.0/).
- [Official CLI reference](https://microsoft.github.io/graphrag/cli/) and [pinned CLI arguments](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag/graphrag/cli/main.py). The question is positional in this release.
- [Generated configuration](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag/graphrag/config/init_content.py), [model options](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag-llm/graphrag_llm/config/model_config.py), and [graph and vector defaults](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag/graphrag/config/models/graph_rag_config.py).
- [Index validation](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag/graphrag/index/validate_config.py) and [query response/context handling](https://github.com/microsoft/graphrag/blob/5faaaf4f5685fa2056fa8c3bf9342cb089f2942f/packages/graphrag/graphrag/cli/query.py).
