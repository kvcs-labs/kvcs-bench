# SPDX-License-Identifier: Apache-2.0
"""Core data types for the KVCS benchmark harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Evidence:
    """A verifiable source span reference."""

    doc_id: str
    block_id: str
    quote_sha256: str


@dataclass(frozen=True, slots=True)
class Gold:
    """Expected answer, evidence, and anti-leak constraints for a task."""

    answer: str | None
    evidence: tuple[Evidence, ...]
    must_not_include: tuple[str, ...] = ()
    abstain: bool = False


@dataclass(frozen=True, slots=True)
class Task:
    """A single evolving-knowledge task instance."""

    task_id: str
    category: str
    horizon: int
    query: str
    query_key: str
    entity_id: str
    gold: Gold

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Task:
        """Build a task from decoded JSON and validate required fields.

        Args:
            raw: Decoded task mapping.

        Returns:
            A validated ``Task``.

        Raises:
            ValueError: If a required field is missing or malformed.
        """
        try:
            gold_raw = raw["gold"]
            horizon_raw = raw["horizon"]
        except KeyError as exc:
            raise ValueError(f"task missing required field: {exc}") from exc
        if horizon_raw.get("policy") != "document-order":
            raise ValueError(f"unsupported horizon policy: {horizon_raw.get('policy')!r}")
        evidence = tuple(
            Evidence(
                doc_id=str(item["doc_id"]),
                block_id=str(item["block_id"]),
                quote_sha256=str(item["quote_sha256"]),
            )
            for item in gold_raw.get("evidence", [])
        )
        return cls(
            task_id=str(raw["task_id"]),
            category=str(raw["category"]),
            horizon=int(horizon_raw["value"]),
            query=str(raw["query"]),
            query_key=str(raw["query_key"]),
            entity_id=str(raw["entity_id"]),
            gold=Gold(
                answer=None if gold_raw.get("abstain") else str(gold_raw["answer"]),
                evidence=evidence,
                must_not_include=tuple(str(x) for x in gold_raw.get("must_not_include", [])),
                abstain=bool(gold_raw.get("abstain", False)),
            ),
        )


@dataclass(frozen=True, slots=True)
class Answer:
    """A baseline answer with evidence and run metadata."""

    value: str | None
    evidence: tuple[Evidence, ...] = ()
    abstained: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
