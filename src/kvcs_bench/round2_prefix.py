# SPDX-License-Identifier: Apache-2.0
"""Compare evidence span clipping with physical history prefixes inside one bulletin."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from kvcs_core import (
    GraphOp,
    JustificationRef,
    KvcsRepository,
    OpKind,
    PremiseKind,
    compute_tms_impact_set,
    project_state,
    run_doctor,
    sha256_hex,
)

SCOPE = "scope:main"


def _ingest(repo, events, ordinal, source):
    setup = [
        GraphOp(
            OpKind.REGISTER_DOCUMENT, SCOPE, "bulletin", {"doc_id": "bulletin", "version": "v1"}
        ),
        GraphOp(OpKind.ADD_ENTITY, SCOPE, "station", {"entity_type": "CONCEPT"}),
    ]
    if not repo.stage_ops(setup).ok:
        raise ValueError("Setup rejected")
    repo.commit(message="Open bulletin", reveal_ordinal=ordinal, reveal_char_end=0)
    for event in events:
        key = event["id"]
        span = {
            "doc_id": "bulletin",
            "block_id": "all",
            "char_start": event["start"],
            "char_end": event["end"],
            "quote_sha256": sha256_hex(event["line"]),
        }
        refs = (
            (JustificationRef(PremiseKind.ASSERTION, event["premise"]),)
            if "premise" in event
            else ()
        )
        ops = [
            GraphOp(
                OpKind.ADD_ASSERTION,
                SCOPE,
                key,
                {
                    "subject_id": "station",
                    "predicate": "RECORDS",
                    "object_ref": key,
                    "epistemic_status": "CLAIMED",
                },
                evidence=span,
                premise_refs=refs,
            )
        ]
        if old := event.get("replaces"):
            ops.append(
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    SCOPE,
                    old,
                    {
                        "assertion_id": old,
                        "to_status": "SUPERSEDED",
                        "reason": "Bulletin correction",
                    },
                    evidence=span,
                )
            )
        if not repo.stage_ops(ops).ok:
            raise ValueError("Event rejected")
        repo.commit(
            message="Disclose bulletin entry", reveal_ordinal=ordinal, reveal_char_end=event["end"]
        )
    if not run_doctor(repo, block_texts={"all": source}).ok:
        raise ValueError("Bulletin anchor verification failed")


def _native(repo, ordinal, limit=None):
    state = project_state(repo, max_reveal_ordinal=ordinal, max_char_end=limit)
    statuses = {k: v["epistemic_status"] for k, v in state.assertions.items()}
    if set(statuses.values()) - {"CLAIMED", "SUPERSEDED"}:
        raise ValueError("Unexpected status")
    return {
        "active": sorted(k for k, s in statuses.items() if s == "CLAIMED"),
        "retired": sorted(k for k, s in statuses.items() if s == "SUPERSEDED"),
    }


def run(path: Path) -> dict:
    """Return per-boundary matches, and the consequences of using ordinal-only reads.

    Args:
        path: Frozen single-block fixture with independently enumerated active/retired IDs.

    Returns:
        A JSON-ready semantic report; no query latency or generation results.
    """
    raw = path.read_bytes()
    spec = json.loads(raw)
    events = spec["events"]
    ordinal = spec["ordinal"]
    source = "\n".join(e["line"] for e in events)
    ends = {None: 0}
    pos = 0
    for e in events:
        e["start"] = pos
        e["end"] = pos + len(e["line"])
        pos = e["end"] + 1
        ends[e["id"]] = e["end"]
    rows = []
    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(Path(tmp) / "full.sqlite", work_id="prefix", edition_key="v1") as full,
    ):
        _ingest(full, events, ordinal, source)
        ordinal_view = _native(full, ordinal)
        impact = compute_tms_impact_set(
            full, premise_kind="assertion", premise_id=events[0]["id"], max_reveal_ordinal=ordinal
        )
        for i, q in enumerate(spec["queries"]):
            limit = ends[q["after"]] + q["offset"]
            visible = [e for e in events if e["end"] <= limit]
            ids = {e["id"] for e in visible}
            retired = {e["replaces"] for e in visible if "replaces" in e}
            table = {"active": sorted(ids - retired), "retired": sorted(retired)}
            gold = {k: q[k] for k in ("active", "retired")}
            with KvcsRepository.init(
                Path(tmp) / f"{i}.sqlite", work_id="prefix", edition_key="v1"
            ) as partial:
                _ingest(partial, visible, ordinal, source[:limit])
                physical = _native(partial, ordinal)
            actual = _native(full, ordinal, limit)
            rows.append(
                {
                    "char_end": limit,
                    "gold": gold,
                    "kvcs": actual,
                    "kvcs_gold": actual == gold,
                    "physical_gold": physical == gold,
                    "table_gold": table == gold,
                    "ordinal_only_gold": ordinal_view == gold,
                    "ordinal_only_future_ids": sorted(
                        (set(ordinal_view["active"]) | set(ordinal_view["retired"])) - ids
                    ),
                    "ordinal_only_impact_future_ids": sorted(
                        set(impact["affected_assertion_ids"]) - ids
                    ),
                }
            )
    return {
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "rows": rows,
        "matches": {
            k: sum(r[k] for r in rows)
            for k in ("kvcs_gold", "physical_gold", "table_gold", "ordinal_only_gold")
        },
    }


def main() -> int:
    """Write one readback report and fail on clipped/reference mismatches."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture", required=True, type=Path)
    p.add_argument("--json", required=True, type=Path)
    args = p.parse_args()
    report = run(args.fixture)
    with args.json.open("x", encoding="utf-8") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    return int(
        any(
            report["matches"][k] != len(report["rows"])
            for k in ("kvcs_gold", "physical_gold", "table_gold")
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
