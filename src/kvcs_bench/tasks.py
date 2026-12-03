# SPDX-License-Identifier: Apache-2.0
"""Task loading and validation."""

from __future__ import annotations

import json
from pathlib import Path

from kvcs_bench.types import Task


def load_tasks(path: Path) -> list[Task]:
    """Load JSONL tasks and validate every line.

    Args:
        path: Path to a JSONL task file.

    Returns:
        Tasks in file order.

    Raises:
        ValueError: If a line is not a JSON object or fails validation.
    """
    tasks: list[Task] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number}: invalid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"{path}:{line_number}: task must be a JSON object")
        tasks.append(Task.from_dict(raw))
    return tasks
