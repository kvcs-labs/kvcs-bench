# SPDX-License-Identifier: LicenseRef-Proprietary
"""Offline comparison of version-aware retrieval and KVCS impact traversal."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    GraphOp,
    JustificationRef,
    KvcsRepository,
    OpKind,
    PremiseKind,
    compute_tms_impact_set,
    run_doctor,
    sha256_hex,
)

from kvcs_bench.embeddings import EmbeddingEncoder, EmbeddingRanker

_MAIN = "scope:main"
_ENTITY = "ent_benchmark"
_TERMS = re.compile(r"[a-z]+|\d+(?:\.\d+)?", re.I)


@dataclass(frozen=True, slots=True)
class Record:
    """An evidence card or a synthetic downstream research note."""

    id: str
    text: str
    ordinal: int
    field: str | None = None
    value: str | None = None
    retired_at: int | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.text.strip() or self.ordinal < 1:
            raise ValueError("records require an ID, text, and a positive ordinal")
        if (self.field is None) != (self.value is None):
            raise ValueError("an evidence record requires both field and value")
        if self.retired_at is not None and self.retired_at <= self.ordinal:
            raise ValueError("a record must be retired after it is disclosed")

    def visible(self, horizon: int) -> bool:
        """Return whether this card is eligible for retrieval at the horizon."""
        return self.ordinal <= horizon and (self.retired_at is None or horizon < self.retired_at)


def _rank(records: list[Record], query: str, limit: int) -> list[Record]:
    terms = set(_TERMS.findall(query.lower()))
    counts = [(record, Counter(_TERMS.findall(record.text.lower()))) for record in records]
    if not counts:
        return []
    frequencies = Counter(term for _, tokens in counts for term in terms.intersection(tokens))
    avg_len = sum(tokens.total() for _, tokens in counts) / len(counts) or 1
    k1, b = 1.2, 0.75

    def score(tokens: Counter[str]) -> float:
        norm = k1 * (1 - b + b * tokens.total() / avg_len)
        return sum(
            math.log1p((len(counts) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            * tokens[term]
            * (k1 + 1)
            / (tokens[term] + norm)
            for term in sorted(terms.intersection(tokens))
        )

    scored = [(score(tokens), record) for record, tokens in counts]
    return [r for s, r in sorted(scored, key=lambda pair: (-pair[0], pair[1].id))[:limit] if s > 0]


def _op(kind: OpKind, target: str, payload: dict[str, Any], **kwargs: Any) -> GraphOp:
    return GraphOp(kind, _MAIN, target, payload, **kwargs)


def _evidence(record: Record) -> dict[str, Any]:
    return {
        "doc_id": "correction-pilot",
        "block_id": record.id,
        "char_start": 0,
        "char_end": len(record.text),
        "quote_sha256": sha256_hex(record.text),
    }


def _build_graph(
    repo: KvcsRepository,
    records: dict[str, Record],
    edges: list[list[str]],
    replacements: dict[str, str],
) -> None:
    premises: dict[str, list[JustificationRef]] = {}
    for source, dependent in edges:
        premises.setdefault(dependent, []).append(JustificationRef(PremiseKind.ASSERTION, source))
    commits: dict[int, list[GraphOp]] = {}
    for record in records.values():
        commits.setdefault(record.ordinal, []).append(
            _op(
                OpKind.ADD_ASSERTION,
                record.id,
                {
                    "subject_id": _ENTITY,
                    "predicate": "RECORDS",
                    "object_ref": record.id,
                    "epistemic_status": "CLAIMED",
                },
                evidence=_evidence(record),
                premise_refs=tuple(premises.get(record.id, ())),
            )
        )
    for old, new in replacements.items():
        corrected = records[new]
        commits[corrected.ordinal].append(
            _op(
                OpKind.TRANSITION_ASSERTION,
                old,
                {"assertion_id": old, "to_status": "SUPERSEDED", "reason": "Publisher correction"},
                evidence=_evidence(corrected),
            )
        )
    for ordinal, ops in sorted(commits.items()):
        if ordinal == min(commits):
            ops[:0] = [
                _op(
                    OpKind.REGISTER_DOCUMENT,
                    "correction-pilot",
                    {"doc_id": "correction-pilot", "version": "v1"},
                ),
                _op(OpKind.ADD_ENTITY, _ENTITY, {"entity_type": "CONCEPT"}),
            ]
        staged = repo.stage_ops(ops)
        if not staged.ok:
            raise ValueError(f"Benchmark staging rejected at ordinal {ordinal}")
        repo.commit(
            message=f"Import benchmark evidence at ordinal {ordinal}", reveal_ordinal=ordinal
        )
    if not run_doctor(repo, block_texts={r.id: r.text for r in records.values()}).ok:
        raise ValueError("Benchmark ledger failed doctor")


def _review_scores(predicted: set[str], gold: set[str]) -> dict[str, Any]:
    tp = len(predicted & gold)
    return {
        "predicted": sorted(predicted),
        "missed": sorted(gold - predicted),
        "false_positives": sorted(predicted - gold),
        "precision": tp / len(predicted) if predicted else None,
        "recall": tp / len(gold) if gold else None,
    }


def _plain_graph_impact(
    records: dict[str, Record], edges: list[list[str]], root_id: str, horizon: int
) -> set[str]:
    """Find reachable assertions in the validated, strictly forward edge list.

    Like the kernel's derived operations, an edge is available when its destination
    is revealed. Retirement excludes records from review, not from traversal.

    Args:
        records: Records by assertion ID.
        edges: Validated dependencies from earlier premises to later assertions.
        root_id: Historical assertion to traverse from.
        horizon: Inclusive reveal ordinal.

    Returns:
        Reachable assertion IDs, excluding the root.
    """
    outgoing: dict[str, list[str]] = defaultdict(list)
    for source, dependent in edges:
        if records[dependent].ordinal <= horizon:
            outgoing[source].append(dependent)

    visited = {root_id}
    queue = deque([root_id])
    while queue:
        for dependent in outgoing.get(queue.popleft(), ()):
            if dependent not in visited:
                visited.add(dependent)
                queue.append(dependent)
    visited.remove(root_id)
    return visited


def _impact_review_scores(
    impacted: set[str], baseline: set[str], retrieved: set[str], gold: set[str]
) -> dict[str, Any]:
    """Score the same lexical rule with full and candidate-matched graph impact."""
    return {
        **_review_scores(baseline | impacted, gold),
        "graph_additions": sorted(impacted - baseline),
        "outside_retrieval": sorted(impacted - retrieved),
        "candidate_matched": _review_scores(baseline | (impacted & retrieved), gold),
    }


def run_correction_benchmark(
    path: Path,
    *,
    top_k: int = 8,
    encoder: EmbeddingEncoder | None = None,
    include_plain_graph: bool = False,
) -> dict[str, Any]:
    """Run the controlled, offline benchmark with shared retrieval candidates.

    Args:
        path: JSON fixture containing annotated evidence, tasks, and dependency edges.
        top_k: Maximum shared retrieval candidates per task.
        encoder: Optional local embedding encoder; omit to use historical BM25.
        include_plain_graph: Report scores and exact impact parity for a plain graph
            traversing the same dependency edges.

    Returns:
        JSON-ready evidence and impact results, without source text or commit IDs.
    """
    if top_k < 1:
        raise ValueError("top_k must be positive")
    embedding = EmbeddingRanker(encoder) if encoder is not None else None

    def rank(eligible: list[Record], query: str) -> list[Record]:
        if embedding is None:
            return _rank(eligible, query, top_k)
        scores = embedding.scores(query, [record.text for record in eligible])
        scored = zip(scores, eligible, strict=True)
        return [
            record for _, record in sorted(scored, key=lambda pair: (-pair[0], pair[1].id))[:top_k]
        ]

    raw = path.read_bytes()
    data = json.loads(raw)
    listed = [Record(**entry) for entry in data["records"]]
    records = {r.id: r for r in listed}
    if not records or len(records) != len(listed):
        raise ValueError("records must have unique IDs")
    replacements = data["replacements"]
    retired_ids = {r.id for r in listed if r.retired_at is not None}
    if replacements.keys() != retired_ids or any(
        new not in records
        or records[old].retired_at != records[new].ordinal
        or records[old].field is None
        or records[old].field != records[new].field
        for old, new in replacements.items()
    ):
        raise ValueError("each retired card needs a same-field replacement at its retirement")

    evidence = []
    for task in data["evidence_tasks"]:
        expected = records[task["expected"]]
        if not expected.visible(task["horizon"]) or expected.field != task["field"]:
            raise ValueError("expected evidence must be eligible at the task horizon")
        eligible = [r for r in listed if r.field == task["field"] and r.visible(task["horizon"])]
        found = rank(eligible, task["query"])
        picked = found[0] if found else None
        evidence.append(
            {
                "id": task["id"],
                "horizon": task["horizon"],
                "evidence_id": picked.id if picked else None,
                "value_correct": bool(picked and picked.value == expected.value),
                "attribution_correct": bool(picked and picked.id == task["expected"]),
                "wrong_version": bool(picked and not picked.visible(task["horizon"])),
            }
        )
    if not evidence:
        raise ValueError("at least one evidence task is required")

    task = data["review_task"]
    horizon = task["horizon"]
    root = records[task["root"]]
    if root.retired_at is None or horizon < root.retired_at or not root.value:
        raise ValueError("review task requires an obsolete root at the review horizon")
    downstream = [r for r in listed if r.field is None and r.visible(horizon)]
    visible_ids = {r.id for r in downstream}
    gold = set(task["expected"])
    if not gold or not gold <= visible_ids:
        raise ValueError("review gold must be visible downstream records")
    retrieved = rank(downstream, task["query"])
    retrieved_ids = {r.id for r in retrieved}
    exact = re.compile(rf"(?<![\w.]){re.escape(root.value)}(?!\w|\.\d)", re.I)
    baseline = {r.id for r in retrieved if exact.search(r.text)}

    variants = {}
    plain_variants = {}
    with TemporaryDirectory() as temporary:
        for index, (name, edges) in enumerate(data["edge_variants"].items()):
            if any(
                src not in records
                or dst not in records
                or records[src].ordinal >= records[dst].ordinal
                for src, dst in edges
            ):
                raise ValueError("dependency edges must point from earlier to later known records")
            with KvcsRepository.init(
                Path(temporary) / f"{index}.sqlite",
                work_id="corrections",
                edition_key="corrections",
            ) as repo:
                _build_graph(repo, records, edges, replacements)
                impact = compute_tms_impact_set(
                    repo, premise_kind="assertion", premise_id=root.id, max_reveal_ordinal=horizon
                )
            kvcs_affected = set(impact["affected_assertion_ids"])
            kvcs_review_impact = kvcs_affected & visible_ids
            variants[name] = _impact_review_scores(
                kvcs_review_impact, baseline, retrieved_ids, gold
            )
            if include_plain_graph:
                plain_affected = _plain_graph_impact(records, edges, root.id, horizon)
                plain_review_impact = plain_affected & visible_ids
                plain_variants[name] = {
                    **_impact_review_scores(plain_review_impact, baseline, retrieved_ids, gold),
                    "impact_parity": {
                        "exact_match": plain_affected == kvcs_affected,
                        "kvcs_affected_assertion_ids": sorted(kvcs_affected),
                        "plain_graph_affected_assertion_ids": sorted(plain_affected),
                        "kvcs_only": sorted(kvcs_affected - plain_affected),
                        "plain_graph_only": sorted(plain_affected - kvcs_affected),
                        "kvcs_review_impact_ids": sorted(kvcs_review_impact),
                        "plain_graph_review_impact_ids": sorted(plain_review_impact),
                    },
                }

    selected = sum(row["evidence_id"] is not None for row in evidence)
    baseline_key = "version_filtered_bm25" if embedding is None else "version_filtered_embedding"
    return {
        "fixture_sha256": sha256_hex(raw),
        "top_k": top_k,
        **({"retrieval": embedding.provenance()} if embedding is not None else {}),
        "shared_evidence": {
            "cases": evidence,
            "coverage": selected / len(evidence),
            "value_accuracy": sum(row["value_correct"] for row in evidence) / len(evidence),
            "attribution_accuracy": sum(row["attribution_correct"] for row in evidence)
            / len(evidence),
            "wrong_version_rate": sum(row["wrong_version"] for row in evidence) / selected
            if selected
            else None,
        },
        "review": {
            "gold": sorted(gold),
            "retrieved": [r.id for r in retrieved],
            baseline_key: _review_scores(baseline, gold),
            "kvcs_variants": variants,
            **({"plain_graph_variants": plain_variants} if include_plain_graph else {}),
        },
    }
