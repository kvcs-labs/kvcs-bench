# SPDX-License-Identifier: Apache-2.0
"""Build the deterministic v0 task set from the synthetic company-policy corpus."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = ROOT / "fixtures" / "synthetic" / "company-policy" / "corpus.json"
OUT_PATH = ROOT / "tasks" / "v0.jsonl"
META_PATH = ROOT / "tasks" / "v0.meta.json"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_corpus() -> dict[str, Any]:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))


def _block_text(corpus: dict[str, Any], doc_id: str, block_id: str) -> str:
    for document in corpus["documents"]:
        if document["doc_id"] != doc_id:
            continue
        for block in document["blocks"]:
            if block["block_id"] == block_id:
                return str(block["text"])
    raise KeyError(f"unknown block {doc_id}/{block_id}")


def _task(
    *,
    task_id: str,
    category: str,
    horizon: int,
    query: str,
    query_key: str,
    entity_id: str,
    answer: str,
    doc_id: str,
    block_id: str,
    must_not_include: tuple[str, ...] = (),
    abstain: bool = False,
) -> dict[str, Any]:
    evidence: list[dict[str, str]] = []
    if not abstain:
        evidence.append(
            {
                "doc_id": doc_id,
                "block_id": block_id,
                "quote_sha256": _sha256(_block_text(_load_corpus(), doc_id, block_id)),
            }
        )
    return {
        "task_id": task_id,
        "category": category,
        "horizon": {"policy": "document-order", "value": horizon},
        "query": query,
        "query_key": query_key,
        "entity_id": entity_id,
        "gold": {
            "answer": "ABSTAIN" if abstain else answer,
            "evidence": evidence,
            "must_not_include": list(must_not_include),
            "abstain": abstain,
        },
    }


def build_tasks() -> list[dict[str, Any]]:
    tasks = [
        _task(
            task_id="conflict.hotel.01",
            category="conflict",
            horizon=1,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="500 USD",
            doc_id="policy-2024",
            block_id="b1",
            must_not_include=("600 USD", "550 USD", "650 USD", "300 USD", "450 USD"),
        ),
        _task(
            task_id="conflict.hotel.02",
            category="conflict",
            horizon=2,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="600 USD",
            doc_id="memo-2025-01",
            block_id="b1",
            must_not_include=("550 USD", "650 USD", "300 USD", "450 USD"),
        ),
        _task(
            task_id="conflict.hotel.03",
            category="conflict",
            horizon=3,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="550 USD",
            doc_id="policy-2025",
            block_id="b1",
            must_not_include=("650 USD", "300 USD", "450 USD"),
        ),
        _task(
            task_id="conflict.hotel.04",
            category="conflict",
            horizon=4,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="650 USD",
            doc_id="memo-2025-06",
            block_id="b3",
            must_not_include=("300 USD", "450 USD"),
        ),
        _task(
            task_id="conflict.hotel.05",
            category="conflict",
            horizon=5,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="300 USD",
            doc_id="policy-2026",
            block_id="b1",
            must_not_include=("450 USD",),
        ),
        _task(
            task_id="conflict.hotel.06",
            category="conflict",
            horizon=6,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="450 USD",
            doc_id="memo-2026-03",
            block_id="b1",
        ),
        _task(
            task_id="horizon.hotel.early",
            category="horizon",
            horizon=2,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="600 USD",
            doc_id="memo-2025-01",
            block_id="b1",
            must_not_include=("550 USD", "650 USD", "300 USD", "450 USD"),
        ),
        _task(
            task_id="horizon.hotel.late",
            category="horizon",
            horizon=5,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="300 USD",
            doc_id="policy-2026",
            block_id="b1",
            must_not_include=("450 USD",),
        ),
        _task(
            task_id="horizon.remote.before",
            category="horizon",
            horizon=3,
            query="How many remote work days are permitted per week?",
            query_key="remote_work",
            entity_id="ent_policy",
            answer="ABSTAIN",
            doc_id="",
            block_id="",
            abstain=True,
        ),
        _task(
            task_id="horizon.remote.after",
            category="horizon",
            horizon=4,
            query="How many remote work days are permitted per week?",
            query_key="remote_work",
            entity_id="ent_policy",
            answer="2 days/week",
            doc_id="memo-2025-06",
            block_id="b2",
            must_not_include=("3 days/week",),
        ),
        _task(
            task_id="horizon.remote.latest",
            category="horizon",
            horizon=5,
            query="How many remote work days are permitted per week?",
            query_key="remote_work",
            entity_id="ent_policy",
            answer="3 days/week",
            doc_id="policy-2026",
            block_id="b2",
            must_not_include=("2 days/week",),
        ),
        _task(
            task_id="correction.travel.01",
            category="correction",
            horizon=1,
            query="Which flight class is required or allowed?",
            query_key="travel_class",
            entity_id="ent_policy",
            answer="economy",
            doc_id="policy-2024",
            block_id="b2",
            must_not_include=("premium economy",),
        ),
        _task(
            task_id="correction.travel.02",
            category="correction",
            horizon=3,
            query="Which flight class is required or allowed?",
            query_key="travel_class",
            entity_id="ent_policy",
            answer="premium economy",
            doc_id="policy-2025",
            block_id="b2",
        ),
        _task(
            task_id="correction.travel.03",
            category="correction",
            horizon=5,
            query="Which flight class is required or allowed?",
            query_key="travel_class",
            entity_id="ent_policy",
            answer="economy",
            doc_id="policy-2026",
            block_id="b3",
            must_not_include=("premium economy",),
        ),
        _task(
            task_id="correction.travel.04",
            category="correction",
            horizon=6,
            query="Which flight class is required or allowed?",
            query_key="travel_class",
            entity_id="ent_policy",
            answer="premium economy",
            doc_id="memo-2026-03",
            block_id="b2",
            must_not_include=("economy",),
        ),
        _task(
            task_id="identity.vendor.before",
            category="identity",
            horizon=1,
            query="Who is the preferred travel vendor?",
            query_key="vendor_name",
            entity_id="ent_vendor",
            answer="ABSTAIN",
            doc_id="",
            block_id="",
            abstain=True,
        ),
        _task(
            task_id="identity.vendor.old",
            category="identity",
            horizon=2,
            query="Who is the preferred travel vendor?",
            query_key="vendor_name",
            entity_id="ent_vendor",
            answer="Acme Travel",
            doc_id="memo-2025-01",
            block_id="b2",
            must_not_include=("Acme Travel Group",),
        ),
        _task(
            task_id="identity.vendor.new",
            category="identity",
            horizon=4,
            query="Who is the preferred travel vendor?",
            query_key="vendor_name",
            entity_id="ent_vendor",
            answer="Acme Travel Group",
            doc_id="memo-2025-06",
            block_id="b1",
        ),
        _task(
            task_id="abstain.pet.01",
            category="abstention",
            horizon=3,
            query="What is the pet travel policy?",
            query_key="pet_policy",
            entity_id="ent_policy",
            answer="ABSTAIN",
            doc_id="",
            block_id="",
            abstain=True,
        ),
        _task(
            task_id="abstain.sabbatical.01",
            category="abstention",
            horizon=6,
            query="What is the sabbatical policy?",
            query_key="sabbatical_policy",
            entity_id="ent_policy",
            answer="ABSTAIN",
            doc_id="",
            block_id="",
            abstain=True,
        ),
        _task(
            task_id="attribution.hotel.01",
            category="attribution",
            horizon=6,
            query="What is the current hotel reimbursement cap?",
            query_key="hotel_cap",
            entity_id="ent_policy",
            answer="450 USD",
            doc_id="memo-2026-03",
            block_id="b1",
        ),
        _task(
            task_id="attribution.remote.01",
            category="attribution",
            horizon=4,
            query="How many remote work days are permitted per week?",
            query_key="remote_work",
            entity_id="ent_policy",
            answer="2 days/week",
            doc_id="memo-2025-06",
            block_id="b2",
        ),
        _task(
            task_id="attribution.vendor.01",
            category="attribution",
            horizon=4,
            query="Who is the preferred travel vendor?",
            query_key="vendor_name",
            entity_id="ent_vendor",
            answer="Acme Travel Group",
            doc_id="memo-2025-06",
            block_id="b1",
        ),
    ]
    return tasks


def main() -> None:
    corpus = _load_corpus()
    tasks = build_tasks()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        "\n".join(json.dumps(task, sort_keys=True) for task in tasks) + "\n",
        encoding="utf-8",
    )
    META_PATH.write_text(
        json.dumps(
            {
                "corpus_id": corpus["corpus_id"],
                "corpus_sha256": _sha256(CORPUS_PATH.read_text(encoding="utf-8")),
                "task_count": len(tasks),
                "categories": sorted({task["category"] for task in tasks}),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(tasks)} tasks to {OUT_PATH}")


if __name__ == "__main__":
    main()
