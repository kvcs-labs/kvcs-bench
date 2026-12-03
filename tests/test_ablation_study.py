# SPDX-License-Identifier: Apache-2.0
"""Synthetic unit tests for the 7-variant KVCS systematic ablation study."""

from __future__ import annotations

from kvcs_bench.ablation_study import run_ablation_study


def test_ablation_study_exact_failures() -> None:
    """Verify Full KVCS passes 6/6 and each ablation isolates its exact failure mode."""
    report = run_ablation_study()
    res = report["results"]
    assert res["full_kvcs"]["passed"] == 6
    assert res["full_kvcs"]["total"] == 6

    assert res["no_disclosure_horizon"]["checks"]["disclosure_horizon"] is False
    assert res["no_disclosure_horizon"]["checks"]["char_cutoff"] is False
    assert res["no_char_cutoff"]["checks"]["char_cutoff"] is False
    assert res["no_valid_time"]["checks"]["valid_time_as_of"] is False
    assert res["no_tms_justifications"]["checks"]["tms_transitive_impact"] is False
    assert res["destructive_split"]["checks"]["non_destructive_split"] is False
    assert res["no_scopes_no_doctor"]["checks"]["scope_and_publication_gate"] is False
