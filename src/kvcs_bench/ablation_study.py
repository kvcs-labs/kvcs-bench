# SPDX-License-Identifier: Apache-2.0
"""Systematic 7-variant ablation battery across all 6 KVCS structural failure modes."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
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
    document_version_key,
    export_state,
    project_state,
    run_doctor,
    sha256_hex,
)
from kvcs_core.models import AuthorKind, CheckpointConfig, EpistemicStatus

ABLATORS = (
    "full_kvcs",
    "no_disclosure_horizon",
    "no_char_cutoff",
    "no_valid_time",
    "no_tms_justifications",
    "destructive_split",
    "no_scopes_no_doctor",
)


def _span(doc_id: str, start: int, text: str) -> dict[str, Any]:
    return {
        "doc_id": doc_id,
        "block_id": "all",
        "char_start": start,
        "char_end": start + len(text),
        "quote_sha256": sha256_hex(text),
        "quote": text,
    }


def _build_battery(repo: KvcsRepository) -> dict[str, Any]:
    """Populate a deterministic multi-axis battery covering all 6 failure modes."""
    doc_id = "ablation:doc"
    chunks = [
        "Initial baseline reading 10.0 published in Jan.",
        "Derived report D1 uses baseline reading 10.0.",
        "Derived report D2 chains on D1.",
        "Hypothesis note inside theory scope only.",
        "Alias suspect S1 enters west wing.",
        "Alias suspect S2 leaves via south gate.",
        "Mid-chapter clue in chapter 4.",
        "End-of-chapter secret reveal in chapter 4.",
        "Correction replaces baseline with 14.5 effective Feb.",
    ]
    pos = 0
    spans: list[dict[str, Any]] = []
    for txt in chunks:
        spans.append(_span(doc_id, pos, txt))
        pos += len(txt) + 1
    full_text = "\n".join(chunks)

    m1_span = spans[4]
    m2_span = spans[5]
    m1_id = GENERIC_PROFILE.mention_id(
        SourceSpan(**{k: v for k, v in m1_span.items() if k != "quote"}, quote=m1_span["quote"]),
        default_doc_id=doc_id,
    )
    m2_id = GENERIC_PROFILE.mention_id(
        SourceSpan(**{k: v for k, v in m2_span.items() if k != "quote"}, quote=m2_span["quote"]),
        default_doc_id=doc_id,
    )

    commits: list[tuple[int, int | None, str, list[GraphOp]]] = [
        (
            1,
            spans[0]["char_end"],
            "c1: register v1 and baseline",
            [
                GraphOp(
                    OpKind.REGISTER_DOCUMENT,
                    "scope:main",
                    doc_id,
                    {
                        "doc_id": doc_id,
                        "version": "v1",
                        "authority": "published",
                        "effective_from": "2025-01-01",
                        "content_sha256": sha256_hex(full_text),
                    },
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:sensor",
                    {"entity_id": "ent:sensor", "entity_type": "OBJECT"},
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:alias",
                    {"entity_id": "ent:alias", "entity_type": "PERSON"},
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:base_v1",
                    {
                        "assertion_id": "ast:base_v1",
                        "subject_id": "ent:sensor",
                        "predicate": "MEASURED",
                        "object_ref": "10.0",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                        "effective_from": "2025-01-01",
                    },
                    evidence=spans[0],
                ),
            ],
        ),
        (
            2,
            spans[3]["char_end"],
            "c2: derived chain, theory scope, and initial mentions",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:d1",
                    {
                        "assertion_id": "ast:d1",
                        "subject_id": "ent:sensor",
                        "predicate": "DERIVED_1",
                        "object_ref": "10.0",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=spans[1],
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:base_v1", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:d2",
                    {
                        "assertion_id": "ast:d2",
                        "subject_id": "ent:sensor",
                        "predicate": "DERIVED_2",
                        "object_ref": "10.0",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=spans[2],
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:d1", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.OPEN_SCOPE,
                    "scope:theory",
                    "scope:theory",
                    {"scope_kind": "hypothesis", "parent_scope_id": "scope:main", "title": "Hyp"},
                    evidence=spans[3],
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:theory",
                    "ast:hyp_only",
                    {
                        "assertion_id": "ast:hyp_only",
                        "subject_id": "ent:sensor",
                        "predicate": "HYPOTHESIS",
                        "object_ref": "99.9",
                        "epistemic_status": EpistemicStatus.CLAIMED,
                    },
                    evidence=spans[3],
                ),
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m1_id,
                    {
                        "mention_id": m1_id,
                        "surface": "Alias",
                        "mention_kind": "alias",
                        "source_span": m1_span,
                        "entity_id": "ent:alias",
                    },
                ),
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m2_id,
                    {
                        "mention_id": m2_id,
                        "surface": "Alias",
                        "mention_kind": "alias",
                        "source_span": m2_span,
                        "entity_id": "ent:alias",
                    },
                ),
            ],
        ),
        (
            3,
            spans[5]["char_end"],
            "c3: split entity",
            [
                GraphOp(
                    OpKind.SPLIT_ENTITY,
                    "scope:main",
                    "ent:alias",
                    {
                        "source_entity_id": "ent:alias",
                        "new_entity_id": "ent:twin",
                        "new_entity_type": "PERSON",
                        "reassigned_mention_ids": [m2_id],
                    },
                    evidence=spans[5],
                )
            ],
        ),
        (
            4,
            spans[6]["char_end"],
            "c4a: early clue in ordinal 4",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch4_early",
                    {
                        "assertion_id": "ast:ch4_early",
                        "subject_id": "ent:sensor",
                        "predicate": "CLUE",
                        "object_ref": "early",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=spans[6],
                )
            ],
        ),
        (
            4,
            spans[7]["char_end"],
            "c4b: late secret in ordinal 4",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch4_late",
                    {
                        "assertion_id": "ast:ch4_late",
                        "subject_id": "ent:sensor",
                        "predicate": "SECRET",
                        "object_ref": "spoiler",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=spans[7],
                )
            ],
        ),
        (
            5,
            spans[8]["char_end"],
            "c5: v2 supersession effective Feb",
            [
                GraphOp(
                    OpKind.REGISTER_DOCUMENT,
                    "scope:main",
                    doc_id,
                    {
                        "doc_id": doc_id,
                        "version": "v2",
                        "authority": "published",
                        "effective_from": "2025-02-01",
                        "content_sha256": sha256_hex(full_text + "\nv2"),
                    },
                ),
                GraphOp(
                    OpKind.SUPERSEDE_DOCUMENT,
                    "scope:main",
                    document_version_key(doc_id, "v1"),
                    {
                        "doc_id": doc_id,
                        "from_version": "v1",
                        "to_version": "v2",
                        "reason": "Corrected reading",
                        "effective_from": "2025-02-01",
                    },
                ),
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    "scope:main",
                    "ast:base_v1",
                    {"to_status": EpistemicStatus.SUPERSEDED, "reason": "Corrected in v2"},
                    evidence=spans[8],
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:base_v2",
                    {
                        "assertion_id": "ast:base_v2",
                        "subject_id": "ent:sensor",
                        "predicate": "MEASURED",
                        "object_ref": "14.5",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                        "effective_from": "2025-02-01",
                    },
                    evidence=spans[8],
                ),
            ],
        ),
    ]
    for ord_val, c_end, msg, ops in commits:
        st = repo.stage_ops(ops)
        if not st.ok:
            raise ValueError(f"Staging failed at {msg}: {st.rejections}")
        repo.commit(
            message=msg,
            reveal_ordinal=ord_val,
            reveal_char_end=c_end,
            author_kind=AuthorKind.DETERMINISTIC,
            author_id="ablation-study",
            checkpoint_config=CheckpointConfig(enabled=False),
        )
    return {
        "m1_id": m1_id,
        "m2_id": m2_id,
        "early_char_end": spans[6]["char_end"],
        "full_text": full_text,
    }


def _evaluate_variant(repo: KvcsRepository, meta: dict[str, Any], variant: str) -> dict[str, bool]:
    """Measure the 6 structural checks on *repo* under ablation *variant*."""
    # 1. Disclosure horizon non-interference (query at ordinal 1 must not see ordinal 5 v2).
    if variant == "no_disclosure_horizon":
        s_h1 = project_state(repo, max_reveal_ordinal=None)
    else:
        s_h1 = project_state(repo, max_reveal_ordinal=1)
    disclosure_ok = (
        "ast:base_v1" in s_h1.assertions
        and s_h1.assertions["ast:base_v1"]["epistemic_status"] == EpistemicStatus.OBSERVED
        and "ast:base_v2" not in s_h1.assertions
    )

    # 2. Character-level boundary (ordinal 4 at early_char_end must hide ast:ch4_late).
    if variant in {"no_char_cutoff", "no_disclosure_horizon"}:
        s_char = project_state(repo, max_reveal_ordinal=4, max_char_end=None)
    else:
        s_char = project_state(repo, max_reveal_ordinal=4, max_char_end=meta["early_char_end"])
    char_ok = ("ast:ch4_early" in s_char.assertions) and ("ast:ch4_late" not in s_char.assertions)

    # 3. Valid-time as_of filtering (at ordinal 5, as_of="2025-01-15" must select v1, not v2).
    if variant == "no_valid_time":
        s_jan = project_state(repo, max_reveal_ordinal=5, as_of=None)
    else:
        s_jan = project_state(repo, max_reveal_ordinal=5, as_of="2025-01-15")
    valid_time_ok = s_jan.documents["ablation:doc"]["version"] == "v1"

    # 4. Transitive TMS impact (retracting/superseding ast:base_v1 must flag d1 and d2).
    if variant == "no_tms_justifications":
        impacted: set[str] = set()
    else:
        imp = compute_tms_impact_set(
            repo, premise_kind="assertion", premise_id="ast:base_v1", max_reveal_ordinal=5
        )
        impacted = set(imp["affected_assertion_ids"])
    tms_ok = impacted == {"ast:d1", "ast:d2"}

    # 5. Non-destructive split (at ordinal 2 m2 binds to ent:alias; at 3 -> ent:twin).
    s_h2 = project_state(repo, max_reveal_ordinal=2)
    s_h3 = project_state(repo, max_reveal_ordinal=3)
    if variant == "destructive_split":
        h2_entity = s_h3.mention_bindings[meta["m2_id"]]["entity_id"]
    else:
        h2_entity = s_h2.mention_bindings[meta["m2_id"]]["entity_id"]
    split_ok = (
        h2_entity == "ent:alias" and s_h3.mention_bindings[meta["m2_id"]]["entity_id"] == "ent:twin"
    )

    # 6. Scope isolation + doctor/publication quote-stripping gate.
    if variant == "no_scopes_no_doctor":
        s_main = project_state(repo, max_reveal_ordinal=5, scope_filter=None)
        doc_ok = False
        quote_stripped = False
    else:
        s_main = project_state(repo, max_reveal_ordinal=5, scope_filter="scope:main")
        doc_ok = run_doctor(repo, block_texts={"all": meta["full_text"]}).ok
        exported = export_state(repo, publication=True)
        quote_stripped = '"quote"' not in json.dumps(exported["state"])
    scope_pub_ok = ("ast:hyp_only" not in s_main.assertions) and doc_ok and quote_stripped

    return {
        "disclosure_horizon": disclosure_ok,
        "char_cutoff": char_ok,
        "valid_time_as_of": valid_time_ok,
        "tms_transitive_impact": tms_ok,
        "non_destructive_split": split_ok,
        "scope_and_publication_gate": scope_pub_ok,
    }


def run_ablation_study() -> dict[str, Any]:
    """Execute the 7-variant systematic KVCS ablation battery."""
    with TemporaryDirectory(prefix="kvcs-ablation-") as tmp:
        db = Path(tmp) / "ablation.sqlite"
        with KvcsRepository.init(
            db, work_id="ablation-battery", edition_key="b1", profile=GENERIC_PROFILE
        ) as repo:
            meta = _build_battery(repo)
            results: dict[str, Any] = {}
            for variant in ABLATORS:
                checks = _evaluate_variant(repo, meta, variant)
                results[variant] = {
                    "passed": sum(checks.values()),
                    "total": len(checks),
                    "checks": checks,
                }
    return {"variants": list(ABLATORS), "results": results}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for the ablation study."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_ablation_study()
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
