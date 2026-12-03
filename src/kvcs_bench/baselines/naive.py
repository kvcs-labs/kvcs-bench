# SPDX-License-Identifier: Apache-2.0
"""Naive and horizon-filtered latest-claim baselines."""

from __future__ import annotations

from kvcs_bench.baselines.base import Baseline
from kvcs_bench.corpus import Block, Corpus, Document
from kvcs_bench.types import Answer, Task


class _LatestClaimBaseline(Baseline):
    """Select the last matching claim in document order."""

    name = "latest"

    def __init__(self, *, respect_horizon: bool) -> None:
        self.respect_horizon = respect_horizon

    def prepare(self, corpus: Corpus) -> None:
        """No preparation required."""

    def close(self) -> None:
        """No resources to release."""

    def _visible_documents(self, task: Task, corpus: Corpus) -> list[Document]:
        if not self.respect_horizon:
            return list(corpus.documents)
        return list(corpus.documents[: task.horizon])

    def answer(self, task: Task, corpus: Corpus) -> Answer:
        """Return the latest matching claim, optionally filtered by horizon."""
        selected: tuple[Document, Block] | None = None
        for document in self._visible_documents(task, corpus):
            for block in document.blocks:
                for claim in block.claims:
                    if claim.entity_id != task.entity_id or claim.state_key != task.query_key:
                        continue
                    selected = (document, block)
        if selected is None:
            return Answer(value=None, abstained=True, metadata={"baseline": self.name})
        document, block = selected
        claim = next(
            claim
            for claim in block.claims
            if claim.entity_id == task.entity_id and claim.state_key == task.query_key
        )
        return Answer(
            value=claim.value,
            evidence=(corpus.evidence(document.doc_id, block.block_id),),
            metadata={"baseline": self.name, "doc_id": document.doc_id},
        )


class NaiveLatestBaseline(_LatestClaimBaseline):
    """The last claim in the whole corpus, ignoring the horizon."""

    name = "naive-latest"

    def __init__(self) -> None:
        super().__init__(respect_horizon=False)


class VisibleLatestBaseline(_LatestClaimBaseline):
    """The last claim inside the task horizon."""

    name = "visible-latest"

    def __init__(self) -> None:
        super().__init__(respect_horizon=True)
