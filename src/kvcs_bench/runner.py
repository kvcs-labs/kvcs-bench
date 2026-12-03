# SPDX-License-Identifier: Apache-2.0
"""Benchmark runner."""

from __future__ import annotations

from typing import Any

from kvcs_bench.baselines.base import Baseline
from kvcs_bench.corpus import Corpus
from kvcs_bench.metrics import score, summarize
from kvcs_bench.types import Task


def run(baseline: Baseline, corpus: Corpus, tasks: list[Task]) -> dict[str, Any]:
    """Run one baseline over a task set and return a report.

    Args:
        baseline: Baseline adapter.
        corpus: Corpus the tasks refer to.
        tasks: Tasks to answer.

    Returns:
        A JSON-serializable report with per-task rows and aggregate metrics.
    """
    baseline.prepare(corpus)
    rows: list[dict[str, Any]] = []
    try:
        for task in tasks:
            answer = baseline.answer(task, corpus)
            rows.append(
                {
                    "task_id": task.task_id,
                    "category": task.category,
                    "answer": answer.value,
                    "abstained": answer.abstained,
                    "evidence": [
                        {
                            "doc_id": item.doc_id,
                            "block_id": item.block_id,
                            "quote_sha256": item.quote_sha256,
                        }
                        for item in answer.evidence
                    ],
                    "metadata": answer.metadata,
                    "scores": score(task, answer),
                }
            )
    finally:
        baseline.close()
    return {
        "baseline": baseline.name,
        "corpus_id": corpus.corpus_id,
        "rows": rows,
        "summary": summarize(rows),
    }
