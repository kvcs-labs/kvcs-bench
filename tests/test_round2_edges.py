# SPDX-License-Identifier: Apache-2.0
"""Check the discrete interventions against the previously frozen two-hop example."""

from pathlib import Path

from kvcs_bench.round2_edges import run_edge_study


def test_deletion_can_hide_a_grandchild_but_not_disclose_a_future_claim() -> None:
    """The reported damage must identify both original missed claims, not just counts."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures/paper-corrections/fig5c.json"
    report = run_edge_study(fixture)
    row = next(
        r
        for r in report["rows"]
        if r["drop"] == ("fig5c-original-p", "note-category")
        and r["add"] == ("fig5c-original-p", "note-background")
    )
    assert row["fn"] == ["note-category", "note-rollup"]
    assert row["fp"] == ["note-background"]
    assert row["tp"] == 1
    assert report["zero_future_reach"] and report["all_parity"]
    assert all("note-future-stale" not in (r["drop"] or ()) for r in report["rows"])
