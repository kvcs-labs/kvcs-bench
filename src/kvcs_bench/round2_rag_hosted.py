# SPDX-License-Identifier: Apache-2.0
"""Hosted OpenRouter 7-arm RAG comparison on the frozen Round 2 measurement corpus."""

from __future__ import annotations

import argparse
import http.client
import itertools
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kvcs_bench import round2_rag as rag
from kvcs_bench.embeddings import (
    EmbeddingEncoder,
    LlamaCppEncoder,
    LlamaEmbeddingConfig,
    _unit_vector,
)
from kvcs_bench.paper_corrections import Record

DEFAULT_API_BASE = os.environ.get("OPENROUTER_API_BASE", "https://openrouter.ai/api/v1")
DEFAULT_MODEL = os.environ.get("KVCS_OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash-1017")
DEFAULT_MAX_COST_USD = 1.00
ARMS = (
    "hybrid/unfiltered",
    "hybrid/cutoff",
    "hybrid/kvcs",
    "hybrid/table",
    "graph/cutoff",
    "graph/kvcs",
    "graph/table",
)


_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.I | re.S)


def _strip_json_fence(raw: str) -> str:
    """Unwrap an optional outer markdown JSON code fence before strict evaluation."""
    match = _JSON_FENCE_RE.fullmatch(raw.strip())
    return match.group(1) if match else raw


def _opener() -> urllib.request.OpenerDirector:
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("NETWORK_PROXY")
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    return urllib.request.build_opener()


def _resolve_api_key_env(api_base: str, api_key_env: str | None = None) -> str:
    """Resolve API key env var from explicit override or gateway base URL."""
    if api_key_env and api_key_env.strip():
        return api_key_env.strip()
    base_lower = api_base.lower()
    if "302.ai" in base_lower or "302ai.cn" in base_lower:
        return "AI302_API_KEY"
    return "OPENROUTER_API_KEY"


def _prepare_wire_payload(payload: dict[str, Any], api_base: str) -> dict[str, Any]:
    """Return wire payload stripped of OpenRouter-only keys for non-OpenRouter gateways."""
    wire = dict(payload)
    if "openrouter.ai" not in api_base.lower():
        wire.pop("provider", None)
        reasoning = wire.get("reasoning")
        if isinstance(reasoning, dict) and reasoning == {"enabled": False}:
            wire.pop("reasoning", None)
    return wire


def complete_openrouter(
    payload: dict[str, Any],
    *,
    api_base: str = DEFAULT_API_BASE,
    api_key_env: str | None = None,
    fallback_model: str | None = None,
    timeout: int = 60,
    max_rate_retries: int = 5,
) -> tuple[str, dict[str, Any]]:
    """Dispatch one chat completion request across OpenRouter or OpenAI-compatible gateways."""
    env_name = _resolve_api_key_env(api_base, api_key_env)
    key = os.environ.get(env_name, "").strip()
    if not key:
        raise RuntimeError(f"{env_name} is not set")
    url = f"{api_base.rstrip('/')}/chat/completions"
    primary_model = str(payload["model"])
    fallback = fallback_model.strip() if fallback_model and fallback_model.strip() else None
    if fallback == primary_model:
        fallback = None

    last_model: str | None = None
    data_bytes = b""
    active_model = primary_model
    for attempt in range(max_rate_retries + 1):
        active_model = primary_model if (fallback is None or attempt < 2) else fallback
        if active_model != last_model:
            candidate_payload = (
                payload if active_model == primary_model else {**payload, "model": active_model}
            )
            wire_payload = _prepare_wire_payload(candidate_payload, api_base)
            data_bytes = json.dumps(wire_payload, ensure_ascii=True).encode("utf-8")
            last_model = active_model
        req = urllib.request.Request(
            url,
            data=data_bytes,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Connection": "close",
            },
            method="POST",
        )
        try:
            with _opener().open(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            if exc.code in {429, 502, 503, 504} and attempt < max_rate_retries:
                time.sleep(min(30.0, 2.0 * (2**attempt)))
                continue
            raise
        except TimeoutError, urllib.error.URLError, http.client.HTTPException, OSError:
            if attempt < max_rate_retries:
                time.sleep(min(15.0, 2.0 * (2**attempt)))
                continue
            raise
    time.sleep(0.25)
    if body.get("model") != active_model:
        raise RuntimeError(f"Returned model mismatch: {body.get('model')}")
    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content")
    if not isinstance(content, str):
        raise RuntimeError("Missing completion content")
    return content, {
        "usage": body.get("usage") or {},
        "finish_reason": choice.get("finish_reason"),
        "served_model": active_model,
        "used_fallback": active_model != primary_model,
    }


def _summarize_arms(rows: list[dict[str, Any]]) -> dict[str, Any]:
    arms = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    overall = {a: rag.totals(rs) for a, rs in arms.items()}
    by_category = {
        cat: {a: rag.totals([r for r in rs if r["category"] == cat]) for a, rs in arms.items()}
        for cat in sorted({r["category"] for r in rows})
    }
    paired = {}
    for a, b in itertools.combinations(ARMS, 2):
        aa = {r["task"]: r for r in arms[a]}
        bb = {r["task"]: r for r in arms[b]}
        wins = [k for k in aa if bb[k]["correct"] and not aa[k]["correct"]]
        losses = [k for k in aa if aa[k]["correct"] and not bb[k]["correct"]]
        paired[f"{a} -> {b}"] = {
            "n": len(aa),
            "gained": wins,
            "lost": losses,
            "net": len(wins) - len(losses),
            "same_request": sum(aa[k]["request_sha256"] == bb[k]["request_sha256"] for k in aa),
        }
    return {"overall": overall, "category": by_category, "paired": paired}


def _load_jsonl_cache(cache_path: Path | None) -> dict[str, tuple[str, dict[str, Any]]]:
    entries: dict[str, tuple[str, dict[str, Any]]] = {}
    if cache_path is None or not cache_path.exists():
        return entries
    for line in cache_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        entries[str(rec["request_sha256"])] = (str(rec["content"]), dict(rec["meta"]))
    return entries


def _append_jsonl_cache(
    cache_path: Path | None, req_sha: str, content: str, meta: dict[str, Any]
) -> None:
    if cache_path is None:
        return
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {"request_sha256": req_sha, "content": content, "meta": meta}, ensure_ascii=True
            )
            + "\n"
        )


def run_hosted_round2_rag(
    data: dict[str, Any],
    *,
    encoder: EmbeddingEncoder,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] = complete_openrouter,
    model: str = DEFAULT_MODEL,
    reasoning: str = "none",
    max_tokens: int = 256,
    max_cost_usd: float = DEFAULT_MAX_COST_USD,
    freeze_meta: dict[str, Any] | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate all 7 RAG arms over *data* using *encoder* and *complete_fn*."""
    if reasoning not in ("none", "low", "medium", "high"):
        raise ValueError(f"Unsupported reasoning effort: {reasoning!r}")
    p = data["protocol"]
    cards = {r["id"]: Record(**r) for r in data["corpus"]}
    questions = data["questions"]
    views = rag.projected_views(cards, data["annotations"], {h for _, h, _ in questions})
    all_ids = set(cards.keys())
    for h in views:
        views[h]["unfiltered"] = all_ids
        views[h]["cutoff"] = views[h]["raw"]

    texts = [r.text for r in cards.values()] + [
        p["embedding_query_prefix"] + q for _, _, q in questions
    ]
    started = datetime.now(UTC).isoformat()
    vec = [
        _unit_vector(v)
        for batch in itertools.batched(texts, 12, strict=False)
        for v in encoder.encode(batch)
    ]
    if len(vec) != len(texts) or len({len(v) for v in vec}) != 1:
        raise ValueError("Misaligned dense vectors")

    disk_cache = _load_jsonl_cache(cache_path)
    cache: dict[bytes, tuple[str, dict[str, Any], str]] = {}
    rows: list[dict[str, Any]] = []
    cumulative_cost = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0

    for i, (qid, h, query) in enumerate(questions):
        dense = {k: math.sumprod(vec[len(cards) + i], vec[j]) for j, k in enumerate(cards)}
        for arm in ARMS:
            method, view = arm.split("/")
            ids = rag.retrieve(query, views[h][view], cards, dense, p, method == "graph")
            base_req = rag.request(model, p, h, query, ids, cards)
            payload = {
                **base_req,
                "max_tokens": int(max_tokens),
                "seed": 17,
                "reasoning": ({"enabled": False} if reasoning == "none" else {"effort": reasoning}),
                "provider": {
                    "allow_fallbacks": False,
                    "require_parameters": True,
                    "data_collection": "deny",
                },
            }
            body = rag.canonical(payload)
            req_sha = rag.sha(body)
            if body not in cache:
                if req_sha in disk_cache:
                    raw, meta = disk_cache[req_sha]
                    mode = "cached-disk"
                else:
                    raw, meta = complete_fn(payload)
                    _append_jsonl_cache(cache_path, req_sha, raw, meta)
                    disk_cache[req_sha] = (raw, meta)
                    mode = "live"
                cache[body] = (raw, meta, arm)
                usage = meta.get("usage") or {}
                cost = usage.get("cost")
                if isinstance(cost, (int, float)):
                    cumulative_cost += float(cost)
                total_prompt_tokens += int(usage.get("prompt_tokens") or 0)
                total_completion_tokens += int(usage.get("completion_tokens") or 0)
                if cumulative_cost > max_cost_usd:
                    raise RuntimeError(
                        f"Cumulative cost ${cumulative_cost:.4f} exceeded cap ${max_cost_usd:.2f}"
                    )
            else:
                raw, meta, _ = cache[body]
                mode = "identical-replay"

            rows.append(
                {
                    "task": qid,
                    "horizon": h,
                    "arm": arm,
                    "context": ids,
                    "request_sha256": req_sha,
                    "response_sha256": rag.sha(raw.encode()),
                    "mode": mode,
                    "origin_arm": cache[body][2],
                    **meta,
                    **rag.evaluate(_strip_json_fence(raw), ids, qid, h, cards, data["gold"]),
                }
            )

    return {
        "freeze": freeze_meta,
        "started_utc": started,
        "finished_utc": datetime.now(UTC).isoformat(),
        "answer_model": model,
        "reasoning": reasoning,
        "max_tokens": int(max_tokens),
        "embedding": encoder.provenance(),
        "model_calls": len(cache),
        "identical_replays": len(rows) - len(cache),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_cost_usd": round(cumulative_cost, 6),
        "paired_tasks": len(questions),
        "arms": list(ARMS),
        "summary": _summarize_arms(rows),
        "decisions": rows,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for the hosted 7-arm Round 2 RAG benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedding-model", type=Path, required=True)
    parser.add_argument("--embedding-gpu-layers", default="all")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fallback-model", default=None)
    parser.add_argument(
        "--reasoning",
        choices=("none", "low", "medium", "high"),
        default="none",
    )
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST_USD)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args(argv)

    lock = rag.frozen()
    data = rag.inputs()
    encoder = LlamaCppEncoder(
        LlamaEmbeddingConfig(args.embedding_model, gpu_layers=args.embedding_gpu_layers)
    )
    if encoder.provenance()["model_sha256"] != data["protocol"]["embedding_model_sha256"]:
        raise ValueError("Embedding weights do not match freeze")
    report = run_hosted_round2_rag(
        data,
        encoder=encoder,
        complete_fn=lambda p: complete_openrouter(
            p,
            api_base=args.api_base,
            api_key_env=args.api_key_env,
            fallback_model=args.fallback_model,
        ),
        model=args.model,
        reasoning=args.reasoning,
        max_tokens=args.max_tokens,
        max_cost_usd=args.max_cost_usd,
        freeze_meta=lock,
        cache_path=args.cache,
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "model": report["answer_model"],
                "paired_tasks": report["paired_tasks"],
                "model_calls": report["model_calls"],
                "identical_replays": report["identical_replays"],
                "total_cost_usd": report["total_cost_usd"],
                "overall": report["summary"]["overall"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
