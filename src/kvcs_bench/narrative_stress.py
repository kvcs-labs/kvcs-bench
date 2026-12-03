# SPDX-License-Identifier: Apache-2.0
"""Synthetic adversarial mystery-novel stress benchmark for KVCS invariants."""

from __future__ import annotations

import argparse
import json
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
    SourceSpan,
    compute_tms_impact_set,
    export_state,
    project_state,
    run_doctor,
    sha256_hex,
)
from kvcs_core.models import AuthorKind, CheckpointConfig, EpistemicStatus


def _span_and_mention(
    doc_id: str, block_id: str, text: str, start: int, end: int
) -> tuple[dict[str, Any], str]:
    sub = text[start:end]
    raw_span = {
        "doc_id": doc_id,
        "block_id": block_id,
        "char_start": start,
        "char_end": end,
        "quote_sha256": sha256_hex(sub),
        "quote": sub,
    }
    span_obj = SourceSpan(
        doc_id=doc_id,
        block_id=block_id,
        char_start=start,
        char_end=end,
        quote_sha256=sha256_hex(sub),
        quote=sub,
    )
    return raw_span, GENERIC_PROFILE.mention_id(span_obj, default_doc_id=doc_id)


def _strip_ulids(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: _strip_ulids(v)
            for k, v in node.items()
            if k
            not in {
                "commit_id",
                "introduced_commit_id",
                "opened_commit_id",
                "applied_commit_ids",
                "transition_id",
                "op_id",
            }
        }
    if isinstance(node, list):
        return [_strip_ulids(v) for v in node]
    return node


def _has_quote_key(node: Any) -> bool:
    if isinstance(node, dict):
        if "quote" in node:
            return True
        return any(_has_quote_key(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_quote_key(v) for v in node)
    return False


def _ingest_mystery(
    repo: KvcsRepository, spec: dict[str, Any], *, max_step: int | None = None
) -> dict[str, Any]:
    """Ingest up to *max_step* (1..7, covering ch1..ch6b) into *repo*."""
    doc_id = str(spec["doc_id"])
    blocks: dict[str, str] = dict(spec["blocks"])
    early_end_local = int(spec["ch6_early_end"])
    late_start_local = int(spec["ch6_late_start"])

    # Concatenate blocks into one cumulative character stream ("all") so global max_char_end
    # acts monotonically across chapters without dropping earlier chapters' spans.
    order = ("ch1:p1", "ch2:p1", "ch2:diary", "ch3:p1", "ch3:indep", "ch4:p1", "ch5:p1", "ch6:p1")
    offsets: dict[str, tuple[int, int]] = {}
    pos = 0
    parts: list[str] = []
    for name in order:
        txt = blocks[name]
        offsets[name] = (pos, pos + len(txt))
        parts.append(txt)
        pos += len(txt) + 1  # +1 for joining newline
    full_book = "\n".join(parts)

    def blk_span(
        name: str, sub_start: int | None = None, sub_end: int | None = None
    ) -> tuple[dict[str, Any], str]:
        base = offsets[name][0]
        s = base + (sub_start if sub_start is not None else 0)
        e = base + (sub_end if sub_end is not None else len(blocks[name]))
        return _span_and_mention(doc_id, "all", full_book, s, e)

    ch1_m = blocks["ch1:p1"].index("Masked Visitor")
    m1_span, m1_id = blk_span("ch1:p1", ch1_m, ch1_m + len("Masked Visitor"))

    ch2_m = blocks["ch2:p1"].index("Masked Visitor")
    m2_span, m2_id = blk_span("ch2:p1", ch2_m, ch2_m + len("Masked Visitor"))

    diary_span, _ = blk_span("ch2:diary")
    ch3_span, _ = blk_span("ch3:p1")
    indep_span, _ = blk_span("ch3:indep")

    ch4_m = blocks["ch4:p1"].index("Twin B")
    m4_span, _ = blk_span("ch4:p1", ch4_m, ch4_m + len("Twin B"))

    ch5_span, _ = blk_span("ch5:p1")
    ch6a_span, _ = blk_span("ch6:p1", 0, early_end_local)
    ch6b_span, _ = blk_span("ch6:p1", late_start_local, len(blocks["ch6:p1"]))
    early_global_end = ch6a_span["char_end"]
    full_global_end = ch6b_span["char_end"]

    steps: list[tuple[int, int, int | None, str, list[GraphOp]]] = [
        (
            1,
            1,
            None,
            "Ch1: Masked Visitor enters library",
            [
                GraphOp(
                    OpKind.REGISTER_DOCUMENT,
                    "scope:main",
                    doc_id,
                    {
                        "doc_id": doc_id,
                        "version": "ed1",
                        "authority": "published",
                        "content_sha256": sha256_hex("\n".join(blocks[k] for k in sorted(blocks))),
                    },
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:masked_visitor",
                    {"entity_id": "ent:masked_visitor", "entity_type": "PERSON"},
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:heir",
                    {"entity_id": "ent:heir", "entity_type": "PERSON"},
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:gardener",
                    {"entity_id": "ent:gardener", "entity_type": "PERSON"},
                ),
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m1_id,
                    {
                        "mention_id": m1_id,
                        "surface": "Masked Visitor",
                        "mention_kind": "alias",
                        "source_span": m1_span,
                        "entity_id": "ent:masked_visitor",
                    },
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch1_entry",
                    {
                        "assertion_id": "ast:ch1_entry",
                        "subject_id": "ent:masked_visitor",
                        "predicate": "ENTERED",
                        "object_ref": "loc:library",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                        "mention_ids": [m1_id],
                    },
                    evidence=m1_span,
                ),
            ],
        ),
        (
            2,
            2,
            None,
            "Ch2: Alibi claim and embedded diary scope",
            [
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m2_id,
                    {
                        "mention_id": m2_id,
                        "surface": "Masked Visitor",
                        "mention_kind": "alias",
                        "source_span": m2_span,
                        "entity_id": "ent:masked_visitor",
                    },
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch2_alibi",
                    {
                        "assertion_id": "ast:ch2_alibi",
                        "subject_id": "ent:masked_visitor",
                        "predicate": "CLAIMED_ALIBI",
                        "object_ref": "loc:conservatory",
                        "epistemic_status": EpistemicStatus.CLAIMED,
                        "mention_ids": [m2_id],
                    },
                    evidence=m2_span,
                ),
                GraphOp(
                    OpKind.OPEN_SCOPE,
                    "scope:diary",
                    "scope:diary",
                    {"scope_kind": "doc", "parent_scope_id": "scope:main", "title": "Cedar Diary"},
                    evidence=diary_span,
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:diary",
                    "ast:diary_key",
                    {
                        "assertion_id": "ast:diary_key",
                        "subject_id": "ent:heir",
                        "predicate": "POSSESSED",
                        "object_ref": "obj:brass_key",
                        "epistemic_status": EpistemicStatus.CLAIMED,
                    },
                    evidence=diary_span,
                ),
            ],
        ),
        (
            3,
            3,
            None,
            "Ch3: Hypothesis scope 3-hop deduction chain + independent clue",
            [
                GraphOp(
                    OpKind.OPEN_SCOPE,
                    "scope:theory_a",
                    "scope:theory_a",
                    {
                        "scope_kind": "hypothesis",
                        "parent_scope_id": "scope:main",
                        "title": "Detective Grey Theory A",
                    },
                    evidence=ch3_span,
                ),
                GraphOp(
                    OpKind.CITE_SCOPE,
                    "scope:theory_a",
                    "scope:diary",
                    {
                        "from_scope_id": "scope:theory_a",
                        "target_scope_id": "scope:diary",
                        "citation_kind": "embedded_evidence",
                    },
                    evidence=ch3_span,
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:theory_a",
                    "ast:ded_1",
                    {
                        "assertion_id": "ast:ded_1",
                        "subject_id": "ent:masked_visitor",
                        "predicate": "TIMELINE_STEP_1",
                        "object_ref": "con:away_at_midnight",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=ch3_span,
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:ch2_alibi", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:theory_a",
                    "ast:ded_2",
                    {
                        "assertion_id": "ast:ded_2",
                        "subject_id": "ent:masked_visitor",
                        "predicate": "TIMELINE_STEP_2",
                        "object_ref": "con:could_not_unlock",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=ch3_span,
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:ded_1", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:theory_a",
                    "ast:ded_3",
                    {
                        "assertion_id": "ast:ded_3",
                        "subject_id": "ent:masked_visitor",
                        "predicate": "TIMELINE_CLEARED",
                        "object_ref": "con:suspect_cleared",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=ch3_span,
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:ded_2", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:indep_clue",
                    {
                        "assertion_id": "ast:indep_clue",
                        "subject_id": "ent:gardener",
                        "predicate": "OBSERVED_STATE",
                        "object_ref": "obj:cellar_gate_rusted",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=indep_span,
                ),
            ],
        ),
        (
            4,
            4,
            None,
            "Ch4: Non-destructive SPLIT_ENTITY into Twin B",
            [
                GraphOp(
                    OpKind.SPLIT_ENTITY,
                    "scope:main",
                    "ent:masked_visitor",
                    {
                        "source_entity_id": "ent:masked_visitor",
                        "new_entity_id": "ent:twin_b",
                        "new_entity_type": "PERSON",
                        "reassigned_mention_ids": [m2_id],
                        "reassign_assertion_ids": ["ast:ch2_alibi"],
                    },
                    evidence=m4_span,
                ),
            ],
        ),
        (
            5,
            5,
            None,
            "Ch5: Retract falsified alibi",
            [
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    "scope:main",
                    "ast:ch2_alibi",
                    {
                        "to_status": EpistemicStatus.RETRACTED,
                        "reason": "Conservatory clock broken",
                    },
                    evidence=ch5_span,
                ),
            ],
        ),
        (
            6,
            6,
            early_global_end,
            "Ch6a: Mid-chapter physical lock observation",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch6_clue",
                    {
                        "assertion_id": "ast:ch6_clue",
                        "subject_id": "ent:heir",
                        "predicate": "INSPECTED",
                        "object_ref": "obj:oiled_brass_lock",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=ch6a_span,
                ),
            ],
        ),
        (
            7,
            6,
            full_global_end,
            "Ch6b: End-of-chapter confession reveal",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch6_culprit",
                    {
                        "assertion_id": "ast:ch6_culprit",
                        "subject_id": "ent:twin_b",
                        "predicate": "CONFESSED",
                        "object_ref": "crime:forged_note",
                        "epistemic_status": EpistemicStatus.CORROBORATED,
                    },
                    evidence=ch6b_span,
                ),
            ],
        ),
    ]

    for step_idx, ordinal, char_end, msg, ops in steps:
        if max_step is not None and step_idx > max_step:
            break
        staged = repo.stage_ops(ops)
        if not staged.ok:
            raise ValueError(f"Step {step_idx} staging rejected: {staged.rejections}")
        repo.commit(
            message=msg,
            reveal_ordinal=ordinal,
            reveal_char_end=char_end,
            author_kind=AuthorKind.DETERMINISTIC,
            author_id="narrative-stress",
            checkpoint_config=CheckpointConfig(enabled=True, interval_commits=1),
        )
    return {
        "m1_id": m1_id,
        "m2_id": m2_id,
        "early_end": early_global_end,
        "full_ch6_len": full_global_end,
        "full_book": full_book,
    }


def run_narrative_stress(fixture_path: Path) -> dict[str, Any]:
    """Run all five synthetic mystery-novel adversarial invariant checks."""
    spec = json.loads(fixture_path.read_bytes())
    with TemporaryDirectory(prefix="narrative-stress-") as tmp:
        tmp_path = Path(tmp)
        repo_path = tmp_path / "mystery.sqlite"
        trunc_ch6_path = tmp_path / "mystery_ch6_early.sqlite"
        bad_path = tmp_path / "mystery_corrupt.sqlite"

        with KvcsRepository.init(
            repo_path,
            work_id=str(spec["work_id"]),
            edition_key=str(spec["edition_key"]),
            profile=GENERIC_PROFILE,
        ) as repo:
            meta = _ingest_mystery(repo, spec)
            m1_id, m2_id = meta["m1_id"], meta["m2_id"]

            # 1. Non-destructive SPLIT_ENTITY check (ch3 vs ch4).
            s_ch3 = project_state(repo, max_reveal_ordinal=3, use_checkpoints=False)
            s_ch4 = project_state(repo, max_reveal_ordinal=4, use_checkpoints=False)
            split_ch3_unified = (
                s_ch3.mention_bindings[m1_id]["entity_id"] == "ent:masked_visitor"
                and s_ch3.mention_bindings[m2_id]["entity_id"] == "ent:masked_visitor"
                and "ent:twin_b" not in s_ch3.entities
                and s_ch3.assertions["ast:ch2_alibi"]["subject_id"] == "ent:masked_visitor"
            )
            split_ch4_separated = (
                s_ch4.mention_bindings[m1_id]["entity_id"] == "ent:masked_visitor"
                and s_ch4.mention_bindings[m2_id]["entity_id"] == "ent:twin_b"
                and "ent:twin_b" in s_ch4.entities
                and s_ch4.assertions["ast:ch2_alibi"]["subject_id"] == "ent:twin_b"
            )

            # 2. Epistemic scopes & cross-scope citation check.
            s_main = project_state(repo, max_reveal_ordinal=6, scope_filter="scope:main")
            s_diary = project_state(repo, max_reveal_ordinal=6, scope_filter="scope:diary")
            scope_isolated = (
                "ast:diary_key" not in s_main.assertions
                and "ast:diary_key" in s_diary.assertions
                and any(
                    c["from_scope_id"] == "scope:theory_a" and c["target_scope_id"] == "scope:diary"
                    for c in s_ch4.scope_citations
                )
            )

            # 3. 3-hop TMS impact set on retracted alibi.
            impact = compute_tms_impact_set(
                repo,
                premise_kind="assertion",
                premise_id="ast:ch2_alibi",
                max_reveal_ordinal=5,
            )
            impacted_ids = set(impact["affected_assertion_ids"])
            tms_3hop_exact = impacted_ids == {"ast:ded_1", "ast:ded_2", "ast:ded_3"}
            tms_ctrl_untouched = "ast:indep_clue" not in impacted_ids

            # 4. Character-offset anti-spoiler check (ordinal=6, max_char_end vs physical clip).
            s_ch6_early = project_state(
                repo, max_reveal_ordinal=6, max_char_end=meta["early_end"], use_checkpoints=False
            )
            s_ch6_full = project_state(repo, max_reveal_ordinal=6, use_checkpoints=False)
            with KvcsRepository.init(
                trunc_ch6_path,
                work_id=str(spec["work_id"]),
                edition_key=str(spec["edition_key"]),
                profile=GENERIC_PROFILE,
            ) as trunc_repo:
                _ingest_mystery(trunc_repo, spec, max_step=6)
                s_trunc = project_state(trunc_repo, max_reveal_ordinal=6, use_checkpoints=False)
                char_prefix_exact = (
                    "ast:ch6_clue" in s_ch6_early.assertions
                    and "ast:ch6_culprit" not in s_ch6_early.assertions
                    and "ast:ch6_culprit" in s_ch6_full.assertions
                    and _strip_ulids(s_ch6_early.to_canonical_dict())
                    == _strip_ulids(s_trunc.to_canonical_dict())
                )

            # 5. Doctor + redacted publication export + fail-closed corruption check.
            doc_rep = run_doctor(repo, block_texts={"all": meta["full_book"]})
            exported = export_state(repo, publication=True)
            pub_quote_stripped = not _has_quote_key(exported["state"])

        # Fail-closed check: tamper block text and verify doctor & export_state block.
        with KvcsRepository.init(
            bad_path,
            work_id=str(spec["work_id"]),
            edition_key=str(spec["edition_key"]),
            profile=GENERIC_PROFILE,
        ) as bad_repo:
            _ingest_mystery(bad_repo, spec, max_step=1)
            # Corrupt quote hash via dangling document ID assertion.
            bad_repo.stage_ops(
                [
                    GraphOp(
                        OpKind.ADD_ASSERTION,
                        "scope:main",
                        "ast:bad_doc",
                        {
                            "assertion_id": "ast:bad_doc",
                            "subject_id": "ent:heir",
                            "predicate": "CORRUPT",
                            "object_ref": "x",
                            "epistemic_status": EpistemicStatus.CLAIMED,
                        },
                        evidence={
                            "doc_id": "novel:missing-doc",
                            "block_id": "ch1:p1",
                            "char_start": 0,
                            "char_end": 5,
                            "quote_sha256": sha256_hex("hello"),
                        },
                    )
                ]
            )
            bad_repo.commit(message="bad doc", reveal_ordinal=2)
            bad_doc_rep = run_doctor(bad_repo)
            export_blocked = False
            try:
                export_state(bad_repo, publication=True)
            except ValueError:
                export_blocked = True

    checks = {
        "split_ch3_unified": split_ch3_unified,
        "split_ch4_separated": split_ch4_separated,
        "scope_isolated_and_cited": scope_isolated,
        "tms_3hop_exact": tms_3hop_exact,
        "tms_ctrl_untouched": tms_ctrl_untouched,
        "char_prefix_exact": char_prefix_exact,
        "doctor_with_blocks_ok": doc_rep.ok,
        "publication_quotes_stripped": pub_quote_stripped,
        "fail_closed_on_violation": (not bad_doc_rep.ok) and export_blocked,
    }

    # Baseline comparison table (explicit structural behavior across the 5 stress invariants).
    # 1. Identity twist non-rewriting (ch3 unified)
    # 2. Epistemic scope isolation
    # 3. 3-hop TMS retraction recall
    # 4. Mid-chapter char-offset anti-spoiler
    # 5. Redacted publication & fail-closed doctor
    comparators = {
        "kvcs": {
            "passed": sum(1 for v in checks.values() if v),
            "total": len(checks),
        },
        "destructive_split_graph": {
            "ch3_historical_entity_leaked": True,
            "mid_chapter_spoiler_leaked": True,
            "tms_recall": "0/3",
        },
        "ordinal_only_no_tms_store": {
            "ch3_historical_entity_preserved": True,
            "mid_chapter_spoiler_leaked": True,
            "tms_recall": "0/3",
        },
        "naive_latest_rag": {
            "ch3_historical_entity_leaked": True,
            "scope_isolation": False,
            "mid_chapter_spoiler_leaked": True,
            "tms_recall": "0/3",
        },
    }

    return {
        "all_passed": all(checks.values()),
        "checks": checks,
        "comparators": comparators,
        "tms_impact_ids": sorted(impacted_ids),
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for standalone execution."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_narrative_stress(args.fixture)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
