# SPDX-License-Identifier: Apache-2.0
"""Replay a forked calibration bulletin against independent, hand-frozen expectations."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import GraphOp, KvcsRepository, OpKind, compute_tms_impact_set, project_state
from kvcs_core import document_version_key as version_key

DEFAULT_FIXTURE = Path("fixtures/paper-corrections/branch-retroactive.json")
_AUTHORITY = {"preprint": 1, "published": 3}
type Row = dict[str, Any]


def _anchor(doc: str, block: str, text: str) -> Row:
    return {
        "doc_id": doc,
        "block_id": block,
        "char_start": 0,
        "char_end": len(text),
        "quote_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


class VersionTable:
    """Plain append-only version, citation, supersession and withdrawal rows by revision."""

    def __init__(self, history: list[Row]) -> None:
        self.revisions = {event["id"]: event for event in history}

    def view(self, rev: str, horizon: int, date: str) -> Row:
        versions: dict[str, Row] = {}
        excluded: set[str] = set()
        withdrawn: set[str] = set()
        citations: dict[str, str] = {}
        while rev is not None:
            event = self.revisions[rev]
            rev = event["parent"]
            if event["ordinal"] > horizon:
                continue
            for row in event["rows"]:
                if row.get("from", "") > date or (row.get("until") and date >= row["until"]):
                    continue
                match row["kind"]:
                    case "version":
                        versions[row["id"]] = row
                    case "citation":
                        citations[row["id"]] = row["version"]
                    case "supersede":
                        excluded.add(row["old"])
                    case "withdraw":
                        withdrawn.add(row["version"])
                    case other:
                        raise ValueError(f"Unknown version-table event: {other}")
        best = max(
            versions.keys() - withdrawn - excluded,
            key=lambda v: (_AUTHORITY[versions[v]["authority"]], versions[v]["from"], v),
            default=None,
        )
        return {
            "selected": best,
            "citations": citations,
            "withdrawn": sorted(withdrawn),
            "review": sorted(key for key, cited in citations.items() if cited != best),
        }

    def ordinal_only_impact(self, version: str, horizon: int) -> list[str]:
        # The fixture has direct version citations only. This is not a generic TMS.
        return sorted(
            row["id"]
            for event in self.revisions.values()
            if event["ordinal"] <= horizon
            for row in event["rows"]
            if row["kind"] == "citation" and row["version"] == version
        )


def _ops(doc: str, event: Row) -> list[GraphOp]:
    ops = []
    for index, row in enumerate(event["rows"]):
        anchor = _anchor(doc, f"{event['id']}:{index}", row["source"])
        match row["kind"]:
            case "version":
                kind, target = OpKind.REGISTER_DOCUMENT, doc
                payload = {
                    "doc_id": doc,
                    "version": row["id"],
                    "effective_from": row["from"],
                    "authority": row["authority"],
                    "content_sha256": anchor["quote_sha256"],
                }
            case "supersede":
                kind, target = OpKind.SUPERSEDE_DOCUMENT, version_key(doc, row["old"])
                payload = {
                    "doc_id": doc,
                    "from_version": row["old"],
                    "to_version": row["new"],
                    "effective_from": row["from"],
                    "reason": "Erratum",
                }
            case "citation":
                kind, target = OpKind.ADD_ASSERTION, row["id"]
                payload = {
                    "subject_id": doc,
                    "predicate": "CITES",
                    "object_ref": doc,
                    "object_version": row["version"],
                    "epistemic_status": "OBSERVED",
                    "effective_from": row["from"],
                    "effective_to": row.get("until"),
                }
            case "withdraw":
                kind, target = OpKind.RETRACT_DOCUMENT, version_key(doc, row["version"])
                payload = {"doc_id": doc, "version": row["version"], "reason": "Audit withdrawal"}
            case other:
                raise ValueError(f"Unknown KVCS input event: {other}")
        if event["parent"] is None and index == 0:
            ops.append(
                GraphOp(OpKind.ADD_ENTITY, "scope:main", doc, {"entity_type": "DOCUMENT"}, anchor)
            )
        ops.append(GraphOp(kind, "scope:main", target, payload, anchor))
    return ops


def _commit_fork(repo: KvcsRepository, doc: str, history: list[Row]) -> dict[str, str]:
    ids: dict[str, str] = {}
    genesis = repo.head_commit().commit_id
    branches = {"main"}
    tips = {}
    for event in history:
        name, branch = event["id"], event["branch"]
        parent = ids[event["parent"]] if event["parent"] is not None else genesis
        if branch not in branches:
            repo.create_branch(branch, from_rev=parent)
            branches.add(branch)
        if name in ids or repo.head_commit(branch).commit_id != parent:
            raise ValueError(f"Duplicate revision or wrong branch parent: {name}")
        staged = repo.stage_ops(_ops(doc, event), branch_name=branch)
        if not staged.ok:
            raise ValueError(f"Rejected {name}: {[r['reason_code'] for r in staged.rejections]}")
        commit = repo.commit(
            message=name,
            branch_name=branch,
            reveal_ordinal=event["ordinal"],
            chapter_boundary=event.get("checkpoint", False),
        )
        if commit.parent_ids != (parent,):
            raise RuntimeError(f"Unexpected persisted parents: {name}")
        ids[name] = tips[branch] = commit.commit_id
    if any(repo.head_commit(branch).commit_id != tip for branch, tip in tips.items()):
        raise RuntimeError("Persisted branch tips do not match the replay")
    return ids


def _projection(repo: KvcsRepository, doc: str, rev: str, h: int, date: str, cached: bool) -> Row:
    state = project_state(repo, rev=rev, max_reveal_ordinal=h, as_of=date, use_checkpoints=cached)
    selected = state.documents.get(doc, {}).get("version")
    citations = {key: claim["object_version"] for key, claim in state.assertions.items()}
    return {
        "selected": selected,
        "citations": citations,
        "withdrawn": sorted(row["version"] for row in state.document_retractions.values()),
        # Benchmark review rule over visible assertions, not a native TMS answer.
        "review": sorted(key for key, version in citations.items() if version != selected),
    }


def run_branch_replay(path: Path = DEFAULT_FIXTURE) -> Row:
    """Run native and control paths before comparing either result with frozen gold."""
    raw = path.read_bytes()
    fixture = json.loads(raw)
    history, doc, gold = fixture["history"], fixture["document"], fixture["gold"]
    table = VersionTable(history)
    cases, impacts = [], []
    views = dict(gold["views"])

    def label(view: Row) -> str:
        for name, known in views.items():
            if view == known:
                return name
        name = f"observed-{len(views) - len(gold['views']) + 1}"
        views[name] = view
        return name

    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(Path(tmp) / "fork.sqlite", work_id=doc, edition_key=doc) as repo,
    ):
        ids = _commit_fork(repo, doc, history)
        for revision, native_id in ids.items():
            for i, horizon in enumerate(gold["ordinals"]):
                frozen = gold["visible_history_by_horizon"][revision][i]
                for j, date in enumerate(gold["dates"]):
                    cases.append(
                        {
                            "revision": revision,
                            "horizon": horizon,
                            "as_of": date,
                            "gold": gold["views_by_date"][frozen][j],
                            "kvcs": label(_projection(repo, doc, native_id, horizon, date, True)),
                            "kvcs_uncached": label(
                                _projection(repo, doc, native_id, horizon, date, False)
                            ),
                            "table": label(table.view(revision, horizon, date)),
                        }
                    )
        for i, horizon in enumerate(gold["ordinals"]):
            impact = compute_tms_impact_set(
                repo,
                premise_kind="document_version",
                premise_id=version_key(doc, "original"),
                max_reveal_ordinal=horizon,
            )
            impacts.append(
                {
                    "horizon": horizon,
                    "gold": gold["ordinal_only_impact_on_original"][i],
                    "kvcs": impact["affected_assertion_ids"],
                    "table": table.ordinal_only_impact("original", horizon),
                }
            )
    scores = {
        key: sum(c[key] == c["gold"] for c in cases) for key in ("kvcs", "kvcs_uncached", "table")
    }
    return {
        "case": fixture["case"],
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "history": [
            {k: event[k] for k in ("id", "parent", "branch", "ordinal", "disclosed_on")}
            for event in history
        ],
        "gold_matches": scores,
        "projection_count": len(cases),
        "status": "match"
        if all(n == len(cases) for n in scores.values())
        and all(r["gold"] == r["kvcs"] == r["table"] for r in impacts)
        else "discrepancy",
        "views": views,
        "projections": cases,
        "ordinal_only_impact_on_original": impacts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--json", type=Path, help="Write the full report here instead of stdout")
    args = parser.parse_args()
    report = run_branch_replay(args.fixture)
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.json is None:
        print(text, end="")
    else:
        args.json.write_text(text, encoding="utf-8")
        print(f"{report['status']}: {report['gold_matches']} of {report['projection_count']}")
    return int(report["status"] != "match")


if __name__ == "__main__":
    raise SystemExit(main())
