# SPDX-License-Identifier: Apache-2.0
"""Baseline protocol."""

from __future__ import annotations

from typing import Protocol

from kvcs_bench.corpus import Corpus
from kvcs_bench.types import Answer, Task


class Baseline(Protocol):
    """A benchmark baseline adapter."""

    name: str

    def prepare(self, corpus: Corpus) -> None:
        """Build any per-corpus state before answering."""

    def answer(self, task: Task, corpus: Corpus) -> Answer:
        """Answer one task."""

    def close(self) -> None:
        """Release any prepared state."""
