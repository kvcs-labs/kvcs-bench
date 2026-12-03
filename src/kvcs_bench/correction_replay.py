# SPDX-License-Identifier: Apache-2.0
"""Replay a linear correction history with two independently projected stores."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import KvcsRepository, compute_tms_impact_set, project_state, sha256_hex

from kvcs_bench.paper_corrections import Record, _build_graph, _evidence

_CHECKS = (
    "kvcs_gold_match",
    "table_gold_match",
    "kvcs_matches_physical_prefix",
    "table_matches_kvcs",
)


def _paths(root: str, edges: set[tuple[str, str]]) -> dict[str, list[str]]:
    """Return one canonical shortest path from the retired premise to each dependent."""
    children: dict[str, list[str]] = defaultdict(list)
    for source, target in sorted(edges):
        children[source].append(target)
    paths = {root: [root]}
    queue = deque([root])
    while queue:
        source = queue.popleft()
        for target in children[source]:
            if target not in paths:
                paths[target] = [*paths[source], target]
                queue.append(target)
    del paths[root]
    return paths


def _review(
    cards: dict[str, dict[str, Any]], root: str, edges: set[tuple[str, str]], reached: set[str]
) -> dict[str, Any]:
    paths = _paths(root, edges)
    if paths.keys() != reached:
        raise ValueError("Impact IDs do not match the recorded dependency paths")
    return {
        "historically_affected": sorted(reached),
        "edges": sorted([source, target] for source, target in edges),
        "needs_review": {
            target: [{"id": node, "evidence": cards[node]["evidence"]} for node in paths[target]]
            for target in sorted(reached)
            if cards[target]["status"] == "CLAIMED"
        },
    }


def _plain_view(
    records: dict[str, Record], edges: list[list[str]], replacements: dict[str, str], horizon: int
) -> dict[str, Any]:
    """Replay an equally informed version table and its adjacency list at a horizon."""
    cards = {
        key: {"status": "CLAIMED", "ordinal": record.ordinal, "evidence": _evidence(record)}
        for key, record in records.items()
        if record.ordinal <= horizon
    }
    transitions = {}
    for old, new in replacements.items():
        if new in cards:
            cards[old]["status"] = "SUPERSEDED"
            transitions[old] = {
                "ordinal": cards[new]["ordinal"],
                "evidence": cards[new]["evidence"],
            }
    disclosed_edges = {(src, dst) for src, dst in edges if src in cards and dst in cards}
    reviews = {}
    for root in transitions:
        reached = set(_paths(root, disclosed_edges))
        traversed = {edge for edge in disclosed_edges if edge[0] in reached or edge[0] == root}
        reviews[root] = _review(cards, root, traversed, reached)
    return {"cards": cards, "transitions": transitions, "reviews": reviews}


def _kvcs_view(repo: KvcsRepository, horizon: int) -> dict[str, Any]:
    state = project_state(repo, max_reveal_ordinal=horizon)
    cards = {
        key: {
            "status": node["epistemic_status"],
            "ordinal": node["reveal_ordinal"],
            "evidence": node["evidence"],
        }
        for key, node in state.assertions.items()
    }
    transitions = {
        node["assertion_id"]: {"ordinal": node["reveal_ordinal"], "evidence": node["evidence"]}
        for node in state.assertion_transitions
        if node["to_status"] == "SUPERSEDED"
    }
    reviews = {}
    for root in transitions:
        impact = compute_tms_impact_set(
            repo, premise_kind="assertion", premise_id=root, max_reveal_ordinal=horizon
        )
        edges = {(edge["from_id"], edge["target_id"]) for edge in impact["edges"]}
        reviews[root] = _review(cards, root, edges, set(impact["affected_assertion_ids"]))
    return {"cards": cards, "transitions": transitions, "reviews": reviews}


def run_correction_replay(path: Path) -> dict[str, Any]:
    """Compare shared event history, physical prefixes, and independent expected views.

    Args:
        path: Local JSON fixture with evidence cards, correction events, and gold queries.

    Returns:
        Deterministic report with provenance hashes and no source text or random IDs.
    """
    raw = path.read_bytes()
    fixture = json.loads(raw)
    entries = [Record(**row) for row in fixture["records"]]
    records = {row.id: row for row in entries}
    edges = fixture["edges"]
    replacements = fixture["replacements"]
    if not records or len(records) != len(entries):
        raise ValueError("Expected unique evidence IDs")
    if (
        len(replacements) < 2
        or set(replacements) != {row.id for row in entries if row.retired_at is not None}
        or any(
            new not in records
            or records[old].retired_at != records[new].ordinal
            or records[old].field != records[new].field
            for old, new in replacements.items()
        )
    ):
        raise ValueError("Expected at least two valid correction events")
    if any(
        src not in records or dst not in records or records[src].ordinal >= records[dst].ordinal
        for src, dst in edges
    ):
        raise ValueError("Dependencies must go from earlier to later known cards")
    queries = fixture["queries"]
    ordinals = sorted({row.ordinal for row in entries})
    if sorted(query["horizon"] for query in queries) != ordinals:
        raise ValueError("Expected one gold query per disclosure ordinal")

    results = []
    with (
        TemporaryDirectory() as directory,
        KvcsRepository.init(
            Path(directory) / "full.sqlite", work_id="correction-replay", edition_key="replay"
        ) as full,
    ):
        _build_graph(full, records, edges, replacements)
        for query in sorted(queries, key=lambda row: row["horizon"]):
            horizon = query["horizon"]
            visible = {key: row for key, row in records.items() if row.ordinal <= horizon}
            prefix_edges = [[src, dst] for src, dst in edges if src in visible and dst in visible]
            prefix_corrections = {old: new for old, new in replacements.items() if new in visible}
            with KvcsRepository.init(
                Path(directory) / f"prefix-{horizon}.sqlite",
                work_id="correction-replay",
                edition_key="replay",
            ) as prefix:
                _build_graph(prefix, visible, prefix_edges, prefix_corrections)
                prefix_view = _kvcs_view(prefix, horizon)
            actual = _kvcs_view(full, horizon)
            plain = _plain_view(records, edges, replacements, horizon)
            expected = query["expected"]

            def observed(view: dict[str, Any]) -> dict[str, Any]:
                return {
                    "active": sorted(
                        key for key, card in view["cards"].items() if card["status"] == "CLAIMED"
                    ),
                    "review": {
                        root: sorted(item["needs_review"]) for root, item in view["reviews"].items()
                    },
                }

            results.append(
                {
                    "horizon": horizon,
                    "kvcs_gold_match": observed(actual) == expected,
                    "table_gold_match": observed(plain) == expected,
                    "kvcs_matches_physical_prefix": actual == prefix_view,
                    "table_matches_kvcs": plain == actual,
                    "kvcs": actual,
                    "table": plain,
                }
            )
    return {
        "fixture_sha256": sha256_hex(raw),
        "passed": all(row[check] for row in results for check in _CHECKS),
        "checks_passed": {check: sum(row[check] for row in results) for check in _CHECKS},
        "queries": results,
    }
