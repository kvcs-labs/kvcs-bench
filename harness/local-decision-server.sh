#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-Proprietary
# Run one experiment command against a private, short-lived llama.cpp process.
set -euo pipefail

: "${MODEL:?Set MODEL to a readable local instruction-tuned GGUF file}"
[[ -r $MODEL && $# -gt 0 ]] || { echo 'Expected a readable GGUF and an experiment command.' >&2; exit 2; }
export KVCS_DECISION_MODEL="${KVCS_DECISION_MODEL:-$(basename -- "$MODEL" .gguf)}"
host=127.0.0.1
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
export KVCS_DECISION_BASE_URL="http://$host:$port/v1"
export NO_PROXY="$host,localhost${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"
server=${LLAMA_SERVER:-llama-server}
context=${DECISION_CONTEXT_SIZE:-8192}
layers=${DECISION_GPU_LAYERS:-all}
"$server" --offline --model "$MODEL" --alias "$KVCS_DECISION_MODEL" \
  --host "$host" --port "$port" --ctx-size "$context" --parallel 1 \
  --gpu-layers "$layers" --reasoning off --log-disable >/dev/null 2>&1 &
server_pid=$!
cleanup() {
  kill "$server_pid" 2>/dev/null || true
  wait "$server_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Confirm that this process survived binding and serves the requested alias.
start=$SECONDS
until curl --noproxy '*' -fsS --max-time 2 "$KVCS_DECISION_BASE_URL/models" 2>/dev/null |
  jq -e --arg model "$KVCS_DECISION_MODEL" 'any(.data[]?; .id == $model)' >/dev/null; do
  if ! kill -0 "$server_pid" 2>/dev/null || (( SECONDS - start >= 90 )); then
    echo 'Local model server failed to become ready within the startup deadline.' >&2
    exit 1
  fi
  sleep 0.25
done
kill -0 "$server_pid"
"$@"
