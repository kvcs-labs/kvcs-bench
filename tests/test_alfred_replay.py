# SPDX-License-Identifier: Apache-2.0
"""Synthetic unit tests for bitemporal ALFRED vintage replay."""

from __future__ import annotations

from pathlib import Path

from kvcs_bench.alfred_replay import run_alfred_replay


def test_alfred_replay_synthetic_vintages(tmp_path: Path) -> None:
    """Bitemporal grid matches table baseline, prefix truncation, and checkpoints."""
    v1 = "observation_date,SYNTH1_20250110\n2024-10-01,100.50\n"
    v2 = "observation_date,SYNTH1_20250215\n2024-10-01,99.25\n"
    v3 = "observation_date,SYNTH1_20250320\n2024-10-01,101.00\n"
    (tmp_path / "2025-01-10.csv").write_text(v1, encoding="utf-8")
    (tmp_path / "2025-02-15.csv").write_text(v2, encoding="utf-8")
    (tmp_path / "2025-03-20.csv").write_text(v3, encoding="utf-8")

    report = run_alfred_replay(tmp_path, timing_rounds=2)
    counts = report["grid_counts"]
    assert report["series"] == "SYNTH1"
    assert report["doctor_ok"] is True
    assert counts["total_cells"] == 15  # 5 cutoffs x 3 as_of dates x 1 obs_date
    assert counts["parity_matches"] == 15
    assert counts["prefix_matches"] == 15
    assert counts["checkpoint_matches"] == 15
    assert counts["future_leaks"] == 0

    lookup = {
        (c["cutoff"], c["as_of"]): (c["kvcs_version"], c["kvcs_value"]) for c in report["cells"]
    }
    # Before first vintage: nothing visible even at future as_of.
    assert lookup[(20250109, "2024-10-01")] == (None, None)
    assert lookup[(20250109, "2024-10-02")] == (None, None)
    # At first vintage, before observation date: not yet effective.
    assert lookup[(20250110, "2024-09-30")] == (None, None)
    # At first vintage and observation date: v1 visible.
    assert lookup[(20250110, "2024-10-01")] == ("2025-01-10", "100.50")
    # At second vintage: v2 visible.
    assert lookup[(20250215, "2024-10-01")] == ("2025-02-15", "99.25")
    # At third vintage: v3 visible, while before obs date stays None.
    assert lookup[(20250320, "2024-09-30")] == (None, None)
    assert lookup[(20250320, "2024-10-01")] == ("2025-03-20", "101.00")
