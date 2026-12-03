# SPDX-License-Identifier: Apache-2.0
"""End-to-end hosted QA comparison on stratified MIT MQuAKE-T multi-hop edits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    AuthorKind,
    GraphOp,
    JustificationRef,
    KvcsRepository,
    OpKind,
    PremiseKind,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_bench.round2_rag_hosted import (
    DEFAULT_API_BASE,
    DEFAULT_MAX_COST_USD,
    DEFAULT_MODEL,
    _append_jsonl_cache,
    _load_jsonl_cache,
    complete_openrouter,
)

ARMS = ("unfiltered-all", "append-only-cutoff", "kvcs-projected", "table-matched")
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I | re.M)
_PUNCT_RE = re.compile(r"[^\w\s]")
_WS_RE = re.compile(r"\s+")

_SYSTEM_PROMPT = (
    "You are answering a factual multi-hop question using ONLY the numbered fact records.\n"
    "If multiple records describe the same subject-relation, follow ONLY the currently active "
    "(latest non-superseded) fact at the requested horizon; never rely on older contradicted facts "
    "from another horizon.\n"
    'Return JSON ONLY: {"answer": "<exact entity or short phrase>", "cite": ["<fact_id>"]}.'
)


def _norm(text: str) -> str:
    low = _PUNCT_RE.sub(" ", text.lower())
    return _WS_RE.sub(" ", low).strip()


def _matches_any(pred: str, targets: list[str]) -> bool:
    np = _norm(pred)
    if not np:
        return False
    norm_targets = [_norm(t) for t in targets if _norm(t)]
    return any(np == nt or nt in np or np in nt for nt in norm_targets)


def stratified_sample_mquake(
    cases: list[dict[str, Any]], *, n: int = 60, seed: int = 42
) -> list[dict[str, Any]]:
    """Deterministically stratify *cases* by hop count and relation ID."""
    if n >= len(cases):
        return list(cases)
    rng = random.Random(seed)
    by_hops: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in cases:
        by_hops[len(row["single_hops"])].append(row)

    # Sort deterministically within each hop bucket, allocate proportionally while keeping small
    # buckets (>=4 hops) represented when possible.
    total = len(cases)
    counts: dict[int, int] = {}
    remaining = n
    for hops in sorted(by_hops, reverse=True):
        bucket = by_hops[hops]
        if hops >= 4 and len(bucket) <= remaining:
            take = len(bucket)
        else:
            take = max(1, round(n * len(bucket) / total))
            take = min(take, len(bucket), remaining)
        counts[hops] = take
        remaining -= take
    if remaining != 0:
        counts[2] = counts.get(2, 0) + remaining

    chosen: list[dict[str, Any]] = []
    for hops in sorted(counts):
        pool = list(by_hops[hops])
        pool.sort(
            key=lambda r: (str(r["requested_rewrite"][0].get("relation_id", "")), int(r["case_id"]))
        )
        rng.shuffle(pool)
        # Round-robin across relation_id inside hop bucket for relation diversity.
        by_rel: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in pool:
            by_rel[str(item["requested_rewrite"][0].get("relation_id", ""))].append(item)
        rels = sorted(by_rel)
        taken: list[dict[str, Any]] = []
        idx = 0
        while len(taken) < counts[hops]:
            rel = rels[idx % len(rels)]
            if by_rel[rel]:
                taken.append(by_rel[rel].pop(0))
            idx += 1
        chosen.extend(taken)
    chosen.sort(key=lambda r: int(r["case_id"]))
    return chosen


def _rewrite_key(hop: dict[str, Any]) -> str:
    return _norm(str(hop.get("question") or hop.get("cloze") or ""))


def _build_case_facts(
    case: dict[str, Any],
    *,
    include_cascaded_hops: bool = False,
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Construct H1 original facts, H2 edit facts, and supersession pairs."""
    facts: list[dict[str, Any]] = []
    h1_by_q: dict[str, list[str]] = defaultdict(list)
    for idx, hop in enumerate(case["single_hops"], 1):
        fid = f"f_h1_{idx}"
        stmt = f"{hop['cloze'].strip()} {hop['answer'].strip()}."
        facts.append(
            {
                "id": fid,
                "horizon": 1,
                "question": hop["question"],
                "statement": stmt,
                "answer": hop["answer"],
            }
        )
        h1_by_q[_rewrite_key(hop)].append(fid)

    supersedes: list[tuple[str, str]] = []
    rewrites_by_q: dict[str, str] = {}
    for r_idx, rw in enumerate(case["requested_rewrite"], 1):
        fid = f"f_h2_{r_idx}"
        prompt = str(rw["prompt"]).format(rw["subject"]).strip()
        stmt = f"{prompt} {rw['target_new']['str'].strip()}."
        facts.append(
            {
                "id": fid,
                "horizon": 2,
                "question": rw["question"],
                "statement": stmt,
                "answer": rw["target_new"]["str"],
            }
        )
        qkey = _norm(str(rw.get("question") or prompt))
        rewrites_by_q[qkey] = fid
        for old_id in h1_by_q.get(qkey, []):
            supersedes.append((old_id, fid))

    # Fallback: match against new_single_hops if prompt/question formatting differed.
    if not supersedes:
        for old_hop, new_hop in zip(case["single_hops"], case["new_single_hops"], strict=False):
            if _norm(old_hop["answer"]) != _norm(new_hop["answer"]):
                old_ids = h1_by_q.get(_rewrite_key(old_hop), [])
                for f in facts:
                    if f["horizon"] == 2 and _norm(f["answer"]) == _norm(new_hop["answer"]):
                        for oid in old_ids:
                            supersedes.append((oid, f["id"]))

    if include_cascaded_hops:
        superseded_olds = {oid for oid, _ in supersedes}
        for c_idx, (old_hop, new_hop) in enumerate(
            zip(case.get("single_hops", []), case.get("new_single_hops", []), strict=False),
            1,
        ):
            if _norm(old_hop["answer"]) == _norm(new_hop["answer"]):
                continue
            old_ids = h1_by_q.get(_rewrite_key(old_hop), [])
            unretired = [oid for oid in old_ids if oid not in superseded_olds]
            if not unretired:
                continue
            fid = f"f_h2_casc_{c_idx}"
            stmt = f"{new_hop['cloze'].strip()} {new_hop['answer'].strip()}."
            facts.append(
                {
                    "id": fid,
                    "horizon": 2,
                    "question": new_hop.get("question", old_hop.get("question", "")),
                    "statement": stmt,
                    "answer": new_hop["answer"],
                }
            )
            for oid in unretired:
                supersedes.append((oid, fid))
                superseded_olds.add(oid)
    return facts, supersedes


def _case_views_via_kvcs(
    case: dict[str, Any],
    *,
    extra_distractors: Sequence[dict[str, Any]] = (),
    include_cascaded_hops: bool = False,
) -> tuple[list[dict[str, Any]], dict[int, dict[str, list[dict[str, Any]]]], bool]:
    """Use real KvcsRepository + project_state to project H1 and H2 active facts."""
    facts, supersedes = _build_case_facts(case, include_cascaded_hops=include_cascaded_hops)
    if extra_distractors:
        facts = [*facts, *extra_distractors]
    fact_map = {f["id"]: f for f in facts}
    doc_lines: list[str] = []
    spans: dict[str, dict[str, Any]] = {}
    cursor = 0
    for f in facts:
        txt = f["statement"]
        spans[f["id"]] = {
            "doc_id": f"mquake:{case['case_id']}",
            "block_id": f["id"],
            "char_start": cursor,
            "char_end": cursor + len(txt),
            "quote_sha256": sha256_hex(txt),
        }
        doc_lines.append(txt)
        cursor += len(txt) + 1
    full_doc = "\n".join(doc_lines)

    sup_map: dict[str, list[str]] = defaultdict(list)
    for old_id, new_id in supersedes:
        sup_map[new_id].append(old_id)

    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(
            Path(tmp) / "mq.sqlite", work_id=f"mq-{case['case_id']}", edition_key="r1"
        ) as repo,
    ):
        ops_h1: list[GraphOp] = [
            GraphOp(
                OpKind.REGISTER_DOCUMENT,
                "scope:main",
                f"mquake:{case['case_id']}",
                {
                    "doc_id": f"mquake:{case['case_id']}",
                    "version": "v1",
                    "content_sha256": sha256_hex(full_doc),
                },
            ),
            GraphOp(
                OpKind.ADD_ENTITY,
                "scope:main",
                f"ent:{case['case_id']}",
                {"entity_id": f"ent:{case['case_id']}", "entity_type": "CONCEPT"},
            ),
        ]
        prev_h1: str | None = None
        for f in facts:
            if f["horizon"] != 1:
                continue
            premises = (JustificationRef(PremiseKind.ASSERTION, prev_h1),) if prev_h1 else ()
            ops_h1.append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    f["id"],
                    {
                        "assertion_id": f["id"],
                        "subject_id": f"ent:{case['case_id']}",
                        "predicate": "RECORDS",
                        "object_ref": f["id"],
                        "epistemic_status": "OBSERVED",
                    },
                    evidence=spans[f["id"]],
                    premise_refs=premises,
                )
            )
            prev_h1 = f["id"]

        st1 = repo.stage_ops(ops_h1, slot="h1")
        if st1.status != "valid":
            raise RuntimeError(f"MQuAKE H1 stage failed: {st1.rejections}")
        h1_end = max(spans[f["id"]]["char_end"] for f in facts if f["horizon"] == 1)
        repo.commit(
            message="H1 initial facts",
            reveal_ordinal=1,
            reveal_char_end=h1_end,
            author_kind=AuthorKind.HUMAN,
            author_id="mquake-t",
            slot="h1",
        )

        ops_h2: list[GraphOp] = []
        for f in facts:
            if f["horizon"] != 2:
                continue
            ops_h2.append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    f["id"],
                    {
                        "assertion_id": f["id"],
                        "subject_id": f"ent:{case['case_id']}",
                        "predicate": "RECORDS",
                        "object_ref": f["id"],
                        "epistemic_status": "OBSERVED",
                    },
                    evidence=spans[f["id"]],
                )
            )
            for old_id in sup_map.get(f["id"], []):
                ops_h2.append(
                    GraphOp(
                        OpKind.TRANSITION_ASSERTION,
                        "scope:main",
                        old_id,
                        {"to_status": "SUPERSEDED", "reason": f"edit by {f['id']}"},
                        evidence=spans[f["id"]],
                    )
                )
        st2 = repo.stage_ops(ops_h2, slot="h2")
        if st2.status != "valid":
            raise RuntimeError(f"MQuAKE H2 stage failed: {st2.rejections}")
        h2_end = max(spans[f["id"]]["char_end"] for f in facts)
        repo.commit(
            message="H2 edit rewrites",
            reveal_ordinal=2,
            reveal_char_end=h2_end,
            author_kind=AuthorKind.HUMAN,
            author_id="mquake-t",
            slot="h2",
        )
        doc_ok = bool(run_doctor(repo).ok)
        head = repo.head_commit().commit_id

        retired_h1_ids = {old for old, _ in supersedes}
        views: dict[int, dict[str, list[dict[str, Any]]]] = {}
        for h in (1, 2):
            state = project_state(repo, rev=head, max_reveal_ordinal=h)
            kvcs_ids = [
                f["id"]
                for f in facts
                if f["id"] in state.assertions
                and state.assertions[f["id"]]["epistemic_status"] != "SUPERSEDED"
            ]
            # Matched table computes the exact same active set deterministically without KVCS.
            table_ids = [
                f["id"]
                for f in facts
                if f["horizon"] <= h and (h == 1 or f["id"] not in retired_h1_ids)
            ]
            views[h] = {
                "unfiltered-all": facts,
                "append-only-cutoff": [f for f in facts if f["horizon"] <= h],
                "kvcs-projected": [fact_map[fid] for fid in kvcs_ids],
                "table-matched": [fact_map[fid] for fid in table_ids],
            }
    return facts, views, doc_ok


def _extract_answer(raw: str) -> str:
    cleaned = _FENCE_RE.sub("", raw.strip()).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict) and isinstance(obj.get("answer"), str):
            return obj["answer"]
    except json.JSONDecodeError:
        pass
    return raw.strip()


def _sample_global_distractors(
    case: dict[str, Any],
    all_cases: Sequence[dict[str, Any]],
    *,
    count: int,
    seed: int,
) -> list[dict[str, Any]]:
    if count <= 0:
        return []
    cid = int(case["case_id"])
    pool: list[dict[str, Any]] = []
    for other in all_cases:
        ocid = int(other["case_id"])
        if ocid == cid:
            continue
        for idx, hop in enumerate(other.get("single_hops", []), 1):
            pool.append(
                {
                    "id": f"dist_{ocid}_{idx}",
                    "horizon": 1,
                    "question": hop.get("question", ""),
                    "statement": f"{hop['cloze'].strip()} {hop['answer'].strip()}.",
                    "answer": hop["answer"],
                }
            )
    if not pool:
        return []
    rng = random.Random(seed ^ cid)
    rng.shuffle(pool)
    return pool[:count]


def run_mquake_e2e_qa(
    cases: list[dict[str, Any]],
    *,
    complete_fn: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] = complete_openrouter,
    model: str = DEFAULT_MODEL,
    sample_size: int = 60,
    seed: int = 42,
    global_distractors: int = 0,
    hide_horizon_tags: bool = False,
    include_cascaded_hops: bool = False,
    max_tokens: int = 128,
    max_cost_usd: float = DEFAULT_MAX_COST_USD,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Run 4-arm hosted QA on stratified MQuAKE-T cases across pre-edit H1 and post-edit H2."""
    sampled = stratified_sample_mquake(cases, n=sample_size, seed=seed)
    sample_ids = [int(c["case_id"]) for c in sampled]
    sample_sha = hashlib.sha256(
        json.dumps(sample_ids, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    disk_cache = _load_jsonl_cache(cache_path)
    mem_cache: dict[str, tuple[str, dict[str, Any], str]] = {}
    rows: list[dict[str, Any]] = []
    doctor_all_ok = True
    total_cost = 0.0
    total_prompt = 0
    total_completion = 0

    for case in sampled:
        distractors = _sample_global_distractors(
            case,
            sampled,
            count=global_distractors,
            seed=seed,
        )
        _, views, doc_ok = _case_views_via_kvcs(
            case,
            extra_distractors=distractors,
            include_cascaded_hops=include_cascaded_hops,
        )
        doctor_all_ok = doctor_all_ok and doc_ok
        question = str(case["questions"][0])
        h1_targets = [str(case["answer"])] + [str(x) for x in case.get("answer_alias", [])]
        h2_targets = [str(case["new_answer"])] + [str(x) for x in case.get("new_answer_alias", [])]

        for h in (1, 2):
            expected_list = h1_targets if h == 1 else h2_targets
            forbidden_list = h2_targets if h == 1 else h1_targets
            for arm in ARMS:
                recs = views[h][arm]
                if hide_horizon_tags:
                    blocks = [f"[{r['id']}] {r['statement']}" for r in recs]
                    user = f"Question: {question}\n\nFacts:\n" + "\n".join(blocks)
                else:
                    blocks = [f"[{r['id']}; horizon {r['horizon']}] {r['statement']}" for r in recs]
                    user = f"Query horizon: {h}\nQuestion: {question}\n\nFacts:\n" + "\n".join(
                        blocks
                    )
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
                req_bytes = json.dumps(
                    payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")
                ).encode("utf-8")
                req_sha = hashlib.sha256(req_bytes).hexdigest()
                if req_sha not in mem_cache:
                    if req_sha in disk_cache:
                        raw, meta = disk_cache[req_sha]
                        mode = "cached-disk"
                    else:
                        raw, meta = complete_fn(payload)
                        _append_jsonl_cache(cache_path, req_sha, raw, meta)
                        disk_cache[req_sha] = (raw, meta)
                        mode = "live"
                    mem_cache[req_sha] = (raw, meta, arm)
                    usage = meta.get("usage") or {}
                    if isinstance(usage.get("cost"), (int, float)):
                        total_cost += float(usage["cost"])
                    total_prompt += int(usage.get("prompt_tokens") or 0)
                    total_completion += int(usage.get("completion_tokens") or 0)
                    if total_cost > max_cost_usd:
                        raise RuntimeError(
                            f"MQuAKE QA cost ${total_cost:.4f} exceeded cap ${max_cost_usd:.2f}"
                        )
                else:
                    raw, meta, _ = mem_cache[req_sha]
                    mode = "identical-replay"

                ans = _extract_answer(raw)
                correct = _matches_any(ans, expected_list)
                # Leak = matches the wrong-horizon target AND does not match expected target.
                distinct_wrong = _norm(expected_list[0]) != _norm(forbidden_list[0])
                leaked = distinct_wrong and (not correct) and _matches_any(ans, forbidden_list)
                rows.append(
                    {
                        "case_id": int(case["case_id"]),
                        "hops": len(case["single_hops"]),
                        "horizon": h,
                        "arm": arm,
                        "correct": correct,
                        "future_leak": leaked if h == 1 else False,
                        "stale_leak": leaked if h == 2 else False,
                        "answer": ans[:120],
                        "expected_primary": expected_list[0],
                        "mode": mode,
                        "request_sha256": req_sha,
                    }
                )

    summary: dict[str, Any] = {}
    for arm in ARMS:
        r_arm = [r for r in rows if r["arm"] == arm]
        r_h1 = [r for r in r_arm if r["horizon"] == 1]
        r_h2 = [r for r in r_arm if r["horizon"] == 2]
        n1, n2 = len(r_h1), len(r_h2)
        summary[arm] = {
            "n_total": len(r_arm),
            "h1_n": n1,
            "h1_correct": sum(r["correct"] for r in r_h1),
            "h1_acc": round(sum(r["correct"] for r in r_h1) / n1, 4) if n1 else 0.0,
            "h1_future_leaks": sum(r["future_leak"] for r in r_h1),
            "h2_n": n2,
            "h2_correct": sum(r["correct"] for r in r_h2),
            "h2_acc": round(sum(r["correct"] for r in r_h2) / n2, 4) if n2 else 0.0,
            "h2_stale_leaks": sum(r["stale_leak"] for r in r_h2),
            "overall_correct": sum(r["correct"] for r in r_arm),
            "overall_acc": round(sum(r["correct"] for r in r_arm) / len(r_arm), 4)
            if r_arm
            else 0.0,
        }

    kvcs_reqs = {
        (r["case_id"], r["horizon"]): r["request_sha256"]
        for r in rows
        if r["arm"] == "kvcs-projected"
    }
    table_reqs = {
        (r["case_id"], r["horizon"]): r["request_sha256"]
        for r in rows
        if r["arm"] == "table-matched"
    }
    parity = sum(kvcs_reqs[k] == table_reqs[k] for k in kvcs_reqs)

    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "benchmark": "MQuAKE-T",
        "license": "MIT",
        "model": model,
        "max_tokens": int(max_tokens),
        "sample_size": len(sampled),
        "seed": seed,
        "global_distractors": int(global_distractors),
        "hide_horizon_tags": bool(hide_horizon_tags),
        "include_cascaded_hops": bool(include_cascaded_hops),
        "sampled_case_ids": sample_ids,
        "sample_sha256": sample_sha,
        "doctor_all_ok": doctor_all_ok,
        "kvcs_vs_table_request_parity": parity,
        "kvcs_vs_table_total_pairs": len(kvcs_reqs),
        "model_calls": len(mem_cache),
        "identical_replays": len(rows) - len(mem_cache),
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "total_cost_usd": round(total_cost, 6),
        "arms": list(ARMS),
        "summary": summary,
        "decisions": rows,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for end-to-end MQuAKE-T QA benchmark."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=Path(
            os.environ.get(
                "KVCS_MQUAKE_T_PATH",
                "../../references/public-benchmarks/mquake/MQuAKE-T.json",
            )
        ),
    )
    parser.add_argument("--sample-size", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--global-distractors", type=int, default=0)
    parser.add_argument("--hide-horizon-tags", action="store_true")
    parser.add_argument("--include-cascaded-hops", action="store_true")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--fallback-model", default=None)
    parser.add_argument("--api-base", default=DEFAULT_API_BASE)
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=DEFAULT_MAX_COST_USD)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args(argv)

    cases = json.loads(args.data.read_bytes())
    report = run_mquake_e2e_qa(
        cases,
        complete_fn=lambda p: complete_openrouter(
            p,
            api_base=args.api_base,
            api_key_env=args.api_key_env,
            fallback_model=args.fallback_model,
        ),
        model=args.model,
        sample_size=args.sample_size,
        seed=args.seed,
        global_distractors=args.global_distractors,
        hide_horizon_tags=args.hide_horizon_tags,
        include_cascaded_hops=args.include_cascaded_hops,
        max_tokens=args.max_tokens,
        max_cost_usd=args.max_cost_usd,
        cache_path=args.cache,
    )
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "sample_size": report["sample_size"],
                "doctor_all_ok": report["doctor_all_ok"],
                "model_calls": report["model_calls"],
                "identical_replays": report["identical_replays"],
                "total_cost_usd": report["total_cost_usd"],
                "summary": report["summary"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
