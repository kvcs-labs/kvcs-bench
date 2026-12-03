# SPDX-License-Identifier: Apache-2.0
"""End-to-end tests for the v0 benchmark harness and baselines."""

from __future__ import annotations

from pathlib import Path

import pytest

from kvcs_bench.baselines import build_baseline
from kvcs_bench.corpus import load_corpus
from kvcs_bench.metrics import normalize
from kvcs_bench.runner import run
from kvcs_bench.tasks import load_tasks
from kvcs_bench.types import Task

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "fixtures" / "synthetic" / "company-policy" / "corpus.json"
TASKS = ROOT / "tasks" / "v0.jsonl"


@pytest.fixture(scope="module")
def corpus():
    """Load the synthetic corpus once."""
    return load_corpus(CORPUS)


@pytest.fixture(scope="module")
def tasks():
    """Load the v0 task set once."""
    return load_tasks(TASKS)


def test_v0_task_set_is_complete(tasks) -> None:
    """The v0 set has 23 tasks across six categories."""
    assert len(tasks) == 23
    assert {task.category for task in tasks} == {
        "abstention",
        "attribution",
        "conflict",
        "correction",
        "horizon",
        "identity",
    }


def test_oracle_scores_perfectly(corpus, tasks) -> None:
    """The oracle sanity-check baseline passes every metric."""
    report = run(build_baseline("oracle"), corpus, tasks)
    assert report["summary"]["overall"]["answer_exact"] == 1.0
    assert report["summary"]["overall"]["attribution"] == 1.0
    assert report["summary"]["horizon_leaks"] == 0


def test_visible_latest_scores_perfectly(corpus, tasks) -> None:
    """A horizon-aware latest-claim baseline solves the synthetic set."""
    report = run(build_baseline("visible-latest"), corpus, tasks)
    assert report["summary"]["overall"]["answer_exact"] == 1.0
    assert report["summary"]["horizon_leaks"] == 0


def test_naive_latest_leaks_future_state(corpus, tasks) -> None:
    """The naive baseline answers with future state and must fail horizon safety."""
    report = run(build_baseline("naive-latest"), corpus, tasks)
    assert report["summary"]["horizon_leaks"] > 0
    row = next(row for row in report["rows"] if row["task_id"] == "horizon.hotel.early")
    assert row["answer"] == "450 USD"
    assert row["scores"]["answer_exact"] is False
    assert row["scores"]["horizon_safe"] is False


def test_kvcs_baseline_is_horizon_correct(corpus, tasks) -> None:
    """The KVCS baseline projects at each task horizon and passes every metric."""
    report = run(build_baseline("kvcs"), corpus, tasks)
    assert report["summary"]["overall"]["answer_exact"] == 1.0
    assert report["summary"]["overall"]["horizon_safe"] == 1.0
    assert report["summary"]["overall"]["attribution"] == 1.0
    assert report["summary"]["overall"]["abstain_correct"] == 1.0
    assert report["summary"]["horizon_leaks"] == 0


def test_unknown_horizon_policy_is_rejected() -> None:
    """Task validation fails closed on an unsupported horizon policy."""
    with pytest.raises(ValueError, match="unsupported horizon policy"):
        Task.from_dict(
            {
                "task_id": "bad",
                "category": "conflict",
                "horizon": {"policy": "semantic", "value": "now"},
                "query": "q",
                "query_key": "k",
                "entity_id": "e",
                "gold": {"answer": "x"},
            }
        )


def test_normalize_is_case_and_whitespace_insensitive() -> None:
    """Answer normalization collapses case and whitespace."""
    assert normalize("  2   Days/Week ") == "2 days/week"
    assert normalize(None) == ""
