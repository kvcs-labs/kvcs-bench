# SPDX-License-Identifier: Apache-2.0
"""Scoring metrics for evolving-knowledge answers."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from kvcs_bench.types import Answer, Task


def normalize(value: str | None) -> str:
    """Normalize answer text for exact comparison.

    Args:
        value: Raw answer text or ``None``.

    Returns:
        Case-folded, whitespace-collapsed text, or an empty string.
    """
    if value is None:
        return ""
    return " ".join(value.casefold().split())


def score(task: Task, answer: Answer) -> dict[str, bool]:
    """Score one answer against a task.

    Args:
        task: Task being answered.
        answer: Baseline answer.

    Returns:
        Boolean metrics: ``answer_exact``, ``horizon_safe``, ``attribution``, and
        ``abstain_correct``.
    """
    if task.gold.abstain:
        answer_exact = answer.abstained
        horizon_safe = True
    else:
        answer_exact = not answer.abstained and normalize(answer.value) == normalize(
            task.gold.answer
        )
        answer_text = normalize(answer.value)
        forbidden = {normalize(item) for item in task.gold.must_not_include}
        horizon_safe = answer_text not in forbidden
    attribution = set(task.gold.evidence).issubset(set(answer.evidence))
    abstain_correct = task.gold.abstain == answer.abstained
    return {
        "answer_exact": answer_exact,
        "horizon_safe": horizon_safe,
        "attribution": attribution,
        "abstain_correct": abstain_correct,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-task rows into category and overall metrics.

    Args:
        rows: Rows produced by ``runner.run``.

    Returns:
        A report with per-category averages and explicit leak/abstain counts.
    """
    metric_names = ("answer_exact", "horizon_safe", "attribution", "abstain_correct")
    by_category: dict[str, list[dict[str, bool]]] = defaultdict(list)
    for row in rows:
        by_category[str(row["category"])].append(row["scores"])

    def _aggregate(group: list[dict[str, bool]]) -> dict[str, float]:
        return {name: sum(1 for item in group if item[name]) / len(group) for name in metric_names}

    categories = {
        category: {
            "count": len(group),
            **_aggregate(group),
        }
        for category, group in sorted(by_category.items())
    }
    all_scores = [row["scores"] for row in rows]
    return {
        "task_count": len(rows),
        "categories": categories,
        "overall": _aggregate(all_scores),
        "horizon_leaks": sum(1 for row in rows if not row["scores"]["horizon_safe"]),
        "abstain_errors": sum(1 for row in rows if not row["scores"]["abstain_correct"]),
    }
