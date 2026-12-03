# SPDX-License-Identifier: Apache-2.0
"""Synthetic unit tests for MQuAKE multi-hop revision replay."""

from __future__ import annotations

import json
from pathlib import Path

from kvcs_bench.mquake_replay import run_mquake_replay


def _synthetic_case(
    case_id: int,
    triples: list[list[str]],
    new_triples: list[list[str]],
    edit_idx: list[int],
) -> dict:
    return {
        "case_id": case_id,
        "orig": {
            "triples": triples,
            "new_triples": new_triples,
            "edit_triples_idx": edit_idx,
        },
        "answer": triples[-1][2],
        "new_answer": new_triples[-1][2],
        "requested_rewrite": [{} for _ in edit_idx],
    }


def test_mquake_replay_synthetic(tmp_path: Path) -> None:
    """Verify pre/post-edit projections, TMS recall, control isolation, and table parity."""
    t_rows = [
        _synthetic_case(
            1,
            [["Q1", "P1", "Q2"], ["Q2", "P2", "Q3"]],
            [["Q1", "P1", "Q2"], ["Q2", "P2", "Q4"]],
            [1],
        ),
        _synthetic_case(
            2,
            [["Q10", "P1", "Q11"], ["Q11", "P2", "Q12"], ["Q12", "P3", "Q13"]],
            [["Q10", "P1", "Q21"], ["Q21", "P2", "Q22"], ["Q22", "P3", "Q23"]],
            [0],
        ),
    ]
    cf_rows = [
        _synthetic_case(
            101,
            [["A1", "R1", "A2"], ["A2", "R2", "A3"]],
            [["A1", "R1", "B2"], ["B2", "R2", "B3"]],
            [0, 1],
        )
    ]
    (tmp_path / "MQuAKE-T.json").write_text(json.dumps(t_rows), encoding="utf-8")
    (tmp_path / "MQuAKE-CF-3k-v2.json").write_text(json.dumps(cf_rows), encoding="utf-8")

    report = run_mquake_replay(tmp_path, prefix_audit_limit=2)
    t_res = report["splits"]["MQuAKE-T"]
    assert t_res["totals"]["cases"] == 2
    assert t_res["comparators"]["kvcs"] == {
        "h1_exact": 2,
        "h2_exact": 2,
        "tms_recall": 2,
        "tms_ctrl_false_flags": 0,
    }
    assert t_res["comparators"]["matched_table_bfs"] == {
        "h1_h2_parity": 2,
        "tms_exact_set_parity": 2,
    }
    assert t_res["comparators"]["naive_latest_baseline"]["h1_future_leaks"] == 2
    assert t_res["comparators"]["no_dependency_baseline"]["h2_stale_unflagged"] == 2
    assert t_res["audit_sample"]["prefix_truncation_parity"] is True
    assert t_res["audit_sample"]["doctor_ok"] is True

    cf_res = report["splits"]["MQuAKE-CF-3k-v2"]
    assert cf_res["totals"]["cases"] == 1
    assert cf_res["by_edit_count"]["2-edit"]["tms_recall"] == 1
