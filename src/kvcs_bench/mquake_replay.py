# SPDX-License-Identifier: Apache-2.0
"""Multi-hop revision replay and TMS impact audit over MQuAKE-T and MQuAKE-CF-3k-v2."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    GENERIC_PROFILE,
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
from kvcs_core.models import AuthorKind, CheckpointConfig, EpistemicStatus

DOC_PREFIX = "mquake"


@dataclass(frozen=True, slots=True)
class MQuakeCase:
    """Normalized multi-hop revision case from MQuAKE."""

    case_id: str
    hop_count: int
    edit_count: int
    triples: tuple[tuple[str, str, str], ...]
    new_triples: tuple[tuple[str, str, str], ...]
    edit_indices: tuple[int, ...]
    orig_answer_id: str
    new_answer_id: str


def parse_cases(path: Path, *, limit: int | None = None) -> tuple[list[MQuakeCase], dict[str, int]]:
    """Parse MQuAKE JSON records deterministically and count any invalid rows."""
    raw_rows = json.loads(path.read_bytes())
    if limit is not None:
        raw_rows = raw_rows[:limit]
    cases: list[MQuakeCase] = []
    skipped: Counter[str] = Counter()
    for row in raw_rows:
        cid = str(row.get("case_id", ""))
        orig = row.get("orig") or {}
        triples = orig.get("triples") or []
        new_triples = orig.get("new_triples") or []
        edit_idx = orig.get("edit_triples_idx") or []
        if not cid or not triples or len(triples) != len(new_triples) or not edit_idx:
            skipped["malformed_or_empty"] += 1
            continue
        if any(i < 0 or i >= len(triples) for i in edit_idx):
            skipped["bad_edit_index"] += 1
            continue
        if any(triples[i] == new_triples[i] for i in edit_idx):
            skipped["noop_edit"] += 1
            continue
        t_tup = tuple((str(s), str(p), str(o)) for s, p, o in triples)
        nt_tup = tuple((str(s), str(p), str(o)) for s, p, o in new_triples)
        cases.append(
            MQuakeCase(
                case_id=cid,
                hop_count=len(t_tup),
                edit_count=len(edit_idx),
                triples=t_tup,
                new_triples=nt_tup,
                edit_indices=tuple(int(i) for i in edit_idx),
                orig_answer_id=t_tup[-1][2],
                new_answer_id=nt_tup[-1][2],
            )
        )
    return cases, {"total_rows": len(raw_rows), "valid_cases": len(cases), **dict(skipped)}


def _ev(doc_id: str, block_id: str, text: str) -> dict[str, Any]:
    return {
        "doc_id": doc_id,
        "block_id": block_id,
        "char_start": 0,
        "char_end": len(text),
        "quote_sha256": sha256_hex(text),
    }


def _hop_id(cid: str, idx: int, ver: int) -> str:
    return f"hop:{cid}:{idx}:v{ver}"


def _conc_id(cid: str, ver: int) -> str:
    return f"conc:{cid}:v{ver}"


def _ctrl_id(cid: str) -> str:
    return f"ctrl:{cid}:v1"


def ingest_kvcs(repo: KvcsRepository, split_name: str, cases: Sequence[MQuakeCase]) -> None:
    """Ingest Commit 1 (pre-edit) and Commit 2 (post-edit) for *cases*."""
    doc_id = f"{DOC_PREFIX}:{split_name}"
    ops_c1: list[GraphOp] = [
        GraphOp(
            op_kind=OpKind.REGISTER_DOCUMENT,
            scope_id="scope:main",
            target_id=doc_id,
            payload={
                "doc_id": doc_id,
                "version": "v1",
                "authority": "published",
                "content_sha256": hashlib.sha256(f"{split_name}:v1".encode()).hexdigest(),
            },
        )
    ]
    ops_c2: list[GraphOp] = [
        GraphOp(
            op_kind=OpKind.REGISTER_DOCUMENT,
            scope_id="scope:main",
            target_id=doc_id,
            payload={
                "doc_id": doc_id,
                "version": "v2",
                "authority": "published",
                "content_sha256": hashlib.sha256(f"{split_name}:v2".encode()).hexdigest(),
            },
        ),
        GraphOp(
            op_kind=OpKind.SUPERSEDE_DOCUMENT,
            scope_id="scope:main",
            target_id=f"docver:{doc_id}@v1",
            payload={
                "doc_id": doc_id,
                "from_version": "v1",
                "to_version": "v2",
                "reason": "Knowledge edit revision",
            },
        ),
    ]

    seen_entities: set[str] = set()

    def ensure_entity(ops: list[GraphOp], eid: str) -> None:
        if eid not in seen_entities:
            seen_entities.add(eid)
            ops.append(
                GraphOp(
                    op_kind=OpKind.ADD_ENTITY,
                    scope_id="scope:main",
                    target_id=eid,
                    payload={"entity_id": eid, "entity_type": "ENTITY"},
                )
            )

    for case in cases:
        cid = case.case_id
        hop_refs_v1: list[JustificationRef] = []
        for idx, (s, p, o) in enumerate(case.triples):
            hid = _hop_id(cid, idx, 1)
            subj = f"c{cid}:{s}"
            ensure_entity(ops_c1, subj)
            text = f"case={cid} v1 hop={idx} ({s}, {p}, {o})"
            ops_c1.append(
                GraphOp(
                    op_kind=OpKind.ADD_ASSERTION,
                    scope_id="scope:main",
                    target_id=hid,
                    payload={
                        "assertion_id": hid,
                        "subject_id": subj,
                        "predicate": p,
                        "object_ref": f"c{cid}:{o}",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=_ev(doc_id, f"c{cid}:h{idx}:v1", text),
                )
            )
            hop_refs_v1.append(
                JustificationRef(PremiseKind.ASSERTION, hid, JustificationRelation.DEPENDS_ON)
            )

        # Derived multi-hop conclusion justified by all original hop assertions.
        conc1 = _conc_id(cid, 1)
        ctext1 = f"case={cid} v1 conclusion={case.orig_answer_id}"
        q_subj = f"c{cid}:query"
        ensure_entity(ops_c1, q_subj)
        ops_c1.append(
            GraphOp(
                op_kind=OpKind.ADD_ASSERTION,
                scope_id="scope:main",
                target_id=conc1,
                payload={
                    "assertion_id": conc1,
                    "subject_id": q_subj,
                    "predicate": "MULTI_HOP_ANSWER",
                    "object_ref": case.orig_answer_id,
                    "epistemic_status": EpistemicStatus.INFERRED,
                },
                evidence=_ev(doc_id, f"c{cid}:conc:v1", ctext1),
                premise_refs=tuple(hop_refs_v1),
            )
        )

        # Independent control assertion with no dependency on the edited hops.
        ctrl = _ctrl_id(cid)
        ctrl_subj = f"c{cid}:ctrl"
        ensure_entity(ops_c1, ctrl_subj)
        ops_c1.append(
            GraphOp(
                op_kind=OpKind.ADD_ASSERTION,
                scope_id="scope:main",
                target_id=ctrl,
                payload={
                    "assertion_id": ctrl,
                    "subject_id": ctrl_subj,
                    "predicate": "INDEPENDENT_CONTROL",
                    "object_ref": f"c{cid}:ctrl_ok",
                    "epistemic_status": EpistemicStatus.OBSERVED,
                },
                evidence=_ev(doc_id, f"c{cid}:ctrl:v1", f"case={cid} control"),
            )
        )

        # Commit 2: retire modified hops, insert updated hops, retire v1 conclusion.
        hop_refs_v2: list[JustificationRef] = []
        edit_set = set(case.edit_indices)
        for idx, (old_t, new_t) in enumerate(zip(case.triples, case.new_triples, strict=True)):
            if idx in edit_set or old_t != new_t:
                old_hid = _hop_id(cid, idx, 1)
                new_hid = _hop_id(cid, idx, 2)
                subj2 = f"c{cid}:{new_t[0]}"
                ensure_entity(ops_c2, subj2)
                ntext = f"case={cid} v2 hop={idx} {new_t}"
                ev2 = _ev(doc_id, f"c{cid}:h{idx}:v2", ntext)
                ops_c2.append(
                    GraphOp(
                        op_kind=OpKind.TRANSITION_ASSERTION,
                        scope_id="scope:main",
                        target_id=old_hid,
                        payload={
                            "to_status": EpistemicStatus.SUPERSEDED,
                            "reason": "Direct edit" if idx in edit_set else "Cascaded hop change",
                        },
                        evidence=ev2,
                    )
                )
                ops_c2.append(
                    GraphOp(
                        op_kind=OpKind.ADD_ASSERTION,
                        scope_id="scope:main",
                        target_id=new_hid,
                        payload={
                            "assertion_id": new_hid,
                            "subject_id": subj2,
                            "predicate": new_t[1],
                            "object_ref": f"c{cid}:{new_t[2]}",
                            "epistemic_status": EpistemicStatus.OBSERVED,
                        },
                        evidence=ev2,
                    )
                )
                hop_refs_v2.append(
                    JustificationRef(
                        PremiseKind.ASSERTION, new_hid, JustificationRelation.DEPENDS_ON
                    )
                )
            else:
                hop_refs_v2.append(
                    JustificationRef(
                        PremiseKind.ASSERTION,
                        _hop_id(cid, idx, 1),
                        JustificationRelation.DEPENDS_ON,
                    )
                )

        ctext2 = f"case={cid} v2 conclusion={case.new_answer_id}"
        ev_c2 = _ev(doc_id, f"c{cid}:conc:v2", ctext2)
        ops_c2.append(
            GraphOp(
                op_kind=OpKind.TRANSITION_ASSERTION,
                scope_id="scope:main",
                target_id=conc1,
                payload={
                    "to_status": EpistemicStatus.SUPERSEDED,
                    "reason": "Upstream hop superseded",
                },
                evidence=ev_c2,
            )
        )
        conc2 = _conc_id(cid, 2)
        ops_c2.append(
            GraphOp(
                op_kind=OpKind.ADD_ASSERTION,
                scope_id="scope:main",
                target_id=conc2,
                payload={
                    "assertion_id": conc2,
                    "subject_id": f"c{cid}:query",
                    "predicate": "MULTI_HOP_ANSWER",
                    "object_ref": case.new_answer_id,
                    "epistemic_status": EpistemicStatus.INFERRED,
                },
                evidence=ev_c2,
                premise_refs=tuple(hop_refs_v2),
            )
        )

    s1 = repo.stage_ops(ops_c1)
    if not s1.ok:
        raise ValueError(f"Commit 1 staging failed: {s1.rejections[:3]}")
    repo.commit(
        message=f"{split_name} pre-edit baseline",
        reveal_ordinal=1,
        author_kind=AuthorKind.DETERMINISTIC,
        author_id="mquake-replay",
        checkpoint_config=CheckpointConfig(enabled=False),
    )

    s2 = repo.stage_ops(ops_c2)
    if not s2.ok:
        raise ValueError(f"Commit 2 staging failed: {s2.rejections[:3]}")
    repo.commit(
        message=f"{split_name} post-edit revision",
        reveal_ordinal=2,
        author_kind=AuthorKind.DETERMINISTIC,
        author_id="mquake-replay",
        checkpoint_config=CheckpointConfig(enabled=False),
    )


def init_table_control(conn: sqlite3.Connection, cases: Sequence[MQuakeCase]) -> None:
    """Create and populate the matched SQLite version-table + dependency control."""
    conn.execute(
        """
        CREATE TABLE conclusions (
            case_id TEXT NOT NULL,
            horizon INTEGER NOT NULL,
            conclusion_id TEXT NOT NULL,
            answer_id TEXT NOT NULL,
            retired_at INTEGER,
            PRIMARY KEY (case_id, horizon)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE edges (
            premise_id TEXT NOT NULL,
            dependent_id TEXT NOT NULL,
            horizon INTEGER NOT NULL,
            PRIMARY KEY (premise_id, dependent_id)
        )
        """
    )
    conn.execute("CREATE INDEX idx_edges_premise ON edges(premise_id, horizon)")
    c_rows: list[tuple[str, int, str, str, int | None]] = []
    e_rows: list[tuple[str, str, int]] = []
    for case in cases:
        cid = case.case_id
        c_rows.append((cid, 1, _conc_id(cid, 1), case.orig_answer_id, 2))
        c_rows.append((cid, 2, _conc_id(cid, 2), case.new_answer_id, None))
        for idx in range(case.hop_count):
            e_rows.append((_hop_id(cid, idx, 1), _conc_id(cid, 1), 1))
    conn.executemany("INSERT INTO conclusions VALUES (?, ?, ?, ?, ?)", c_rows)
    conn.executemany("INSERT INTO edges VALUES (?, ?, ?)", e_rows)
    conn.commit()


def _extract_active_answers(state: Any) -> dict[str, str]:
    """Extract {case_id: active_answer_id} from projected MULTI_HOP_ANSWER assertions."""
    active: dict[str, str] = {}
    for row in state.assertions.values():
        if row["predicate"] != "MULTI_HOP_ANSWER":
            continue
        if row["epistemic_status"] not in {EpistemicStatus.INFERRED, EpistemicStatus.OBSERVED}:
            continue
        subj = str(row["subject_id"])
        cid = subj.removeprefix("c").removesuffix(":query")
        active[cid] = str(row["object_ref"])
    return active


def _bfs_impact(conn: sqlite3.Connection, seeds: Sequence[str], max_horizon: int) -> set[str]:
    visited = set(seeds)
    queue = list(seeds)
    affected: set[str] = set()
    while queue:
        pid = queue.pop(0)
        for (dep_id,) in conn.execute(
            "SELECT dependent_id FROM edges WHERE premise_id = ? AND horizon <= ?",
            (pid, max_horizon),
        ).fetchall():
            affected.add(str(dep_id))
            if dep_id not in visited:
                visited.add(str(dep_id))
                queue.append(str(dep_id))
    return affected


def evaluate_split(
    split_name: str,
    path: Path,
    *,
    limit: int | None = None,
    prefix_audit_limit: int = 100,
) -> dict[str, Any]:
    """Run full replay and four-comparator evaluation on one MQuAKE split."""
    cases, parse_stats = parse_cases(path, limit=limit)

    with TemporaryDirectory(prefix=f"mquake-{split_name}-") as tmp:
        tmp_path = Path(tmp)
        kvcs_db = tmp_path / "kvcs.sqlite"
        table_db = tmp_path / "table.sqlite"

        t0 = time.perf_counter()
        with KvcsRepository.init(
            kvcs_db, work_id=f"mquake-{split_name}", edition_key="v1-v2", profile=GENERIC_PROFILE
        ) as repo:
            ingest_kvcs(repo, split_name, cases)
            kvcs_ingest_s = time.perf_counter() - t0

            # Project at horizon 1 (pre-edit) and horizon 2 (post-edit).
            t1 = time.perf_counter()
            s_h1 = project_state(repo, max_reveal_ordinal=1, use_checkpoints=False)
            s_h2 = project_state(repo, max_reveal_ordinal=2, use_checkpoints=False)
            kvcs_proj_s = time.perf_counter() - t1

            kvcs_h1 = _extract_active_answers(s_h1)
            kvcs_h2 = _extract_active_answers(s_h2)

            # TMS impact from retired hops for every case.
            t2 = time.perf_counter()
            kvcs_tms_flagged = 0
            kvcs_tms_ctrl_false_flags = 0
            per_case_kvcs_impact: dict[str, frozenset[str]] = {}
            for case in cases:
                cid = case.case_id
                impacted: set[str] = set()
                for idx in case.edit_indices:
                    res = compute_tms_impact_set(
                        repo,
                        premise_kind="assertion",
                        premise_id=_hop_id(cid, idx, 1),
                        max_reveal_ordinal=2,
                    )
                    impacted.update(str(a) for a in res["affected_assertion_ids"])
                per_case_kvcs_impact[cid] = frozenset(impacted)
                if _conc_id(cid, 1) in impacted:
                    kvcs_tms_flagged += 1
                if _ctrl_id(cid) in impacted:
                    kvcs_tms_ctrl_false_flags += 1
            kvcs_tms_s = time.perf_counter() - t2

            # Matched SQLite Version-Table + BFS Control.
            t3 = time.perf_counter()
            with closing(sqlite3.connect(table_db)) as tconn:
                init_table_control(tconn, cases)
                table_ingest_s = time.perf_counter() - t3

                t4 = time.perf_counter()
                table_h1 = {
                    str(r[0]): str(r[1])
                    for r in tconn.execute(
                        "SELECT case_id, answer_id FROM conclusions "
                        "WHERE horizon <= 1 AND (retired_at IS NULL OR retired_at > 1)"
                    ).fetchall()
                }
                table_h2 = {
                    str(r[0]): str(r[1])
                    for r in tconn.execute(
                        "SELECT case_id, answer_id FROM conclusions "
                        "WHERE horizon <= 2 AND (retired_at IS NULL OR retired_at > 2)"
                    ).fetchall()
                }
                table_proj_s = time.perf_counter() - t4

                t5 = time.perf_counter()
                table_tms_parity = 0
                for case in cases:
                    cid = case.case_id
                    seeds = [_hop_id(cid, idx, 1) for idx in case.edit_indices]
                    t_impact = _bfs_impact(tconn, seeds, max_horizon=2)
                    if t_impact == per_case_kvcs_impact[cid]:
                        table_tms_parity += 1
                table_tms_s = time.perf_counter() - t5

            # Deterministic prefix non-interference & doctor audit on a bounded subset.
            audit_cases = cases[:prefix_audit_limit]
            audit_db = tmp_path / "audit_trunc.sqlite"
            prefix_parity_ok = False
            audit_doctor_ok = False
            if audit_cases:
                with KvcsRepository.init(
                    audit_db,
                    work_id=f"mquake-{split_name}-audit",
                    edition_key="v1-only",
                    profile=GENERIC_PROFILE,
                ) as arepo:
                    # Ingest Commit 1 only for audit_cases to test prefix non-interference.
                    ops_only_c1 = []
                    doc_id = f"{DOC_PREFIX}:{split_name}"
                    ops_only_c1.append(
                        GraphOp(
                            op_kind=OpKind.REGISTER_DOCUMENT,
                            scope_id="scope:main",
                            target_id=doc_id,
                            payload={"doc_id": doc_id, "version": "v1", "authority": "published"},
                        )
                    )
                    audit_seen: set[str] = set()
                    for case in audit_cases:
                        cid = case.case_id
                        hrefs = []
                        for idx, (s, p, o) in enumerate(case.triples):
                            hid = _hop_id(cid, idx, 1)
                            subj = f"c{cid}:{s}"
                            if subj not in audit_seen:
                                audit_seen.add(subj)
                                ops_only_c1.append(
                                    GraphOp(
                                        op_kind=OpKind.ADD_ENTITY,
                                        scope_id="scope:main",
                                        target_id=subj,
                                        payload={"entity_id": subj, "entity_type": "ENTITY"},
                                    )
                                )
                            ops_only_c1.append(
                                GraphOp(
                                    op_kind=OpKind.ADD_ASSERTION,
                                    scope_id="scope:main",
                                    target_id=hid,
                                    payload={
                                        "assertion_id": hid,
                                        "subject_id": subj,
                                        "predicate": p,
                                        "object_ref": f"c{cid}:{o}",
                                        "epistemic_status": EpistemicStatus.OBSERVED,
                                    },
                                    evidence=_ev(doc_id, f"c{cid}:h{idx}:v1", f"{cid}:{idx}"),
                                )
                            )
                            hrefs.append(
                                JustificationRef(
                                    PremiseKind.ASSERTION, hid, JustificationRelation.DEPENDS_ON
                                )
                            )
                        q_subj = f"c{cid}:query"
                        if q_subj not in audit_seen:
                            audit_seen.add(q_subj)
                            ops_only_c1.append(
                                GraphOp(
                                    op_kind=OpKind.ADD_ENTITY,
                                    scope_id="scope:main",
                                    target_id=q_subj,
                                    payload={"entity_id": q_subj, "entity_type": "ENTITY"},
                                )
                            )
                        ops_only_c1.append(
                            GraphOp(
                                op_kind=OpKind.ADD_ASSERTION,
                                scope_id="scope:main",
                                target_id=_conc_id(cid, 1),
                                payload={
                                    "assertion_id": _conc_id(cid, 1),
                                    "subject_id": q_subj,
                                    "predicate": "MULTI_HOP_ANSWER",
                                    "object_ref": case.orig_answer_id,
                                    "epistemic_status": EpistemicStatus.INFERRED,
                                },
                                evidence=_ev(doc_id, f"c{cid}:conc:v1", f"{cid}:c1"),
                                premise_refs=tuple(hrefs),
                            )
                        )
                    st = arepo.stage_ops(ops_only_c1)
                    if st.ok:
                        arepo.commit(
                            message="audit commit 1",
                            reveal_ordinal=1,
                            checkpoint_config=CheckpointConfig(enabled=False),
                        )
                    trunc_h1 = _extract_active_answers(
                        project_state(arepo, max_reveal_ordinal=1, use_checkpoints=False)
                    )
                    prefix_parity_ok = all(
                        trunc_h1.get(c.case_id) == kvcs_h1.get(c.case_id) for c in audit_cases
                    )
                    audit_doctor_ok = run_doctor(arepo).ok

        # Score comparators across all cases, with per-hop and per-edit breakdowns.
        n = len(cases)
        by_hops: dict[str, Counter[str]] = defaultdict(Counter)
        by_edits: dict[str, Counter[str]] = defaultdict(Counter)
        totals: Counter[str] = Counter()

        for case in cases:
            cid = case.case_id
            h_key = f"{case.hop_count}-hop"
            e_key = f"{case.edit_count}-edit"
            k_h1_ok = kvcs_h1.get(cid) == case.orig_answer_id
            k_h2_ok = kvcs_h2.get(cid) == case.new_answer_id
            t_parity = table_h1.get(cid) == kvcs_h1.get(cid) and table_h2.get(cid) == kvcs_h2.get(
                cid
            )
            tms_ok = _conc_id(cid, 1) in per_case_kvcs_impact[cid]
            # Naive latest always returns horizon-2 answer -> leaks at horizon 1.
            naive_h1_leak = case.new_answer_id != case.orig_answer_id
            # No-dependency baseline fails to flag/retire derived conclusion at horizon 2.
            nodeps_stale_h2 = True

            for bucket in (totals, by_hops[h_key], by_edits[e_key]):
                bucket["cases"] += 1
                bucket["kvcs_h1_exact"] += int(k_h1_ok)
                bucket["kvcs_h2_exact"] += int(k_h2_ok)
                bucket["table_parity"] += int(t_parity)
                bucket["tms_recall"] += int(tms_ok)
                bucket["naive_h1_future_leaks"] += int(naive_h1_leak)
                bucket["nodeps_h2_stale_conclusions"] += int(nodeps_stale_h2)

        kvcs_bytes = kvcs_db.stat().st_size
        table_bytes = table_db.stat().st_size

    return {
        "split": split_name,
        "parse_stats": parse_stats,
        "totals": dict(totals),
        "by_hop_count": {k: dict(v) for k, v in sorted(by_hops.items())},
        "by_edit_count": {k: dict(v) for k, v in sorted(by_edits.items())},
        "comparators": {
            "kvcs": {
                "h1_exact": totals["kvcs_h1_exact"],
                "h2_exact": totals["kvcs_h2_exact"],
                "tms_recall": kvcs_tms_flagged,
                "tms_ctrl_false_flags": kvcs_tms_ctrl_false_flags,
            },
            "matched_table_bfs": {
                "h1_h2_parity": totals["table_parity"],
                "tms_exact_set_parity": table_tms_parity,
            },
            "no_dependency_baseline": {
                "h1_exact": n,
                "h2_stale_unflagged": totals["nodeps_h2_stale_conclusions"],
                "tms_recall": 0,
            },
            "naive_latest_baseline": {
                "h1_exact": n - totals["naive_h1_future_leaks"],
                "h1_future_leaks": totals["naive_h1_future_leaks"],
                "h2_exact": n,
            },
        },
        "audit_sample": {
            "sample_size": len(audit_cases),
            "prefix_truncation_parity": prefix_parity_ok,
            "doctor_ok": audit_doctor_ok,
        },
        "timing_seconds": {
            "kvcs_ingest": round(kvcs_ingest_s, 4),
            "table_ingest": round(table_ingest_s, 4),
            "kvcs_project_h1_h2": round(kvcs_proj_s, 4),
            "table_query_h1_h2": round(table_proj_s, 4),
            "kvcs_tms_all_cases": round(kvcs_tms_s, 4),
            "table_bfs_all_cases": round(table_tms_s, 4),
        },
        "storage_bytes": {"kvcs_sqlite": kvcs_bytes, "table_sqlite": table_bytes},
    }


def run_mquake_replay(
    data_dir: Path,
    *,
    limit: int | None = None,
    prefix_audit_limit: int = 100,
) -> dict[str, Any]:
    """Evaluate MQuAKE-T and MQuAKE-CF-3k-v2 strictly separately (no pooled denominators)."""
    splits = {}
    for split_name, filename in (
        ("MQuAKE-T", "MQuAKE-T.json"),
        ("MQuAKE-CF-3k-v2", "MQuAKE-CF-3k-v2.json"),
    ):
        splits[split_name] = evaluate_split(
            split_name,
            data_dir / filename,
            limit=limit,
            prefix_audit_limit=prefix_audit_limit,
        )
    return {"splits": splits}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for standalone execution."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_mquake_replay(args.data, limit=args.limit)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
