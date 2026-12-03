# SPDX-License-Identifier: Apache-2.0
"""Verify the frozen oracle, including restored checkpoint withdrawal parity."""

import json
from itertools import product
from pathlib import Path

import pytest

from kvcs_bench.branch_replay import DEFAULT_FIXTURE, run_branch_replay

FIXTURE = Path(__file__).resolve().parents[1] / DEFAULT_FIXTURE
DATES = ("2020-01-31", "2020-02-01", "2020-03-01", "2020-04-01")


@pytest.fixture(scope="module")
def report():
    return run_branch_replay(FIXTURE)


def test_fork_grid_matches_frozen_gold(report):
    cases = report["projections"]
    coords = {(c["revision"], c["horizon"], c["as_of"]) for c in cases}
    tips = ("base", "submitted", "audited", "erratum", "withdrawn")
    assert len(cases) == 60
    assert coords == set(product(tips, (10, 20, 40), DATES))
    for c in cases:
        assert c["kvcs_uncached"] == c["gold"], c
        assert c["table"] == c["gold"], c
        assert c["kvcs"] == c["gold"], c


@pytest.mark.parametrize("store", ("kvcs", "kvcs_uncached", "table"))
def test_what_was_known_vs_later_reassessment(report, store):
    views = report["views"]
    cases = {(c["revision"], c["horizon"], c["as_of"]): c for c in report["projections"]}

    def view(rev, horizon, as_of):
        return views[cases[rev, horizon, as_of][store]]

    # Change only disclosure, valid date or revision per contrast.
    before = view("erratum", 20, DATES[1])
    later = view("erratum", 40, DATES[1])
    assert before == {
        "selected": "original",
        "citations": {"main-note": "original"},
        "withdrawn": [],
        "review": [],
    }
    assert later["selected"] == "revised" and later["review"] == ["main-note"]
    assert view("erratum", 40, DATES[0])["selected"] == "original"
    assert view("erratum", 40, DATES[3])["citations"] == {"erratum-note": "revised"}
    assert view("submitted", 40, DATES[1]) == before
    assert view("audited", 40, DATES[1])["citations"] == {"audit-note": "original"}
    assert view("audited", 40, DATES[2])["citations"] == {}


@pytest.mark.parametrize("date", DATES)
def test_default_projection_excludes_withdrawn_version(report, date):
    case = next(
        c
        for c in report["projections"]
        if (c["revision"], c["horizon"], c["as_of"]) == ("withdrawn", 40, date)
    )
    assert report["views"][case["kvcs"]] == report["views"][case["gold"]]


def test_raw_impact_is_ordinal_only(report):
    for row, expected in zip(
        report["ordinal_only_impact_on_original"],
        ([], ["audit-note", "main-note"], ["audit-note", "main-note"]),
        strict=True,
    ):
        assert row["kvcs"] == row["gold"] == row["table"] == expected


def test_checkpoint_withdrawal_parity_restored(report):
    assert report["status"] == "match"
    assert report["gold_matches"] == {"kvcs": 60, "kvcs_uncached": 60, "table": 60}
    withdrawn = [
        c for c in report["projections"] if (c["revision"], c["horizon"]) == ("withdrawn", 40)
    ]
    assert {c["as_of"] for c in withdrawn} == set(DATES)
    for c in withdrawn:
        assert c["kvcs"] == c["gold"]
        observed = report["views"][c["kvcs"]]
        expected = report["views"][c["gold"]]
        assert observed["selected"] is None
        assert observed["withdrawn"] == ["original"]
        assert observed["review"] == expected["review"]


def test_runner_does_not_grade_on_store_agreement(tmp_path, report):
    # Perturb only the oracle. Observations at this coordinate must stay unchanged.
    raw = json.loads(FIXTURE.read_bytes())
    raw["gold"]["views_by_date"]["submitted"][1] = "revised"
    fixture = tmp_path / "gold-mutant.json"
    fixture.write_text(json.dumps(raw))
    mutant = run_branch_replay(fixture)
    assert mutant["status"] == "discrepancy"
    assert mutant["gold_matches"]["table"] < report["gold_matches"]["table"]
    for actual, original in zip(mutant["projections"], report["projections"], strict=True):
        for store in ("kvcs", "kvcs_uncached", "table"):
            assert mutant["views"][actual[store]] == report["views"][original[store]]
