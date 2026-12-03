# SPDX-License-Identifier: Apache-2.0
"""End-to-end automated LLM extraction, K-5 rejection audit, QA, and append-only repair."""

from __future__ import annotations

import argparse
import difflib
import itertools
import json
import math
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    AuthorKind,
    GraphOp,
    JustificationRef,
    JustificationRelation,
    KvcsRepository,
    OpKind,
    PremiseKind,
    compute_tms_impact_set,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_bench import round2_rag as rag
from kvcs_bench.embeddings import EmbeddingEncoder, LlamaCppEncoder, LlamaEmbeddingConfig
from kvcs_bench.paper_corrections import Record
from kvcs_bench.round2_rag_hosted import (
    DEFAULT_API_BASE,
    DEFAULT_MAX_COST_USD,
    DEFAULT_MODEL,
    _append_jsonl_cache,
    _load_jsonl_cache,
    _strip_json_fence,
    _unit_vector,
    complete_openrouter,
)

DEFAULT_FIXTURE_DIR = Path(os.environ.get("KVCS_ROUND2_FIXTURE", "fixtures/synthetic/round2-rag"))
_MAIN_SCOPE = "scope:main"
_ENTITY_ID = "ent_benchmark"
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I | re.M)

_EXTRACTION_SYSTEM = (
    "You are an information extraction worker building an append-only knowledge graph.\n"
    "Given previously disclosed numbered notes and ONE new target passage [target_id], return a "
    "single JSON object with exact keys:\n"
    '{"evidence_quote": string, "supersedes": [string], "depends_on": [string], '
    '"rationale": string}\n'
    "Rules:\n"
    "1. evidence_quote MUST be an exact verbatim substring copied from [target_id] supporting the "
    "main quantitative observation or correction/dependency claim.\n"
    "2. supersedes: list ONLY earlier passage IDs whose measurement/calibration is directly "
    "replaced or retired by [target_id] (use [] if none; never list independent setups).\n"
    "3. depends_on: list ONLY earlier passage IDs whose measurement/estimate/file [target_id] "
    "explicitly relies on or uses as an input boundary condition (use [] if independent).\n"
    "4. Output JSON only, with no prose outside the JSON object."
)


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = _FENCE_RE.sub("", cleaned).strip()
    return cleaned


def _pr_f1(pred: set[tuple[str, str]], gold: set[tuple[str, str]]) -> dict[str, Any]:
    tp = sorted(pred & gold)
    fp = sorted(pred - gold)
    fn = sorted(gold - pred)
    precision = len(tp) / len(pred) if pred else (1.0 if not gold else 0.0)
    recall = len(tp) / len(gold) if gold else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "predicted": len(pred),
        "gold": len(gold),
        "tp": len(tp),
        "fp": len(fp),
        "fn": len(fn),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "true_positives": [list(x) for x in tp],
        "false_positives": [list(x) for x in fp],
        "false_negatives": [list(x) for x in fn],
    }


def score_extracted_edges(
    extracted_supersedes: list[tuple[str, str]],
    extracted_depends: list[tuple[str, str]],
    annotations: dict[str, Any],
) -> dict[str, Any]:
    """Compare extracted supersedes and depends edges against curated gold annotations."""
    pred_sup = set(extracted_supersedes)
    gold_sup = {(str(a), str(b)) for a, b in annotations["supersedes"]}
    pred_dep = set(extracted_depends)
    gold_dep = {(str(a), str(b)) for a, b in annotations["depends"]}
    pred_all = {("supersedes", a, b) for a, b in pred_sup} | {
        ("depends", a, b) for a, b in pred_dep
    }
    gold_all = {("supersedes", a, b) for a, b in gold_sup} | {
        ("depends", a, b) for a, b in gold_dep
    }
    tp_all = len(pred_all & gold_all)
    p_all = tp_all / len(pred_all) if pred_all else (1.0 if not gold_all else 0.0)
    r_all = tp_all / len(gold_all) if gold_all else 1.0
    f1_all = (2 * p_all * r_all / (p_all + r_all)) if (p_all + r_all) else 0.0
    return {
        "supersedes": _pr_f1(pred_sup, gold_sup),
        "depends": _pr_f1(pred_dep, gold_dep),
        "combined": {
            "predicted": len(pred_all),
            "gold": len(gold_all),
            "tp": tp_all,
            "fp": len(pred_all - gold_all),
            "fn": len(gold_all - pred_all),
            "precision": round(p_all, 4),
            "recall": round(r_all, 4),
            "f1": round(f1_all, 4),
        },
    }


def _build_constrained_ids_response_format(prior_ids: Sequence[str]) -> dict[str, Any]:
    """Build strict JSON Schema closing ``supersedes``/``depends_on`` onto disclosed IDs."""
    sorted_ids = sorted({str(pid) for pid in prior_ids if str(pid)})
    if sorted_ids:
        id_array_schema: dict[str, Any] = {
            "type": "array",
            "items": {"type": "string", "enum": sorted_ids},
        }
    else:
        id_array_schema = {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 0,
        }
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "kvcs_extraction_closed_ids",
            "strict": True,
            "schema": {
                "type": "object",
                "additionalProperties": False,
                "required": ["evidence_quote", "supersedes", "depends_on"],
                "properties": {
                    "evidence_quote": {"type": "string"},
                    "supersedes": id_array_schema,
                    "depends_on": dict(id_array_schema),
                },
            },
        },
    }


def _call_decisions_api(
    *,
    endpoint: str,
    model: str,
    state_text: str,
    questions: Mapping[str, dict[str, Any]],
    wire_format: str = "auto",
    api_key_env: str | None = None,
    bypass_proxy: bool = False,
    timeout_seconds: int = 60,
) -> dict[str, Any]:
    """Call OpenRouter or Gemini Decisions API over stdlib HTTP without kernel-branch imports."""
    fmt = wire_format.strip().lower()
    if fmt == "auto":
        if "generativelanguage.googleapis.com" in endpoint.lower() or "gemini" in model.lower():
            fmt = "gemini"
        else:
            fmt = "openrouter"
    env_name = api_key_env or ("GEMINI_API_KEY" if fmt == "gemini" else "OPENROUTER_API_KEY")
    api_key = os.environ.get(env_name, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing decision API key in environment variable {env_name!r}")

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "kvcs-bench/0.1",
        "Connection": "close",
    }
    if fmt == "gemini":
        headers["x-goog-api-key"] = api_key
        body_dict: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "model": model,
                                    "state": state_text,
                                    "questions": questions,
                                    "response_schema": "decisions_v1",
                                },
                                sort_keys=True,
                            )
                        }
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        }
    else:
        headers["Authorization"] = f"Bearer {api_key}"
        body_dict = {"model": model, "state": state_text, "questions": questions}

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body_dict).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if bypass_proxy
        else urllib.request.build_opener()
    )
    with opener.open(req, timeout=timeout_seconds) as resp:
        raw_obj = json.loads(resp.read().decode("utf-8"))
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Decision response must be a JSON object")
    if isinstance(raw_obj.get("answers"), Mapping):
        return {"answers": dict(raw_obj["answers"]), "model": str(raw_obj.get("model") or model)}
    candidates = raw_obj.get("candidates") or []
    if fmt == "gemini" and candidates:
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        text_blob = "".join(str(p.get("text") or "") for p in parts if isinstance(p, Mapping))
        inner = json.loads(_strip_json_fences(text_blob))
        answers = inner.get("answers") if isinstance(inner.get("answers"), Mapping) else inner
        return {"answers": dict(answers), "model": str(raw_obj.get("modelVersion") or model)}
    raise ValueError("Decision response missing answers mapping")


def _build_extraction_payload(
    target: dict[str, Any],
    prior_disclosed: list[dict[str, Any]],
    *,
    model: str,
    reasoning: str,
    max_tokens: int = 1024,
    constrained_ids: bool = False,
) -> dict[str, Any]:
    context_lines = [f"[{p['id']}; release {p['ordinal']}] {p['text']}" for p in prior_disclosed]
    prior_block = "\n".join(context_lines) if context_lines else "(none disclosed yet)"
    user = (
        f"Current release horizon: {target['ordinal']}\n"
        f"Previously disclosed passages:\n{prior_block}\n\n"
        f"Target passage to extract [{target['id']}]:\n{target['text']}"
    )
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "seed": 17,
        "max_tokens": int(max_tokens),
        "provider": {
            "allow_fallbacks": False,
            "require_parameters": True,
            "data_collection": "deny",
        },
        "messages": [
            {"role": "system", "content": _EXTRACTION_SYSTEM},
            {"role": "user", "content": user},
        ],
    }
    if constrained_ids:
        payload["response_format"] = _build_constrained_ids_response_format(
            [str(p["id"]) for p in prior_disclosed]
        )
    if reasoning == "none":
        payload["reasoning"] = {"enabled": False}
    else:
        payload["reasoning"] = {"effort": reasoning}
    return payload


def _extract_and_stage(
    corpus: list[dict[str, Any]],
    *,
    repo: KvcsRepository,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]],
    model: str,
    reasoning: str,
    max_cost_usd: float,
    disk_cache: dict[str, tuple[str, dict[str, Any]]],
    cache_path: Path | None,
    max_tokens: int = 1024,
    constrained_ids: bool = False,
    fuzzy_id_diagnostics: bool = False,
    decision_endpoint: str | None = None,
    decision_model: str | None = None,
    decision_threshold: float = 0.5,
    decision_wire_format: str = "auto",
    decision_api_key_env: str | None = None,
    decision_bypass_proxy: bool = False,
    decision_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    tms_policy: str = "strict",
) -> dict[str, Any]:
    """Chronologically extract ops over *corpus*, anchor spans strictly, and commit to *repo*."""
    ordered = sorted(corpus, key=lambda r: (int(r["ordinal"]), corpus.index(r)))
    doc_text_parts: list[str] = []
    offsets: dict[str, tuple[int, int]] = {}
    cursor = 0
    for row in ordered:
        txt = str(row["text"])
        offsets[str(row["id"])] = (cursor, cursor + len(txt))
        doc_text_parts.append(txt)
        cursor += len(txt) + 1
    full_doc = "\n".join(doc_text_parts)

    by_ordinal: dict[int, list[dict[str, Any]]] = {}
    for row in ordered:
        by_ordinal.setdefault(int(row["ordinal"]), []).append(row)

    disclosed: list[dict[str, Any]] = []
    disclosed_ids: set[str] = set()
    extracted_supersedes: list[tuple[str, str]] = []
    extracted_depends: list[tuple[str, str]] = []
    rejections: list[dict[str, Any]] = []
    kernel_rejections: list[dict[str, Any]] = []
    extraction_rows: list[dict[str, Any]] = []
    total_cost = 0.0
    total_prompt = 0
    total_completion = 0
    model_calls = 0
    cached_calls = 0
    decision_edges: list[dict[str, Any]] = []
    ordinal_batches: list[tuple[int, int, list[GraphOp], str]] = []

    first_batch = True
    for ordinal in sorted(by_ordinal):
        batch_rows = by_ordinal[ordinal]
        visible_prefix = list(disclosed)
        ops_for_ordinal: list[GraphOp] = []
        if first_batch:
            ops_for_ordinal.extend(
                [
                    GraphOp(
                        OpKind.REGISTER_DOCUMENT,
                        _MAIN_SCOPE,
                        "round2-e2e",
                        {
                            "doc_id": "round2-e2e",
                            "version": "v1",
                            "content_sha256": sha256_hex(full_doc),
                        },
                    ),
                    GraphOp(
                        OpKind.ADD_ENTITY,
                        _MAIN_SCOPE,
                        _ENTITY_ID,
                        {"entity_id": _ENTITY_ID, "entity_type": "OBJECT"},
                    ),
                ]
            )
            first_batch = False

        for row in batch_rows:
            pid = str(row["id"])
            text = str(row["text"])
            payload = _build_extraction_payload(
                row,
                visible_prefix,
                model=model,
                reasoning=reasoning,
                max_tokens=max_tokens,
                constrained_ids=constrained_ids,
            )
            req_sha = rag.sha(rag.canonical(payload))
            if req_sha in disk_cache:
                raw, meta = disk_cache[req_sha]
                cached_calls += 1
            else:
                raw, meta = complete_fn(payload)
                _append_jsonl_cache(cache_path, req_sha, raw, meta)
                disk_cache[req_sha] = (raw, meta)
                model_calls += 1
            usage = meta.get("usage") or {}
            if isinstance(usage.get("cost"), (int, float)):
                total_cost += float(usage["cost"])
            total_prompt += int(usage.get("prompt_tokens") or 0)
            total_completion += int(usage.get("completion_tokens") or 0)
            if total_cost > max_cost_usd:
                raise RuntimeError(
                    f"Extraction cost ${total_cost:.4f} exceeded cap ${max_cost_usd:.2f}"
                )

            parse_err: str | None = None
            parsed: dict[str, Any] = {}
            try:
                candidate = json.loads(_strip_json_fences(raw))
                if not isinstance(candidate, dict):
                    raise ValueError("top-level JSON must be an object")
                parsed = candidate
            except Exception as exc:
                parse_err = str(exc)
                rejections.append(
                    {
                        "passage_id": pid,
                        "ordinal": ordinal,
                        "reason_code": "INVALID_JSON",
                        "detail": parse_err,
                    }
                )

            quote_raw = str(parsed.get("evidence_quote") or "")
            quote_exact = bool(quote_raw) and (quote_raw in text)
            if parse_err is None and not quote_exact:
                rejections.append(
                    {
                        "passage_id": pid,
                        "ordinal": ordinal,
                        "reason_code": "UNGROUNDED_QUOTE",
                        "detail": (
                            "evidence_quote was missing or not an exact substring of target passage"
                        ),
                    }
                )
                # Exercise KvcsRepository.stage_ops with a mismatched span for kernel rejection.
                bad_span = {
                    "doc_id": "round2-e2e",
                    "block_id": pid,
                    "char_start": offsets[pid][0],
                    "char_end": offsets[pid][0] + max(1, len(quote_raw)),
                    "quote_sha256": sha256_hex(quote_raw or "INVALID"),
                }
                bad_stage = repo.stage_ops(
                    [
                        GraphOp(
                            OpKind.ADD_MENTION,
                            _MAIN_SCOPE,
                            "impure_placeholder",
                            {
                                "mention_id": "impure_placeholder",
                                "surface": pid,
                                "mention_kind": "name",
                                "source_span": bad_span,
                            },
                        )
                    ],
                    slot=f"reject-{pid}",
                )
                kernel_rejections.extend(list(bad_stage.rejections))

            p_start, p_end = offsets[pid]
            if quote_exact:
                rel_start = text.index(quote_raw)
                span_start = p_start + rel_start
                span_end = span_start + len(quote_raw)
                span_text = quote_raw
            else:
                span_start = p_start
                span_end = p_end
                span_text = text

            evidence = {
                "doc_id": "round2-e2e",
                "block_id": pid,
                "char_start": span_start,
                "char_end": span_end,
                "quote_sha256": sha256_hex(span_text),
            }

            raw_sup = parsed.get("supersedes") or []
            raw_dep = parsed.get("depends_on") or []
            if not isinstance(raw_sup, list):
                raw_sup = []
            if not isinstance(raw_dep, list):
                raw_dep = []

            valid_deps: list[str] = []
            for dep in raw_dep:
                dep_id = str(dep).strip()
                if dep_id and dep_id in disclosed_ids and dep_id != pid:
                    if dep_id not in valid_deps:
                        valid_deps.append(dep_id)
                elif dep_id:
                    rej: dict[str, Any] = {
                        "passage_id": pid,
                        "ordinal": ordinal,
                        "reason_code": "INVALID_OR_FUTURE_DEPENDENCY",
                        "detail": f"depends_on target {dep_id!r} not previously disclosed",
                    }
                    if fuzzy_id_diagnostics and disclosed_ids:
                        rej["suggested_matches"] = difflib.get_close_matches(
                            dep_id, sorted(disclosed_ids), n=3, cutoff=0.6
                        )
                    rejections.append(rej)

            valid_sups: list[str] = []
            for sup in raw_sup:
                sup_id = str(sup).strip()
                if sup_id and sup_id in disclosed_ids and sup_id != pid:
                    if sup_id not in valid_sups:
                        valid_sups.append(sup_id)
                elif sup_id:
                    rej = {
                        "passage_id": pid,
                        "ordinal": ordinal,
                        "reason_code": "INVALID_OR_FUTURE_SUPERSESSION",
                        "detail": f"supersedes target {sup_id!r} not previously disclosed",
                    }
                    if fuzzy_id_diagnostics and disclosed_ids:
                        rej["suggested_matches"] = difflib.get_close_matches(
                            sup_id, sorted(disclosed_ids), n=3, cutoff=0.6
                        )
                    rejections.append(rej)

            explicit_deps = set(valid_deps)
            if disclosed_ids and (
                decision_fn is not None or (decision_endpoint and decision_model)
            ):
                prior_cands = sorted(disclosed_ids - {pid})
                d_questions: dict[str, dict[str, Any]] = {}
                for cid in prior_cands:
                    d_questions[f"sup_{cid}"] = {
                        "type": "noul",
                        "instructions": f"Does {pid} supersede prior card {cid}?",
                        "criteria": {
                            "true": f"{pid} directly updates or invalidates {cid}.",
                            "false": f"{pid} does not supersede {cid}.",
                        },
                    }
                    d_questions[f"dep_{cid}"] = {
                        "type": "noul",
                        "instructions": f"Does {pid} depend on prior card {cid}?",
                        "criteria": {
                            "true": f"{pid} relies on or builds upon {cid}.",
                            "false": f"{pid} is independent of {cid}.",
                        },
                    }
                state_payload = json.dumps(
                    {
                        "target": {"id": pid, "ordinal": ordinal, "text": text},
                        "prior": [
                            {"id": p["id"], "ordinal": p["ordinal"], "text": p["text"]}
                            for p in visible_prefix
                        ],
                    },
                    sort_keys=True,
                )
                if decision_fn is not None:
                    d_resp = decision_fn(
                        {
                            "model": decision_model or model,
                            "state": state_payload,
                            "questions": d_questions,
                        }
                    )
                else:
                    assert decision_endpoint is not None and decision_model is not None
                    d_resp = _call_decisions_api(
                        endpoint=decision_endpoint,
                        model=decision_model,
                        state_text=state_payload,
                        questions=d_questions,
                        wire_format=decision_wire_format,
                        api_key_env=decision_api_key_env,
                        bypass_proxy=decision_bypass_proxy,
                    )
                answers = d_resp.get("answers") or {}
                for cid in prior_cands:
                    for prefix, target_list, edge_kind in (
                        ("sup_", valid_sups, "supersedes"),
                        ("dep_", valid_deps, "depends_on"),
                    ):
                        ans = answers.get(f"{prefix}{cid}")
                        if isinstance(ans, Mapping) and ans.get("type") == "noul":
                            prob = float(ans["noul"])
                            if (
                                math.isfinite(prob)
                                and 0.0 <= prob <= 1.0
                                and prob >= float(decision_threshold)
                            ):
                                if cid not in target_list:
                                    target_list.append(cid)
                                decision_edges.append(
                                    {
                                        "target_id": pid,
                                        "candidate_id": cid,
                                        "edge_kind": edge_kind,
                                        "probability": prob,
                                    }
                                )

            premises = tuple(
                JustificationRef(
                    PremiseKind.ASSERTION,
                    d,
                    JustificationRelation.DEPENDS_ON
                    if (tms_policy == "strict" or d in explicit_deps)
                    else JustificationRelation.SUPPORTS,
                )
                for d in valid_deps
            )
            ops_for_ordinal.append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    _MAIN_SCOPE,
                    pid,
                    {
                        "assertion_id": pid,
                        "subject_id": _ENTITY_ID,
                        "predicate": "RECORDS",
                        "object_ref": pid,
                        "epistemic_status": "CLAIMED",
                    },
                    evidence=evidence,
                    premise_refs=premises,
                )
            )
            for d in valid_deps:
                extracted_depends.append((d, pid))
            for s in valid_sups:
                extracted_supersedes.append((s, pid))
                ops_for_ordinal.append(
                    GraphOp(
                        OpKind.TRANSITION_ASSERTION,
                        _MAIN_SCOPE,
                        s,
                        {
                            "to_status": "SUPERSEDED",
                            "reason": f"auto-extracted superseded by {pid}",
                        },
                        evidence=evidence,
                    )
                )

            extraction_rows.append(
                {
                    "id": pid,
                    "ordinal": ordinal,
                    "quote_exact_substring": quote_exact,
                    "quote_length": len(quote_raw),
                    "supersedes": valid_sups,
                    "depends_on": valid_deps,
                    "request_sha256": req_sha,
                    "response_sha256": rag.sha(raw.encode("utf-8")),
                }
            )

        stage = repo.stage_ops(ops_for_ordinal, slot=f"ord-{ordinal}")
        if stage.status != "valid":
            kernel_rejections.extend(list(stage.rejections))
            raise RuntimeError(f"Staging failed at ordinal {ordinal}: {stage.rejections}")
        max_end = max(offsets[str(r["id"])][1] for r in batch_rows)
        committed = repo.commit(
            message=f"auto-extract ordinal {ordinal}",
            reveal_ordinal=ordinal,
            reveal_char_end=max_end,
            author_kind=AuthorKind.LLM,
            author_id=model,
            slot=f"ord-{ordinal}",
        )
        ordinal_batches.append((ordinal, max_end, list(ops_for_ordinal), committed.commit_id))
        for row in batch_rows:
            disclosed.append(row)
            disclosed_ids.add(str(row["id"]))

    return {
        "extracted_supersedes": extracted_supersedes,
        "extracted_depends": extracted_depends,
        "decision_edges": decision_edges,
        "rejections": rejections,
        "kernel_rejections": kernel_rejections,
        "rows": extraction_rows,
        "offsets": offsets,
        "ordinal_batches": ordinal_batches,
        "model_calls": model_calls,
        "cached_calls": cached_calls,
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "cost_usd": round(total_cost, 6),
    }


def _repo_views(
    repo: KvcsRepository,
    cards: dict[str, Record],
    horizons: set[int],
    *,
    rev: str | None = None,
    tms_policy: str = "strict",
    needs_review_out: dict[int, list[str]] | None = None,
) -> dict[int, set[str]]:
    target_rev = rev or repo.head_commit().commit_id
    out: dict[int, set[str]] = {}
    for h in sorted(horizons):
        state = project_state(repo, rev=target_rev, max_reveal_ordinal=h, read_only=True)
        retired = {k for k, v in state.assertions.items() if v["epistemic_status"] == "SUPERSEDED"}
        excluded = set(retired)
        review_ids: set[str] = set()
        for root in retired:
            impact = compute_tms_impact_set(
                repo,
                premise_kind="assertion",
                premise_id=root,
                max_reveal_ordinal=h,
                policy=tms_policy,
            )
            if tms_policy == "tiered":
                excluded.update(impact["invalidated_assertion_ids"])
                review_ids.update(impact["needs_review_assertion_ids"])
            else:
                excluded.update(impact["affected_assertion_ids"])
        out[h] = (set(state.assertions) - excluded) & set(cards)
        if needs_review_out is not None:
            needs_review_out[h] = sorted((review_ids - excluded) & set(cards))
    return out


def _qa_over_views(
    *,
    views: dict[int, set[str]],
    questions: list[list[Any]],
    cards: dict[str, Record],
    dense_vecs: list[list[float]],
    protocol: dict[str, Any],
    gold: dict[str, Any],
    model: str,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]],
    disk_cache: dict[str, tuple[str, dict[str, Any]]],
    cache_path: Path | None,
    max_cost_usd: float,
    qa_max_tokens: int = 256,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cost_usd = 0.0
    prompt_tok = 0
    comp_tok = 0
    live = 0
    for i, (qid, h, query) in enumerate(questions):
        dense = {
            k: math.sumprod(dense_vecs[len(cards) + i], dense_vecs[j]) for j, k in enumerate(cards)
        }
        ids = rag.retrieve(query, views[h], cards, dense, protocol, False)
        base_req = rag.request(model, protocol, h, query, ids, cards)
        payload = {
            **base_req,
            "max_tokens": int(qa_max_tokens),
            "seed": 17,
            "reasoning": {"enabled": False},
            "provider": {
                "allow_fallbacks": False,
                "require_parameters": True,
                "data_collection": "deny",
            },
        }
        req_sha = rag.sha(rag.canonical(payload))
        if req_sha in disk_cache:
            raw, meta = disk_cache[req_sha]
            mode = "cached-disk"
        else:
            raw, meta = complete_fn(payload)
            _append_jsonl_cache(cache_path, req_sha, raw, meta)
            disk_cache[req_sha] = (raw, meta)
            mode = "live"
            live += 1
        usage = meta.get("usage") or {}
        if isinstance(usage.get("cost"), (int, float)):
            cost_usd += float(usage["cost"])
        prompt_tok += int(usage.get("prompt_tokens") or 0)
        comp_tok += int(usage.get("completion_tokens") or 0)
        if cost_usd > max_cost_usd:
            raise RuntimeError(f"QA cost ${cost_usd:.4f} exceeded cap ${max_cost_usd:.2f}")
        rows.append(
            {
                "task": qid,
                "horizon": h,
                "context": ids,
                "mode": mode,
                "request_sha256": req_sha,
                "response_sha256": rag.sha(raw.encode("utf-8")),
                **rag.evaluate(_strip_json_fence(raw), ids, qid, h, cards, gold),
            }
        )
    return rows, {
        "totals": rag.totals(rows),
        "live_calls": live,
        "prompt_tokens": prompt_tok,
        "completion_tokens": comp_tok,
        "cost_usd": round(cost_usd, 6),
    }


def run_e2e_extraction(
    data: dict[str, Any],
    *,
    encoder: EmbeddingEncoder,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] = complete_openrouter,
    model: str = DEFAULT_MODEL,
    reasoning: str = "low",
    max_tokens: int = 1024,
    qa_max_tokens: int = 256,
    constrained_ids: bool = False,
    fuzzy_id_diagnostics: bool = False,
    decision_endpoint: str | None = None,
    decision_model: str | None = None,
    decision_threshold: float = 0.5,
    decision_wire_format: str = "auto",
    decision_api_key_env: str | None = None,
    decision_bypass_proxy: bool = False,
    decision_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    tms_policy: str = "strict",
    embedding_query_prefix: str | None = None,
    max_cost_usd: float = DEFAULT_MAX_COST_USD,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Run full chronological extraction, K-5 validation, E2E QA, and append-only repair."""
    if tms_policy not in ("strict", "tiered"):
        raise ValueError(f"Unsupported tms_policy: {tms_policy!r}")
    protocol = data["protocol"]
    cards = {r["id"]: Record(**r) for r in data["corpus"]}
    questions = data["questions"]
    annotations = data["annotations"]
    gold = data["gold"]

    q_prefix = (
        protocol["embedding_query_prefix"]
        if embedding_query_prefix is None
        else embedding_query_prefix
    )
    texts = [r.text for r in cards.values()] + [q_prefix + q for _, _, q in questions]
    vec = [
        _unit_vector(v)
        for batch in itertools.batched(texts, 12, strict=False)
        for v in encoder.encode(batch)
    ]
    if len(vec) != len(texts):
        raise ValueError("Misaligned dense embeddings")

    disk_cache = _load_jsonl_cache(cache_path)
    horizons = {int(h) for _, h, _ in questions}

    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(
            Path(tmp) / "e2e.sqlite", work_id="e2e-extraction", edition_key="r1"
        ) as repo,
    ):
        ext = _extract_and_stage(
            data["corpus"],
            repo=repo,
            complete_fn=complete_fn,
            model=model,
            reasoning=reasoning,
            max_cost_usd=max_cost_usd,
            disk_cache=disk_cache,
            cache_path=cache_path,
            max_tokens=max_tokens,
            constrained_ids=constrained_ids,
            fuzzy_id_diagnostics=fuzzy_id_diagnostics,
            decision_endpoint=decision_endpoint,
            decision_model=decision_model,
            decision_threshold=decision_threshold,
            decision_wire_format=decision_wire_format,
            decision_api_key_env=decision_api_key_env,
            decision_bypass_proxy=decision_bypass_proxy,
            decision_fn=decision_fn,
            tms_policy=tms_policy,
        )
        edge_scores = score_extracted_edges(
            ext["extracted_supersedes"], ext["extracted_depends"], annotations
        )
        pre_needs_review: dict[int, list[str]] = {}
        pre_views = _repo_views(
            repo,
            cards,
            horizons,
            tms_policy=tms_policy,
            needs_review_out=pre_needs_review,
        )
        pre_qa_rows, pre_qa_meta = _qa_over_views(
            views=pre_views,
            questions=questions,
            cards=cards,
            dense_vecs=vec,
            protocol=protocol,
            gold=gold,
            model=model,
            complete_fn=complete_fn,
            disk_cache=disk_cache,
            cache_path=cache_path,
            max_cost_usd=max_cost_usd,
            qa_max_tokens=qa_max_tokens,
        )

        # Append-only error repair micro-benchmark:
        # Branch from the first erroneous ordinal without altering main, commit repairs at their
        # true disclosure ordinals, and replay later commits onto the curator-repair branch.
        commits_before = repo.list_commits(rev="refs/heads/main")
        before_hashes = [(c.commit_id, c.manifest_hash) for c in commits_before]
        gold_sup = {(str(a), str(b)) for a, b in annotations["supersedes"]}
        gold_dep = {(str(a), str(b)) for a, b in annotations["depends"]}
        pred_sup = set(ext["extracted_supersedes"])
        pred_dep = set(ext["extracted_depends"])
        missing_sup = sorted(gold_sup - pred_sup)
        missing_dep = sorted(gold_dep - pred_dep)
        false_sup = sorted(pred_sup - gold_sup)
        false_dep = sorted(pred_dep - gold_dep)

        ops_by_ord: dict[int, list[GraphOp]] = {}
        synthetic_injected_repair = False
        repaired_mode = "real_extraction_errors"
        for src, dst in missing_sup:
            p_start, p_end = ext["offsets"][dst]
            ops_by_ord.setdefault(cards[dst].ordinal, []).append(
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    _MAIN_SCOPE,
                    src,
                    {
                        "to_status": "SUPERSEDED",
                        "reason": f"human append repair: {dst} supersedes {src}",
                    },
                    evidence={
                        "doc_id": "round2-e2e",
                        "block_id": dst,
                        "char_start": p_start,
                        "char_end": p_end,
                        "quote_sha256": sha256_hex(cards[dst].text),
                    },
                )
            )
        for src, dst in missing_dep:
            p_start, p_end = ext["offsets"][dst]
            ops_by_ord.setdefault(cards[dst].ordinal, []).append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    _MAIN_SCOPE,
                    dst,
                    {
                        "assertion_id": dst,
                        "subject_id": _ENTITY_ID,
                        "predicate": "RECORDS",
                        "object_ref": dst,
                        "epistemic_status": "CLAIMED",
                    },
                    evidence={
                        "doc_id": "round2-e2e",
                        "block_id": dst,
                        "char_start": p_start,
                        "char_end": p_end,
                        "quote_sha256": sha256_hex(cards[dst].text),
                    },
                    premise_refs=(JustificationRef(PremiseKind.ASSERTION, src),),
                )
            )
        for src, dst in false_sup:
            p_start, p_end = ext["offsets"][dst]
            ops_by_ord.setdefault(cards[dst].ordinal, []).append(
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    _MAIN_SCOPE,
                    src,
                    {
                        "to_status": "CLAIMED",
                        "reason": "human append repair: restore falsely superseded",
                    },
                    evidence={
                        "doc_id": "round2-e2e",
                        "block_id": dst,
                        "char_start": p_start,
                        "char_end": p_end,
                        "quote_sha256": sha256_hex(cards[dst].text),
                    },
                )
            )
        if not ops_by_ord:
            synthetic_injected_repair = True
            repaired_mode = "synthetic_fault_injection"
            first_id = str(data["corpus"][0]["id"])
            p_start, p_end = ext["offsets"][first_id]
            ops_by_ord[cards[first_id].ordinal] = [
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    _MAIN_SCOPE,
                    first_id,
                    {"to_status": "CLAIMED", "reason": "human append repair verification"},
                    evidence={
                        "doc_id": "round2-e2e",
                        "block_id": first_id,
                        "char_start": p_start,
                        "char_end": p_end,
                        "quote_sha256": sha256_hex(cards[first_id].text),
                    },
                )
            ]

        min_err_ord = min(ops_by_ord)
        batches: list[tuple[int, int, list[GraphOp], str]] = ext["ordinal_batches"]
        anchor_commit_id = next(cid for o, _, _, cid in batches if o == min_err_ord)
        repo.create_branch("curator-repair", from_rev=anchor_commit_id)
        repair_ops_count = sum(len(v) for v in ops_by_ord.values())

        # Commit repair ops at min_err_ord, then append subsequent ordinals cleanly.
        repair_stage = repo.stage_ops(
            ops_by_ord[min_err_ord], slot="human-repair", branch_name="curator-repair"
        )
        if repair_stage.status != "valid":
            raise RuntimeError(f"Repair staging failed: {repair_stage.rejections}")
        anchor_char = max(
            end for pid, (_, end) in ext["offsets"].items() if cards[pid].ordinal <= min_err_ord
        )
        repair_commit = repo.commit(
            message=f"append-only extraction repair @ ord {min_err_ord}",
            reveal_ordinal=min_err_ord,
            reveal_char_end=anchor_char,
            author_kind=AuthorKind.HUMAN,
            author_id="curator",
            branch_name="curator-repair",
            slot="human-repair",
        )
        for o, m_end, orig_ops, _ in batches:
            if o <= min_err_ord:
                continue
            combined_ops = list(orig_ops) + ops_by_ord.get(o, [])
            st_re = repo.stage_ops(
                combined_ops, slot=f"repair-ord-{o}", branch_name="curator-repair"
            )
            if st_re.status != "valid":
                raise RuntimeError(f"Replay stage failed at ord {o}: {st_re.rejections}")
            repo.commit(
                message=f"replay+repair @ ord {o}",
                reveal_ordinal=o,
                reveal_char_end=m_end,
                author_kind=AuthorKind.HUMAN,
                author_id="curator",
                branch_name="curator-repair",
                slot=f"repair-ord-{o}",
            )

        commits_after_main = repo.list_commits(rev="refs/heads/main")
        after_hashes = [(c.commit_id, c.manifest_hash) for c in commits_after_main]
        commits_after_branch = repo.list_commits(rev="refs/heads/curator-repair")
        doctor = run_doctor(repo)

        post_needs_review: dict[int, list[str]] = {}
        post_views = _repo_views(
            repo,
            cards,
            horizons,
            rev="refs/heads/curator-repair",
            tms_policy=tms_policy,
            needs_review_out=post_needs_review,
        )
        post_qa_rows, post_qa_meta = _qa_over_views(
            views=post_views,
            questions=questions,
            cards=cards,
            dense_vecs=vec,
            protocol=protocol,
            gold=gold,
            model=model,
            complete_fn=complete_fn,
            disk_cache=disk_cache,
            cache_path=cache_path,
            max_cost_usd=max_cost_usd,
            qa_max_tokens=qa_max_tokens,
        )

    total_cost = ext["cost_usd"] + pre_qa_meta["cost_usd"] + post_qa_meta["cost_usd"]
    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "model": model,
        "extraction_reasoning": reasoning,
        "max_tokens": int(max_tokens),
        "qa_max_tokens": int(qa_max_tokens),
        "constrained_ids": constrained_ids,
        "fuzzy_id_diagnostics": fuzzy_id_diagnostics,
        "decision_model": decision_model,
        "decision_threshold": float(decision_threshold),
        "tms_policy": tms_policy,
        "needs_review_by_horizon": {str(h): ids for h, ids in sorted(pre_needs_review.items())},
        "embedding": encoder.provenance(),
        "extraction": {
            "passages": len(data["corpus"]),
            "quote_exact_substrings": sum(r["quote_exact_substring"] for r in ext["rows"]),
            "k5_rejections_count": len(ext["rejections"]),
            "kernel_rejections_count": len(ext["kernel_rejections"]),
            "decision_edges_count": len(ext["decision_edges"]),
            "decision_edges": ext["decision_edges"],
            "rejections": ext["rejections"],
            "kernel_rejections": ext["kernel_rejections"],
            "edge_scores": edge_scores,
            "model_calls": ext["model_calls"],
            "cached_calls": ext["cached_calls"],
            "prompt_tokens": ext["prompt_tokens"],
            "completion_tokens": ext["completion_tokens"],
            "cost_usd": ext["cost_usd"],
            "per_passage": ext["rows"],
        },
        "e2e_qa_pre_repair": {
            "arm": "hybrid/kvcs-auto-extracted",
            "summary": pre_qa_meta["totals"],
            "live_calls": pre_qa_meta["live_calls"],
            "prompt_tokens": pre_qa_meta["prompt_tokens"],
            "completion_tokens": pre_qa_meta["completion_tokens"],
            "cost_usd": pre_qa_meta["cost_usd"],
            "decisions": pre_qa_rows,
        },
        "append_only_repair": {
            "mode": repaired_mode,
            "synthetic_injected_repair": synthetic_injected_repair,
            "missing_supersedes_repaired": [list(x) for x in missing_sup],
            "missing_depends_repaired": [list(x) for x in missing_dep],
            "false_supersedes_repaired": [list(x) for x in false_sup],
            "false_depends_unrepaired_note": [list(x) for x in false_dep],
            "repair_ops_count": repair_ops_count,
            "repair_branch": "curator-repair",
            "repair_commit_id": repair_commit.commit_id,
            "commits_before": len(commits_before),
            "commits_after": len(commits_after_branch),
            "main_commits_after": len(commits_after_main),
            "prior_commits_preserved_verbatim": before_hashes == after_hashes,
            "doctor_ok": doctor.ok,
            "doctor_checked_commits": doctor.checked_commits,
            "post_repair_summary": post_qa_meta["totals"],
            "post_repair_live_calls": post_qa_meta["live_calls"],
            "post_repair_cost_usd": post_qa_meta["cost_usd"],
            "post_repair_decisions": post_qa_rows,
        },
        "total_cost_usd": round(total_cost, 6),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for end-to-end automated extraction benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, default=DEFAULT_FIXTURE_DIR)
    parser.add_argument("--embedding-model", type=Path, required=True)
    parser.add_argument("--embedding-pooling", choices=("last", "mean", "cls"), default="last")
    parser.add_argument("--embedding-gpu-layers", default="all")
    parser.add_argument("--embedding-query-prefix", default=None)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fallback-model", default=None)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument(
        "--reasoning",
        choices=("none", "low", "medium", "high"),
        default="low",
    )
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--qa-max-tokens", type=int, default=256)
    parser.add_argument("--constrained-ids", action="store_true")
    parser.add_argument("--fuzzy-id-diagnostics", action="store_true")
    parser.add_argument("--decision-endpoint", default=None)
    parser.add_argument("--decision-model", default=None)
    parser.add_argument("--decision-threshold", type=float, default=0.5)
    parser.add_argument("--decision-wire-format", default="auto")
    parser.add_argument("--decision-api-key-env", default=None)
    parser.add_argument("--tms-policy", choices=("strict", "tiered"), default="strict")
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST_USD)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args(argv)

    data = {
        key: json.loads((args.fixture_dir / f"{key}.json").read_bytes())
        for key in ("corpus", "questions", "annotations", "gold", "protocol")
    }
    encoder = LlamaCppEncoder(
        LlamaEmbeddingConfig(
            args.embedding_model,
            pooling=args.embedding_pooling,
            gpu_layers=args.embedding_gpu_layers,
        )
    )
    report = run_e2e_extraction(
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
        qa_max_tokens=args.qa_max_tokens,
        constrained_ids=args.constrained_ids,
        fuzzy_id_diagnostics=args.fuzzy_id_diagnostics,
        decision_endpoint=args.decision_endpoint,
        decision_model=args.decision_model,
        decision_threshold=args.decision_threshold,
        decision_wire_format=args.decision_wire_format,
        decision_api_key_env=args.decision_api_key_env,
        tms_policy=args.tms_policy,
        embedding_query_prefix=args.embedding_query_prefix,
        max_cost_usd=args.max_cost_usd,
        cache_path=args.cache,
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "edge_scores": report["extraction"]["edge_scores"]["combined"],
                "k5_rejections": report["extraction"]["k5_rejections_count"],
                "pre_repair": report["e2e_qa_pre_repair"]["summary"],
                "post_repair": report["append_only_repair"]["post_repair_summary"],
                "doctor_ok": report["append_only_repair"]["doctor_ok"],
                "total_cost_usd": report["total_cost_usd"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
