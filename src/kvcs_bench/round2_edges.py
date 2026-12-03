# SPDX-License-Identifier: Apache-2.0
"""Exhaustively perturb disclosed dependency edges in the two development cases."""

from __future__ import annotations

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import KvcsRepository, compute_tms_impact_set

from kvcs_bench.paper_corrections import Record, _build_graph, _plain_graph_impact


def run_edge_study(path: Path) -> dict[str, Any]:
    """Measure single-edge and combined errors against fixed downstream review labels.

    Args:
        path: A paper-corrections fixture with an annotated clean graph and review task.

    Returns:
        Case counts and per-perturbation false negatives, false positives and parity.
    """
    raw = path.read_bytes()
    src = json.loads(raw)
    records = {r["id"]: Record(**r) for r in src["records"]}
    task = src["review_task"]
    root, h = task["root"], task["horizon"]
    eligible = {r.id for r in records.values() if r.field is None and r.visible(h)}
    pristine = {tuple(e) for e in src["edge_variants"]["clean"]}
    gold = set(task["expected"])
    if not gold <= eligible:
        raise ValueError("Gold outside the fixed review pool")
    clean = _plain_graph_impact(records, [list(e) for e in pristine], root, h)
    drops = sorted(e for e in pristine if records[e[1]].ordinal <= h)
    inserts = [(root, dst) for dst in sorted(eligible - clean - gold)]
    rows = []
    with TemporaryDirectory() as temp:
        for i, (drop, add) in enumerate(product([None, *drops], [None, *inserts])):
            edges = pristine.copy()
            if drop is not None:
                edges.remove(drop)
            if add is not None:
                edges.add(add)
            as_lists = [list(e) for e in sorted(edges)]
            plain = _plain_graph_impact(records, as_lists, root, h)
            with KvcsRepository.init(
                Path(temp) / f"{i}.sqlite", work_id="edge-study", edition_key="edge-study"
            ) as repo:
                _build_graph(repo, records, as_lists, src["replacements"])
                impact = compute_tms_impact_set(
                    repo, premise_kind="assertion", premise_id=root, max_reveal_ordinal=h
                )
            kvcs = set(impact["affected_assertion_ids"])
            pred = kvcs & eligible
            rows.append(
                {
                    "kind": ("drop_add" if add else "drop")
                    if drop
                    else ("add" if add else "clean"),
                    "drop": drop,
                    "add": add,
                    "parity": plain == kvcs,
                    "fn": sorted(gold - pred),
                    "fp": sorted(pred - gold),
                    "tp": len(gold & pred),
                    "undisclosed_reached": sorted(k for k in kvcs if records[k].ordinal > h),
                }
            )
    summary = {}
    for kind in ("clean", "drop", "add", "drop_add"):
        group = [r for r in rows if r["kind"] == kind]
        if not group:
            continue
        summary[kind] = {
            "scenarios": len(group),
            "perfect_review_sets": sum(not r["fn"] and not r["fp"] for r in group),
            "max_missed": max(len(r["fn"]) for r in group),
            "max_false_flags": max(len(r["fp"]) for r in group),
            "total_missed": sum(len(r["fn"]) for r in group),
            "total_false_flags": sum(len(r["fp"]) for r in group),
        }
    return {
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "horizon": h,
        "eligible": len(eligible),
        "gold_positives": len(gold),
        "summary": summary,
        "rows": rows,
        "all_parity": all(r["parity"] for r in rows),
        "zero_future_reach": all(not r["undisclosed_reached"] for r in rows),
    }


def main() -> int:
    """Run the two fixed development cases and return nonzero on parity or horizon drift."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--json", required=True, type=Path)
    args = parser.parse_args()
    cases = {
        key: run_edge_study(args.fixtures / f"{key}.json") for key in ("fig5c", "planck-relike")
    }
    report = {"protocol": "round2-edges-v1", "cases": cases}
    with args.json.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return int(not all(c["all_parity"] and c["zero_future_reach"] for c in cases.values()))


if __name__ == "__main__":
    raise SystemExit(main())
