# SPDX-License-Identifier: Apache-2.0
"""Regression tests for sequential correction replay and provenance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from kvcs_core import sha256_hex

from kvcs_bench.cli import main
from kvcs_bench.correction_replay import run_correction_replay

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "paper-corrections"
    / "sequential-replay.json"
)


def test_replay_agrees_with_gold_and_physically_truncated_histories() -> None:
    """Both stores reproduce the expected view at every disclosure boundary."""
    report = run_correction_replay(FIXTURE)
    assert report["passed"]
    assert report["checks_passed"] == {
        "kvcs_gold_match": 7,
        "table_gold_match": 7,
        "kvcs_matches_physical_prefix": 7,
        "table_matches_kvcs": 7,
    }
    at = {row["horizon"]: row["kvcs"] for row in report["queries"]}
    assert at[3]["reviews"] == {}
    assert at[3]["cards"]["bound-v1"]["status"] == "CLAIMED"
    assert "bound-v2" not in at[3]["cards"]
    assert at[4]["cards"]["bound-v1"]["status"] == "SUPERSEDED"
    assert at[6]["cards"]["bound-v2"]["status"] == "SUPERSEDED"
    assert "late-reuse" not in json.dumps(at[6])
    assert set(at[7]["reviews"]["bound-v2"]["needs_review"]) == {"note-v2", "late-reuse"}
    assert "current-reuse" not in at[7]["reviews"]["bound-v2"]["historically_affected"]


def test_provenance_preserves_a_path_through_a_superseded_note() -> None:
    """Replacing a note does not repair an older downstream copy of it."""
    report = run_correction_replay(FIXTURE)
    view = report["queries"][4]["kvcs"]
    assert view["cards"]["note-v1"]["status"] == "SUPERSEDED"
    review = view["reviews"]["bound-v1"]
    assert review["historically_affected"] == ["note-v1", "rollup"]
    assert set(review["needs_review"]) == {"rollup"}
    path = review["needs_review"]["rollup"]
    assert [step["id"] for step in path] == ["bound-v1", "note-v1", "rollup"]
    source = {row["id"]: row["text"] for row in json.loads(FIXTURE.read_bytes())["records"]}
    for step in path:
        anchor = step["evidence"]
        assert anchor["block_id"] == step["id"]
        text = source[step["id"]][anchor["char_start"] : anchor["char_end"]]
        assert anchor["quote_sha256"] == sha256_hex(text)
    assert view["transitions"]["bound-v1"]["evidence"]["block_id"] == "bound-v2"
    assert source["bound-v1"] not in json.dumps(report)


def test_cli_writes_diagnostics_when_independent_gold_disagrees(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Agreement between implementations does not override a failing gold check."""
    data = json.loads(FIXTURE.read_bytes())
    data["queries"][0]["expected"]["active"] = []
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    output = tmp_path / "report.json"
    assert main(["correction-replay", "--fixture", str(fixture), "--json", str(output)]) == 1
    report = json.loads(output.read_bytes())
    assert report == json.loads(capsys.readouterr().out)
    assert not report["passed"]
    assert report["checks_passed"]["table_matches_kvcs"] == 7
    assert report["checks_passed"]["kvcs_gold_match"] == 6
    assert report["checks_passed"]["table_gold_match"] == 6
