# SPDX-License-Identifier: Apache-2.0
"""KVCS baseline that projects a horizon-bounded state."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    GraphOp,
    KvcsRepository,
    Ontology,
    OpKind,
    Profile,
    project_state,
    register_profile,
)

from kvcs_bench.baselines.base import Baseline
from kvcs_bench.corpus import Corpus
from kvcs_bench.types import Answer, Evidence, Task

BENCH_PROFILE = Profile(
    profile_id="bench-company",
    profile_version="1",
    ontology=Ontology(
        entity_types=frozenset({"POLICY", "VENDOR"}),
        scope_kinds=frozenset({"main"}),
        mention_kinds=frozenset({"term"}),
        predicates=None,
        default_entity_type="POLICY",
        default_evidence_kind="policy",
    ),
)
register_profile(BENCH_PROFILE)


def _entity_type(entity_id: str) -> str:
    return "VENDOR" if entity_id.startswith("ent_vendor") else "POLICY"


class KvcsBaseline(Baseline):
    """Build one KVCS repository per corpus and query it at the task horizon."""

    name = "kvcs"

    def __init__(self) -> None:
        self._tmp: TemporaryDirectory[str] | None = None
        self.repo: KvcsRepository | None = None

    def prepare(self, corpus: Corpus) -> None:
        """Ingest one commit per document into a temporary KVCS repository."""
        self.close()
        self._tmp = TemporaryDirectory(prefix="kvcs-bench-")
        db_path = Path(self._tmp.name) / "kvcs.sqlite"
        self.repo = KvcsRepository.init(
            db_path,
            work_id=corpus.corpus_id,
            edition_key="bench-v0",
            profile=BENCH_PROFILE,
        )
        seen_entities: set[str] = set()
        for doc_index, document in enumerate(corpus.documents, start=1):
            ops: list[GraphOp] = []
            for block in document.blocks:
                text_bytes = block.text.encode("utf-8")
                evidence = {
                    "doc_id": document.doc_id,
                    "block_id": block.block_id,
                    "char_start": 0,
                    "char_end": len(block.text),
                    "quote_sha256": hashlib.sha256(text_bytes).hexdigest(),
                }
                for claim in block.claims:
                    if claim.entity_id not in seen_entities:
                        ops.append(
                            GraphOp(
                                op_kind=OpKind.ADD_ENTITY,
                                scope_id="scope:main",
                                target_id=claim.entity_id,
                                payload={
                                    "entity_id": claim.entity_id,
                                    "entity_type": _entity_type(claim.entity_id),
                                },
                            )
                        )
                        seen_entities.add(claim.entity_id)
                    ops.append(
                        GraphOp(
                            op_kind=OpKind.SET_ENTITY_STATE,
                            scope_id="scope:main",
                            target_id=claim.entity_id,
                            payload={
                                "entity_id": claim.entity_id,
                                "state_key": claim.state_key,
                                "state_val": claim.value,
                            },
                            evidence=evidence,
                        )
                    )
            staged = self.repo.stage_ops(ops)
            if not staged.ok:
                raise RuntimeError(f"KVCS staging rejected {document.doc_id}: {staged.rejections}")
            self.repo.commit(message=f"ingest {document.doc_id}", reveal_ordinal=doc_index)

    def answer(self, task: Task, corpus: Corpus) -> Answer:
        """Project at the task horizon and return the latest visible state entry."""
        if self.repo is None:
            raise RuntimeError("KvcsBaseline.prepare() must be called before answer()")
        state = project_state(self.repo, max_reveal_ordinal=task.horizon)
        key = f"{task.entity_id}:scope:main:{task.query_key}"
        history = state.entity_states.get(key, [])
        if not history:
            return Answer(value=None, abstained=True, metadata={"baseline": self.name})
        entry = history[-1]
        evidence: tuple[Evidence, ...] = ()
        raw_evidence: Any = entry.get("evidence")
        if isinstance(raw_evidence, dict):
            evidence = (
                Evidence(
                    doc_id=str(raw_evidence["doc_id"]),
                    block_id=str(raw_evidence["block_id"]),
                    quote_sha256=str(raw_evidence["quote_sha256"]),
                ),
            )
        return Answer(
            value=str(entry["state_val"]),
            evidence=evidence,
            metadata={
                "baseline": self.name,
                "reveal_ordinal": entry.get("reveal_ordinal"),
            },
        )

    def close(self) -> None:
        """Close the repository and remove the temporary database."""
        if self.repo is not None:
            self.repo.close()
            self.repo = None
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None
