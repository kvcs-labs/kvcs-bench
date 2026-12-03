# SPDX-License-Identifier: Apache-2.0
"""Oracle baseline used as a harness sanity check."""

from __future__ import annotations

from kvcs_bench.baselines.base import Baseline
from kvcs_bench.corpus import Corpus
from kvcs_bench.types import Answer, Task


class OracleBaseline(Baseline):
    """Return the gold answer and evidence directly."""

    name = "oracle"

    def prepare(self, corpus: Corpus) -> None:
        """No preparation required."""

    def close(self) -> None:
        """No resources to release."""

    def answer(self, task: Task, corpus: Corpus) -> Answer:
        """Return the gold answer."""
        return Answer(
            value=task.gold.answer,
            evidence=task.gold.evidence,
            abstained=task.gold.abstain,
            metadata={"baseline": self.name},
        )
