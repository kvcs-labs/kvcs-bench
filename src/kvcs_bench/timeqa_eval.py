# SPDX-License-Identifier: Apache-2.0
"""Hosted QA evaluation on BSD-3-Clause TimeQA (Easy and Hard kept strictly separate)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.request import ProxyHandler, Request, build_opener

from kvcs_core import (
    AuthorKind,
    GraphOp,
    KvcsRepository,
    OpKind,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_bench.embeddings import (
    EmbeddingEncoder,
    LlamaCppEncoder,
    LlamaEmbeddingConfig,
    _unit_vector,
)
from kvcs_bench.paper_corrections import Record, _rank
from kvcs_bench.round2_rag_hosted import (
    DEFAULT_API_BASE,
    DEFAULT_MAX_COST_USD,
    DEFAULT_MODEL,
    _append_jsonl_cache,
    _load_jsonl_cache,
    complete_openrouter,
)

ARMS = ("global-bm25", "kvcs-valid-time-bm25", "matched-table-bm25")
_YEAR_RE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")
_SINCE_RE = re.compile(r"\b(?:since|after|from)\s+(?:[A-Za-z]+\s+)?(1[0-9]{3}|20[0-9]{2})\b", re.I)
_BEFORE_RE = re.compile(
    r"\b(?:before|until|prior to)\s+(?:[A-Za-z]+\s+)?(1[0-9]{3}|20[0-9]{2})\b", re.I
)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I | re.M)
_ARTICLES_RE = re.compile(r"\b(a|an|the)\b", re.I)
_PUNCT_RE = re.compile(r"[^\w\s]")
_WS_RE = re.compile(r"\s+")

_SYSTEM_PROMPT = (
    "Answer the temporal question using ONLY the provided Wikipedia passages.\n"
    "Pay strict attention to the exact year or date interval requested.\n"
    "If the passages do not contain an answer valid for the requested time period, return "
    '{"answer": "ABSTAIN"}.\n'
    'Otherwise return ONLY: {"answer": "<exact entity, team, organization, role, or place>"}.'
)


def _normalize_answer(text: str) -> str:
    low = _PUNCT_RE.sub(" ", text.lower())
    low = _ARTICLES_RE.sub(" ", low)
    return _WS_RE.sub(" ", low).strip()


def _token_f1(pred: str, gold: str) -> float:
    p_toks = _normalize_answer(pred).split()
    g_toks = _normalize_answer(gold).split()
    if not p_toks and not g_toks:
        return 1.0
    if not p_toks or not g_toks:
        return 0.0
    common = sum((Counter(p_toks) & Counter(g_toks)).values())
    if common == 0:
        return 0.0
    prec = common / len(p_toks)
    rec = common / len(g_toks)
    return (2 * prec * rec) / (prec + rec)


def score_timeqa_prediction(pred: str, targets: list[str]) -> tuple[bool, float]:
    """Return normalized exact match and max token F1 against TimeQA *targets*."""
    unanswerable = targets == [""] or all(t == "" for t in targets)
    is_abstain = _normalize_answer(pred) in {"abstain", "unknown", "none", "n a", ""}
    if unanswerable:
        return (is_abstain, 1.0 if is_abstain else 0.0)
    if is_abstain:
        return (False, 0.0)
    np = _normalize_answer(pred)
    em = any(np == _normalize_answer(t) for t in targets if t)
    f1 = max((_token_f1(pred, t) for t in targets if t), default=0.0)
    return (em, f1)


def parse_query_as_of(question: str) -> str | None:
    """Extract a representative ISO mid-year date for the temporal query."""
    years = [int(y) for y in _YEAR_RE.findall(question)]
    if not years:
        return None
    if len(years) >= 2:
        mid = (min(years) + max(years)) // 2
        return f"{mid:04d}-06-15"
    y = years[0]
    if re.search(rf"\b(?:after|since)\s+(?:[A-Za-z]+\s+)?{y}\b", question, re.I):
        return f"{min(y + 1, 2099):04d}-06-15"
    if re.search(rf"\b(?:before|prior to)\s+(?:[A-Za-z]+\s+)?{y}\b", question, re.I):
        return f"{max(y - 1, 1000):04d}-06-15"
    return f"{y:04d}-06-15"


def parse_query_interval(question: str) -> tuple[str | None, str | None]:
    """Extract a half-open ISO date interval [q_start, q_end) for *question*."""
    years = [int(y) for y in _YEAR_RE.findall(question)]
    if not years:
        return None, None
    if len(years) >= 2:
        return f"{min(years):04d}-01-01", f"{max(years) + 1:04d}-01-01"
    y = years[0]
    has_since = bool(_SINCE_RE.search(question))
    has_before = bool(_BEFORE_RE.search(question))
    if has_since and not has_before:
        return f"{y:04d}-01-01", None
    if has_before and not has_since:
        return None, f"{y + 1:04d}-01-01"
    return f"{y:04d}-01-01", f"{y + 1:04d}-01-01"


class LlamaServerEmbeddingClient:
    """Loopback HTTP client speaking OpenAI-compatible ``/v1/embeddings`` to llama-server."""

    def __init__(self, server_url: str, *, query_prefix: str = "", timeout: int = 120) -> None:
        clean = server_url.rstrip("/")
        if not (clean.startswith("http://127.0.0.1:") or clean.startswith("http://localhost:")):
            raise ValueError(
                "embedding server URL must bind loopback (http://127.0.0.1:<port> or localhost)"
            )
        self._endpoint = f"{clean}/v1/embeddings"
        self._query_prefix = query_prefix
        self._timeout = int(timeout)
        self._opener = build_opener(ProxyHandler({}))
        self._dimensions: int | None = None

    def encode(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Encode input texts cleanly via local llama-server without HTTP proxy."""
        if not texts:
            return []
        clean_texts = [t.strip()[:2800] if t.strip() else "empty" for t in texts]
        if self._query_prefix and len(clean_texts) >= 1:
            clean_texts[0] = f"{self._query_prefix}{clean_texts[0]}"
        payload = json.dumps({"input": clean_texts}).encode("utf-8")
        req = Request(
            self._endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self._opener.open(req, timeout=self._timeout) as resp:
            rows = json.loads(resp.read().decode("utf-8"))["data"]
        rows.sort(key=lambda row: int(row["index"]))
        if len(rows) != len(clean_texts):
            raise RuntimeError("llama-server /v1/embeddings returned misaligned batch count")
        vectors = [[float(x) for x in row["embedding"]] for row in rows]
        if self._dimensions is None and vectors:
            self._dimensions = len(vectors[0])
        return vectors

    def provenance(self) -> dict[str, object]:
        """Describe loopback embedding server endpoint without source text."""
        return {
            "backend": "llama-server-http",
            "endpoint": self._endpoint,
            "dimensions": self._dimensions,
            "query_prefix_used": bool(self._query_prefix),
        }


def _interval_overlaps(
    ef: str | None,
    et: str | None,
    q_start: str | None,
    q_end: str | None,
) -> bool:
    if ef is None and et is None:
        return False
    if q_start is not None and et is not None and et <= q_start:
        return False
    return not (q_end is not None and ef is not None and ef >= q_end)


def _rank_candidates(
    pool: list[Record],
    question: str,
    top_k: int,
    *,
    dense_by_id: dict[str, float] | None = None,
    tier1_ids: set[str] | None = None,
) -> list[Record]:
    if not pool:
        return []
    if dense_by_id is None and tier1_ids is None:
        return _rank(pool, question, top_k)

    rec_map = {r.id: r for r in pool}
    bm25_order = [r.id for r in _rank(pool, question, len(pool))]
    scores: Counter[str] = Counter()
    for rank, pid in enumerate(bm25_order, 1):
        scores[pid] += 1.0 / (60 + rank)
    if dense_by_id is not None:
        dense_order = sorted(rec_map, key=lambda pid: (-dense_by_id[pid], pid))
        for rank, pid in enumerate(dense_order, 1):
            scores[pid] += 1.0 / (60 + rank)
    if tier1_ids is not None:
        for rank, pid in enumerate(bm25_order, 1):
            if pid in tier1_ids:
                scores[pid] += 1.0 / (60 + rank)
        for pid in tier1_ids:
            if pid in rec_map and pid not in scores:
                scores[pid] += 1.0 / (60 + len(pool) + 1)

    ordered = sorted(
        (pid for pid in rec_map if scores[pid] > 0),
        key=lambda pid: (-scores[pid], pid),
    )
    if not ordered:
        t1 = sorted(pid for pid in rec_map if tier1_ids and pid in tier1_ids)
        t2 = sorted(pid for pid in rec_map if not tier1_ids or pid not in tier1_ids)
        ordered = t1 + t2
    return [rec_map[pid] for pid in ordered[:top_k]]


def parse_paragraph_interval(text: str) -> tuple[str | None, str | None]:
    """Extract conservative valid-time bounds [from, to) from paragraph prose."""
    years = [int(y) for y in _YEAR_RE.findall(text)]
    if not years:
        return None, None
    min_y, max_y = min(years), max(years)
    # Single-sided cue when only one year appears.
    if len(years) == 1:
        if _SINCE_RE.search(text) and not _BEFORE_RE.search(text):
            return f"{min_y:04d}-01-01", None
        if _BEFORE_RE.search(text) and not _SINCE_RE.search(text):
            return None, f"{min_y + 1:04d}-01-01"
    return f"{min_y:04d}-01-01", f"{max_y + 1:04d}-01-01"


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize_opt_iso_date(val: Any) -> str | None:
    if val is None or val == "":
        return None
    s = str(val).strip()
    if re.fullmatch(r"\d{4}", s):
        s = f"{s}-01-01"
    if not _ISO_DATE_RE.match(s):
        return None
    return s


def _extract_llm_intervals(
    item: dict[str, Any],
    base_intervals: dict[str, tuple[str | None, str | None]],
    *,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]],
    model: str,
    max_tokens: int,
    mem_cache: dict[str, tuple[str, dict[str, Any]]],
    disk_cache: dict[str, tuple[str, dict[str, Any]]],
    cache_path: Path | None,
) -> tuple[dict[str, tuple[str | None, str | None]], int, int, float, int]:
    """Use LLM to infer missing valid-time year bounds when regex returns (None, None)."""
    missing_pids = [pid for pid, bounds in base_intervals.items() if bounds == (None, None)]
    if not missing_pids:
        return dict(base_intervals), 0, 0, 0.0, 0

    lines = [
        f"[p{idx:03d}] {p['title']}: {p['text']} (regex={base_intervals[f'p{idx:03d}']})"
        for idx, p in enumerate(item["paragraphs"])
    ]
    prompt = (
        "Infer valid-time ISO date intervals [effective_from, effective_to) for passages "
        f"missing regex dates: {missing_pids}.\n"
        'Return JSON ONLY: {"intervals": {"<id>": ["YYYY-01-01" | null, "YYYY-01-01" | null]}}.\n\n'
        + "\n".join(lines)
    )
    payload = {
        "model": model,
        "temperature": 0,
        "seed": 17,
        "max_tokens": max(128, int(max_tokens)),
        "reasoning": {"enabled": False},
        "provider": {
            "allow_fallbacks": False,
            "require_parameters": True,
            "data_collection": "deny",
        },
        "messages": [
            {
                "role": "system",
                "content": (
                    "Extract normalized chronological [effective_from, effective_to) "
                    "bounds as strict JSON."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    req_sha = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    live_inc = 0
    if req_sha in mem_cache:
        raw, meta = mem_cache[req_sha]
        pt = ct = 0
        cost = 0.0
    elif req_sha in disk_cache:
        raw, meta = disk_cache[req_sha]
        mem_cache[req_sha] = (raw, meta)
        usage = meta.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        raw_cost = usage.get("cost")
        cost = float(raw_cost) if isinstance(raw_cost, (int, float)) else 0.0
    else:
        raw, meta = complete_fn(payload)
        _append_jsonl_cache(cache_path, req_sha, raw, meta)
        disk_cache[req_sha] = (raw, meta)
        mem_cache[req_sha] = (raw, meta)
        live_inc = 1
        usage = meta.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        raw_cost = usage.get("cost")
        cost = float(raw_cost) if isinstance(raw_cost, (int, float)) else 0.0

    merged = dict(base_intervals)
    try:
        parsed = json.loads(_FENCE_RE.sub("", raw.strip()).strip())
        if isinstance(parsed, dict):
            raw_map = parsed.get("intervals", parsed)
            if isinstance(raw_map, list):
                for entry in raw_map:
                    if isinstance(entry, dict) and entry.get("id") in merged:
                        pid = str(entry["id"])
                        ef = _normalize_opt_iso_date(entry.get("effective_from"))
                        et = _normalize_opt_iso_date(entry.get("effective_to"))
                        if merged[pid] == (None, None) and (ef is None or et is None or ef <= et):
                            merged[pid] = (ef, et)
            elif isinstance(raw_map, dict):
                for pid, vals in raw_map.items():
                    if pid in merged and merged[pid] == (None, None):
                        if isinstance(vals, (list, tuple)) and len(vals) == 2:
                            ef = _normalize_opt_iso_date(vals[0])
                            et = _normalize_opt_iso_date(vals[1])
                        elif isinstance(vals, dict):
                            ef = _normalize_opt_iso_date(vals.get("effective_from"))
                            et = _normalize_opt_iso_date(vals.get("effective_to"))
                        else:
                            continue
                        if ef is None or et is None or ef <= et:
                            merged[pid] = (ef, et)
    except Exception:
        pass
    return merged, pt, ct, cost, live_inc


def _project_timeqa_views(
    item: dict[str, Any],
    *,
    top_k: int = 5,
    extra_intervals: dict[str, tuple[str | None, str | None]] | None = None,
    filter_mode: str = "strict_point",
    encoder: EmbeddingEncoder | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], bool]:
    """Store TimeQA paragraphs in KvcsRepository and project active candidates."""
    if filter_mode not in ("strict_point", "interval_soft"):
        raise ValueError(f"Unsupported filter_mode: {filter_mode!r}")
    paras = item["paragraphs"]
    question = str(item["question"])
    as_of = parse_query_as_of(question)
    q_start, q_end = parse_query_interval(question)
    records: list[Record] = []
    intervals: dict[str, tuple[str | None, str | None]] = {}
    full_chunks: list[str] = []
    spans: dict[str, dict[str, Any]] = {}
    cursor = 0
    for idx, p in enumerate(paras):
        pid = f"p{idx:03d}"
        full_txt = f"{p['title']}: {p['text']}".strip()
        records.append(Record(id=pid, text=full_txt, ordinal=1))
        intervals[pid] = (
            extra_intervals[pid]
            if extra_intervals is not None and pid in extra_intervals
            else parse_paragraph_interval(full_txt)
        )
        spans[pid] = {
            "doc_id": str(item["idx"]),
            "block_id": pid,
            "char_start": cursor,
            "char_end": cursor + len(full_txt),
            "quote_sha256": sha256_hex(full_txt),
        }
        full_chunks.append(full_txt)
        cursor += len(full_txt) + 1
    doc_text = "\n".join(full_chunks)
    rec_map = {r.id: r for r in records}

    dense_by_id: dict[str, float] | None = None
    if encoder is not None and records:
        vecs = encoder.encode([question, *[r.text for r in records]])
        if len(vecs) != len(records) + 1:
            raise ValueError("encoder must return query + one vector per paragraph")
        q_vec = _unit_vector(vecs[0])
        dense_by_id = {
            r.id: math.sumprod(q_vec, _unit_vector(vec))
            for r, vec in zip(records, vecs[1:], strict=True)
        }

    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(Path(tmp) / "tq.sqlite", work_id="timeqa", edition_key="r1") as repo,
    ):
        ops: list[GraphOp] = [
            GraphOp(
                OpKind.REGISTER_DOCUMENT,
                "scope:main",
                str(item["idx"]),
                {
                    "doc_id": str(item["idx"]),
                    "version": "v1",
                    "content_sha256": sha256_hex(doc_text),
                },
            ),
            GraphOp(
                OpKind.ADD_ENTITY,
                "scope:main",
                "ent:subject",
                {"entity_id": "ent:subject", "entity_type": "CONCEPT"},
            ),
        ]
        for pid in rec_map:
            eff_from, eff_to = intervals[pid]
            ops.append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    pid,
                    {
                        "assertion_id": pid,
                        "subject_id": "ent:subject",
                        "predicate": "MENTIONS",
                        "object_ref": pid,
                        "epistemic_status": "OBSERVED",
                        "effective_from": eff_from,
                        "effective_to": eff_to,
                    },
                    evidence=spans[pid],
                )
            )
        st = repo.stage_ops(ops, slot="all")
        if st.status != "valid":
            raise RuntimeError(f"TimeQA stage failed: {st.rejections}")
        repo.commit(
            message="load timeqa paragraphs",
            reveal_ordinal=1,
            reveal_char_end=max((s["char_end"] for s in spans.values()), default=0),
            author_kind=AuthorKind.HUMAN,
            author_id="timeqa-eval",
            slot="all",
        )
        doc_ok = bool(run_doctor(repo).ok)
        head = repo.head_commit().commit_id
        if filter_mode == "strict_point":
            state = project_state(repo, rev=head, max_reveal_ordinal=1, as_of=as_of, read_only=True)
            kvcs_ids = sorted(set(state.assertions) & set(rec_map))
            kvcs_tier1: set[str] | None = None
        else:
            state = project_state(repo, rev=head, max_reveal_ordinal=1, read_only=True)
            if q_start is None and q_end is None:
                kvcs_ids = sorted(set(state.assertions) & set(rec_map))
                kvcs_tier1 = None
            else:
                kvcs_ids = []
                kvcs_tier1 = set()
                for pid in sorted(set(state.assertions) & set(rec_map)):
                    asrt = state.assertions[pid]
                    ef = asrt.get("effective_from")
                    et = asrt.get("effective_to")
                    if ef is None and et is None:
                        kvcs_ids.append(pid)
                    elif _interval_overlaps(ef, et, q_start, q_end):
                        kvcs_ids.append(pid)
                        kvcs_tier1.add(pid)

    # Deterministic matched valid-time table check without KVCS:
    if filter_mode == "strict_point":
        if as_of is None:
            table_ids = sorted(rec_map)
        else:
            table_ids = sorted(
                pid
                for pid, (ef, et) in intervals.items()
                if (ef is None or as_of >= ef) and (et is None or as_of < et)
            )
        table_tier1: set[str] | None = None
    elif q_start is None and q_end is None:
        table_ids = sorted(rec_map)
        table_tier1 = None
    else:
        table_ids = []
        table_tier1 = set()
        for pid in sorted(rec_map):
            ef, et = intervals[pid]
            if ef is None and et is None:
                table_ids.append(pid)
            elif _interval_overlaps(ef, et, q_start, q_end):
                table_ids.append(pid)
                table_tier1.add(pid)

    global_top = _rank_candidates(records, question, top_k, dense_by_id=dense_by_id)
    kvcs_pool = [rec_map[pid] for pid in kvcs_ids]
    kvcs_top = (
        _rank_candidates(kvcs_pool, question, top_k, dense_by_id=dense_by_id, tier1_ids=kvcs_tier1)
        if kvcs_pool
        else global_top
    )
    if not kvcs_top:
        kvcs_top = kvcs_pool[:top_k] if kvcs_pool else global_top
    table_pool = [rec_map[pid] for pid in table_ids]
    table_top = (
        _rank_candidates(
            table_pool, question, top_k, dense_by_id=dense_by_id, tier1_ids=table_tier1
        )
        if table_pool
        else global_top
    )
    if not table_top:
        table_top = table_pool[:top_k] if table_pool else global_top

    return (
        {
            "global-bm25": [{"id": r.id, "text": r.text} for r in global_top],
            "kvcs-valid-time-bm25": [{"id": r.id, "text": r.text} for r in kvcs_top],
            "matched-table-bm25": [{"id": r.id, "text": r.text} for r in table_top],
        },
        doc_ok,
    )


def _extract_ans(raw: str) -> str:
    cleaned = _FENCE_RE.sub("", raw.strip()).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict) and isinstance(obj.get("answer"), str):
            return obj["answer"]
    except json.JSONDecodeError:
        pass
    return raw.strip()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def run_timeqa_split(
    split_name: str,
    rows: list[dict[str, Any]],
    *,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]],
    model: str,
    sample_size: int,
    seed: int,
    top_k: int,
    max_cost_usd: float,
    disk_cache: dict[str, tuple[str, dict[str, Any]]],
    cache_path: Path | None,
    temporal_mode: str = "regex",
    max_tokens: int = 128,
    filter_mode: str = "strict_point",
    encoder: EmbeddingEncoder | None = None,
) -> dict[str, Any]:
    """Evaluate one TimeQA split (easy OR hard; never pooled)."""
    if temporal_mode not in ("regex", "llm"):
        raise ValueError(f"Unsupported temporal_mode: {temporal_mode!r}")
    rng = random.Random(seed)
    indices = sorted(rng.sample(range(len(rows)), min(sample_size, len(rows))))
    sampled = [rows[i] for i in indices]
    sample_idxs = [str(r["idx"]) for r in sampled]
    sample_sha = hashlib.sha256(
        json.dumps(sample_idxs, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    mem_cache: dict[str, tuple[str, dict[str, Any]]] = {}
    decisions: list[dict[str, Any]] = []
    doctor_ok = True
    cost_usd = 0.0
    prompt_tokens = 0
    completion_tokens = 0
    live_calls = 0

    for item in sampled:
        extra_intervals: dict[str, tuple[str | None, str | None]] | None = None
        if temporal_mode == "llm":
            base_intervals = {
                f"p{idx:03d}": parse_paragraph_interval(f"{p['title']}: {p['text']}".strip())
                for idx, p in enumerate(item["paragraphs"])
            }
            extra_intervals, t_pt, t_ct, t_cost, t_live = _extract_llm_intervals(
                item,
                base_intervals,
                complete_fn=complete_fn,
                model=model,
                max_tokens=max_tokens,
                mem_cache=mem_cache,
                disk_cache=disk_cache,
                cache_path=cache_path,
            )
            prompt_tokens += t_pt
            completion_tokens += t_ct
            cost_usd += t_cost
            live_calls += t_live
            if cost_usd > max_cost_usd:
                raise RuntimeError(f"TimeQA cost ${cost_usd:.4f} exceeded cap ${max_cost_usd:.2f}")
        views, ok = _project_timeqa_views(
            item,
            top_k=top_k,
            extra_intervals=extra_intervals,
            filter_mode=filter_mode,
            encoder=encoder,
        )
        doctor_ok = doctor_ok and ok
        targets = [str(t) for t in item["targets"]]
        for arm in ARMS:
            recs = views[arm]
            blocks = [f"[{r['id']}] {r['text']}" for r in recs]
            user = f"Question: {item['question']}\n\nPassages:\n" + "\n\n".join(blocks)
            payload = {
                "model": model,
                "temperature": 0,
                "seed": 17,
                "max_tokens": int(max_tokens),
                "reasoning": {"enabled": False},
                "provider": {
                    "allow_fallbacks": False,
                    "require_parameters": True,
                    "data_collection": "deny",
                },
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user},
                ],
            }
            req_sha = hashlib.sha256(
                json.dumps(
                    payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()
            if req_sha in mem_cache:
                raw, meta = mem_cache[req_sha]
                mode = "identical-replay"
            elif req_sha in disk_cache:
                raw, meta = disk_cache[req_sha]
                mem_cache[req_sha] = (raw, meta)
                mode = "cached-disk"
            else:
                raw, meta = complete_fn(payload)
                _append_jsonl_cache(cache_path, req_sha, raw, meta)
                disk_cache[req_sha] = (raw, meta)
                mem_cache[req_sha] = (raw, meta)
                mode = "live"
                live_calls += 1
            if mode != "identical-replay":
                usage = meta.get("usage") or {}
                if isinstance(usage.get("cost"), (int, float)):
                    cost_usd += float(usage["cost"])
                prompt_tokens += int(usage.get("prompt_tokens") or 0)
                completion_tokens += int(usage.get("completion_tokens") or 0)
                if cost_usd > max_cost_usd:
                    raise RuntimeError(
                        f"TimeQA cost ${cost_usd:.4f} exceeded cap ${max_cost_usd:.2f}"
                    )

            ans = _extract_ans(raw)
            em, f1 = score_timeqa_prediction(ans, targets)
            decisions.append(
                {
                    "split": split_name,
                    "idx": str(item["idx"]),
                    "arm": arm,
                    "unanswerable": targets == [""],
                    "em": em,
                    "f1": round(f1, 4),
                    "answer": ans[:120],
                    "targets": targets,
                    "mode": mode,
                    "request_sha256": req_sha,
                }
            )

    summary: dict[str, Any] = {}
    for arm in ARMS:
        sub = [d for d in decisions if d["arm"] == arm]
        ans_sub = [d for d in sub if not d["unanswerable"]]
        unans_sub = [d for d in sub if d["unanswerable"]]
        n = len(sub)
        summary[arm] = {
            "n": n,
            "em": sum(d["em"] for d in sub),
            "em_acc": round(sum(d["em"] for d in sub) / n, 4) if n else 0.0,
            "mean_f1": round(sum(d["f1"] for d in sub) / n, 4) if n else 0.0,
            "answerable_n": len(ans_sub),
            "answerable_em": sum(d["em"] for d in ans_sub),
            "answerable_f1": (
                round(sum(d["f1"] for d in ans_sub) / len(ans_sub), 4) if ans_sub else 0.0
            ),
            "unanswerable_n": len(unans_sub),
            "unanswerable_abstain": sum(d["em"] for d in unans_sub),
        }

    kvcs_reqs = {
        d["idx"]: d["request_sha256"] for d in decisions if d["arm"] == "kvcs-valid-time-bm25"
    }
    table_reqs = {
        d["idx"]: d["request_sha256"] for d in decisions if d["arm"] == "matched-table-bm25"
    }
    parity = sum(kvcs_reqs[k] == table_reqs[k] for k in kvcs_reqs)

    return {
        "split": split_name,
        "sample_size": len(sampled),
        "sample_idxs": sample_idxs,
        "sample_sha256": sample_sha,
        "doctor_all_ok": doctor_ok,
        "kvcs_vs_table_request_parity": parity,
        "live_calls": live_calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": round(cost_usd, 6),
        "summary": summary,
        "decisions": decisions,
    }


def run_timeqa_eval(
    easy_rows: list[dict[str, Any]],
    hard_rows: list[dict[str, Any]],
    *,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] = complete_openrouter,
    model: str = DEFAULT_MODEL,
    sample_per_split: int = 50,
    seed: int = 42,
    top_k: int = 5,
    max_cost_usd: float = DEFAULT_MAX_COST_USD,
    cache_path: Path | None = None,
    temporal_mode: str = "regex",
    max_tokens: int = 128,
    filter_mode: str = "strict_point",
    encoder: EmbeddingEncoder | None = None,
) -> dict[str, Any]:
    """Run strictly separate Easy and Hard evaluations on TimeQA."""
    disk_cache = _load_jsonl_cache(cache_path)
    easy_res = run_timeqa_split(
        "easy",
        easy_rows,
        complete_fn=complete_fn,
        model=model,
        sample_size=sample_per_split,
        seed=seed,
        top_k=top_k,
        max_cost_usd=max_cost_usd,
        disk_cache=disk_cache,
        cache_path=cache_path,
        temporal_mode=temporal_mode,
        max_tokens=max_tokens,
        filter_mode=filter_mode,
        encoder=encoder,
    )
    remaining_cap = max(0.0, max_cost_usd - easy_res["cost_usd"])
    hard_res = run_timeqa_split(
        "hard",
        hard_rows,
        complete_fn=complete_fn,
        model=model,
        sample_size=sample_per_split,
        seed=seed,
        top_k=top_k,
        max_cost_usd=remaining_cap,
        disk_cache=disk_cache,
        cache_path=cache_path,
        temporal_mode=temporal_mode,
        max_tokens=max_tokens,
        filter_mode=filter_mode,
        encoder=encoder,
    )
    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "benchmark": "TimeQA",
        "license": "BSD-3-Clause",
        "model": model,
        "temporal_mode": temporal_mode,
        "filter_mode": filter_mode,
        "retrieval_mode": "hybrid-rrf" if encoder is not None else "bm25",
        **({"retrieval": encoder.provenance()} if encoder is not None else {}),
        "max_tokens": int(max_tokens),
        "seed": seed,
        "top_k": top_k,
        "arms": list(ARMS),
        "easy": easy_res,
        "hard": hard_res,
        "total_cost_usd": round(easy_res["cost_usd"] + hard_res["cost_usd"], 6),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for separate Easy/Hard TimeQA evaluation."""
    parser = argparse.ArgumentParser(description=__doc__)
    base = Path(os.environ.get("KVCS_TIMEQA_DIR", "../../references/public-benchmarks/timeqa"))
    parser.add_argument("--easy-data", type=Path, default=base / "test.easy.json")
    parser.add_argument("--hard-data", type=Path, default=base / "test.hard.json")
    parser.add_argument("--sample-per-split", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--temporal-mode", choices=("regex", "llm"), default="regex")
    parser.add_argument(
        "--filter-mode", choices=("strict_point", "interval_soft"), default="strict_point"
    )
    parser.add_argument("--embedding-server-url", default=None)
    parser.add_argument("--embedding-model", type=Path, default=None)
    parser.add_argument("--embedding-pooling", choices=("last", "mean", "cls"), default="last")
    parser.add_argument("--embedding-query-prefix", default="")
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fallback-model", default=None)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST_USD)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args(argv)

    encoder: EmbeddingEncoder | None = None
    if args.embedding_server_url:
        encoder = LlamaServerEmbeddingClient(
            args.embedding_server_url, query_prefix=args.embedding_query_prefix
        )
    elif args.embedding_model is not None:
        encoder = LlamaCppEncoder(
            LlamaEmbeddingConfig(
                model=args.embedding_model,
                pooling=args.embedding_pooling,
                gpu_layers="all",
            )
        )

    easy_rows = _load_jsonl(args.easy_data)
    hard_rows = _load_jsonl(args.hard_data)
    report = run_timeqa_eval(
        easy_rows,
        hard_rows,
        complete_fn=lambda p: complete_openrouter(
            p,
            api_base=args.api_base,
            api_key_env=args.api_key_env,
            fallback_model=args.fallback_model,
        ),
        model=args.model,
        sample_per_split=args.sample_per_split,
        seed=args.seed,
        top_k=args.top_k,
        max_cost_usd=args.max_cost_usd,
        cache_path=args.cache,
        temporal_mode=args.temporal_mode,
        max_tokens=args.max_tokens,
        filter_mode=args.filter_mode,
        encoder=encoder,
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "easy": report["easy"]["summary"],
                "hard": report["hard"]["summary"],
                "total_cost_usd": report["total_cost_usd"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
