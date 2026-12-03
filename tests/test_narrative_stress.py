# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the synthetic adversarial mystery-novel stress benchmark."""

from __future__ import annotations

from pathlib import Path

from kvcs_bench.narrative_stress import run_narrative_stress

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "synthetic"
    / "narrative-stress"
    / "corpus.json"
)


def test_narrative_stress_all_invariants() -> None:
    """Verify all nine adversarial mystery-novel invariant checks pass."""
    report = run_narrative_stress(FIXTURE)
    assert report["all_passed"] is True
    assert report["checks"] == {
        "split_ch3_unified": True,
        "split_ch4_separated": True,
        "scope_isolated_and_cited": True,
        "tms_3hop_exact": True,
        "tms_ctrl_untouched": True,
        "char_prefix_exact": True,
        "doctor_with_blocks_ok": True,
        "publication_quotes_stripped": True,
        "fail_closed_on_violation": True,
    }
    assert report["tms_impact_ids"] == ["ast:ded_1", "ast:ded_2", "ast:ded_3"]
