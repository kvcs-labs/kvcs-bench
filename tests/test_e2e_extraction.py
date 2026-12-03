# SPDX-License-Identifier: Apache-2.0
"""Synthetic-only unit tests for end-to-end automated extraction and append-only repair."""

from __future__ import annotations

import json
from typing import Any

from kvcs_bench.e2e_extraction import run_e2e_extraction


class _StubEncoder:
    def encode(self, texts):
        vecs = []
        for text in texts:
            low = text.lower()
            vecs.append(
                [
                    1.0 if "alpha" in low else 0.1,
                    1.0 if "14.2" in low or "replacement" in low else 0.1,
                    1.0 if "derived" in low else 0.1,
                ]
            )
        return vecs

    def provenance(self):
        return {"backend": "stub", "model_sha256": "0" * 64}


def test_e2e_extraction_rejections_edge_f1_and_append_repair() -> None:
    """Verify K-5 ungrounded quote rejection, edge scoring, QA, and append-only repair."""
    data: dict[str, Any] = {
        "corpus": [
            {"id": "p1", "ordinal": 1, "text": "Sensor Alpha measured 10.0 ms baseline."},
            {"id": "p2", "ordinal": 2, "text": "Derived log P2 imports p1 reading 10.0 ms."},
            {"id": "p3", "ordinal": 3, "text": "Replacement Sensor Alpha audit is 14.2 ms."},
        ],
        "questions": [
            ["q1", 3, "What is the current Sensor Alpha reading?"],
            ["q2", 3, "What is the current Derived log P2 value?"],
        ],
        "annotations": {"supersedes": [["p1", "p3"]], "depends": [["p1", "p2"]]},
        "gold": {
            "domains": {"d1": ["p1", "p2", "p3"]},
            "unsafe_from": {"p1": 3, "p2": 3},
            "numeric_anchors": {"p1": "10.0", "p2": "10.0", "p3": "14.2"},
            "tasks": {
                "q1": ["d1", "current", "14.2", "p3"],
                "q2": ["d1", "transitive reliance", "ABSTAIN", None],
            },
        },
        "protocol": {
            "candidate_cap": 3,
            "rrf_k": 20,
            "graph_seed_count": 2,
            "graph_mix": 0.35,
            "embedding_query_prefix": "Query: ",
            "system": "Return JSON with answer and cite.",
            "generation": {"temperature": 0, "stream": False},
        },
    }

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        meta = {"usage": {"prompt_tokens": 20, "completion_tokens": 10, "cost": 0.0001}}
        if "Target passage to extract [p1]" in user:
            # Deliberately ungrounded quote -> tests K-5 rejection counter.
            return (
                json.dumps(
                    {
                        "evidence_quote": "NONEXISTENT VERBATIM QUOTE",
                        "supersedes": [],
                        "depends_on": ["future_id"],  # Also invalid target rejection!
                        "rationale": "initial",
                    }
                ),
                meta,
            )
        if "Target passage to extract [p2]" in user:
            return (
                json.dumps(
                    {
                        "evidence_quote": "Derived log P2 imports p1 reading 10.0 ms.",
                        "supersedes": [],
                        "depends_on": ["p1"],
                        "rationale": "depends on p1",
                    }
                ),
                meta,
            )
        if "Target passage to extract [p3]" in user:
            # Intentionally miss supersedes p1 so append-only repair exercises missing_supersedes!
            return (
                json.dumps(
                    {
                        "evidence_quote": "Replacement Sensor Alpha audit is 14.2 ms.",
                        "supersedes": [],
                        "depends_on": [],
                        "rationale": "missed supersession",
                    }
                ),
                meta,
            )
        # QA prompts
        if "p1" in user and "Derived" in user:
            return json.dumps({"answer": "10.0", "cite": "p2"}), meta
        if "p3" in user and "Sensor Alpha reading" in user and "p1" not in user:
            return json.dumps({"answer": "14.2", "cite": "p3"}), meta
        return json.dumps({"answer": "ABSTAIN", "cite": None}), meta

    report = run_e2e_extraction(
        data, encoder=_StubEncoder(), complete_fn=fake_complete, model="stub-model"
    )
    ext = report["extraction"]
    assert ext["k5_rejections_count"] == 2
    assert ext["kernel_rejections_count"] >= 1
    assert ext["edge_scores"]["depends"]["f1"] == 1.0
    assert ext["edge_scores"]["supersedes"]["fn"] == 1

    # Before append-only repair, p1/p2 remained active -> q2 answered stale 10.0, q1 abstained.
    pre = report["e2e_qa_pre_repair"]["summary"]
    assert pre["context_stale"] == 2

    # Append-only repair appends missing supersession commit without rewriting prior commits.
    rep = report["append_only_repair"]
    assert rep["mode"] == "real_extraction_errors"
    assert rep["missing_supersedes_repaired"] == [["p1", "p3"]]
    assert rep["prior_commits_preserved_verbatim"] is True
    assert rep["commits_after"] == rep["commits_before"] + 1
    assert rep["doctor_ok"] is True

    post = rep["post_repair_summary"]
    assert post["correct"] == 2
    assert post["context_stale"] == 0


def test_e2e_extraction_constrained_ids_fuzzy_diagnostics_and_decision_hook() -> None:
    """Verify constrained_ids JSON schema, fuzzy typo diagnostics, and decision-edge hook."""
    data = {
        "corpus": [
            {"id": "fenu", "ordinal": 1, "text": "Alpha baseline metric is 10 ms."},
            {"id": "p_next", "ordinal": 2, "text": "Beta metric supersedes Alpha baseline metric."},
        ],
        "questions": [("q1", 2, "What is the current metric?")],
        "annotations": {"supersedes": [["fenu", "p_next"]], "depends": []},
        "gold": {
            "domains": {"d1": ["fenu", "p_next"]},
            "unsafe_from": {"fenu": 2},
            "numeric_anchors": {"fenu": "10.0", "p_next": "14.2"},
            "tasks": {
                "q1": ["d1", "current", "14.2", "p_next"],
            },
        },
        "protocol": {
            "candidate_cap": 2,
            "rrf_k": 20,
            "graph_seed_count": 1,
            "graph_mix": 0.35,
            "embedding_query_prefix": "Query: ",
            "system": "Return JSON with answer and cite.",
            "generation": {"temperature": 0, "stream": False},
        },
    }

    seen_extract_payloads: list[dict[str, Any]] = []
    seen_qa_payloads: list[dict[str, Any]] = []

    class _Enc:
        def provenance(self) -> dict[str, Any]:
            return {"backend": "stub"}

        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0, 0.0] for _ in texts]

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        meta = {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0}}
        if "Target passage to extract [fenu]" in user:
            seen_extract_payloads.append(payload)
            return json.dumps(
                {
                    "evidence_quote": "Alpha baseline metric is 10 ms.",
                    "supersedes": [],
                    "depends_on": [],
                }
            ), meta
        if "Target passage to extract [p_next]" in user:
            seen_extract_payloads.append(payload)
            return json.dumps(
                {
                    "evidence_quote": "Beta metric supersedes Alpha baseline metric.",
                    "supersedes": ["fenui"],
                    "depends_on": [],
                }
            ), meta
        seen_qa_payloads.append(payload)
        return json.dumps({"answer": "14.2", "cite": "p_next"}), meta

    def fake_decision(req: dict[str, Any]) -> dict[str, Any]:
        assert "sup_fenu" in req["questions"]
        return {
            "answers": {
                "sup_fenu": {"type": "noul", "noul": 0.92},
                "dep_fenu": {"type": "noul", "noul": 0.1},
            }
        }

    report = run_e2e_extraction(
        data,
        encoder=_Enc(),
        complete_fn=fake_complete,
        model="stub-flagship",
        reasoning="high",
        max_tokens=2048,
        qa_max_tokens=4096,
        constrained_ids=True,
        fuzzy_id_diagnostics=True,
        decision_model="stub-decider",
        decision_threshold=0.5,
        decision_fn=fake_decision,
    )
    assert report["max_tokens"] == 2048
    assert report["qa_max_tokens"] == 4096
    assert seen_qa_payloads and all(p["max_tokens"] == 4096 for p in seen_qa_payloads)
    assert report["constrained_ids"] is True
    assert report["fuzzy_id_diagnostics"] is True
    # First extraction batch has no prior IDs -> maxItems=0 schema; second has enum=["fenu"].
    assert seen_extract_payloads[0]["max_tokens"] == 2048
    assert (
        seen_extract_payloads[0]["response_format"]["json_schema"]["schema"]["properties"][
            "supersedes"
        ]["maxItems"]
        == 0
    )
    assert seen_extract_payloads[1]["response_format"]["json_schema"]["schema"]["properties"][
        "supersedes"
    ]["items"]["enum"] == ["fenu"]

    ext = report["extraction"]
    assert ext["k5_rejections_count"] == 1
    assert ext["rejections"][0]["suggested_matches"] == ["fenu"]
    assert ext["decision_edges_count"] == 1
    assert ext["edge_scores"]["supersedes"]["f1"] == 1.0


def test_e2e_extraction_tiered_tms_preserves_soft_decider_false_positives() -> None:
    """Verify tiered TMS flags false-positive decider edges without dropping QA context."""
    data: dict[str, Any] = {
        "corpus": [
            {"id": "p1", "ordinal": 1, "text": "Sensor Alpha baseline was 10.0 ms."},
            {
                "id": "p_indep",
                "ordinal": 2,
                "text": "Independent Channel Beta verified steady 22.5 ms output.",
            },
            {
                "id": "p3",
                "ordinal": 3,
                "text": "Sensor Alpha erratum corrected baseline to 14.2 ms.",
            },
        ],
        "questions": [
            ["q1", 3, "What is the current Independent Channel Beta output?"],
        ],
        "annotations": {"supersedes": [["p1", "p3"]], "depends": []},
        "gold": {
            "domains": {"d1": ["p1", "p_indep", "p3"]},
            "unsafe_from": {"p1": 3},
            "numeric_anchors": {"p1": "10.0", "p_indep": "22.5", "p3": "14.2"},
            "tasks": {
                "q1": ["d1", "current", "22.5", "p_indep"],
            },
        },
        "protocol": {
            "candidate_cap": 3,
            "rrf_k": 20,
            "graph_seed_count": 1,
            "graph_mix": 0.35,
            "embedding_query_prefix": "Query: ",
            "system": "Return JSON with answer and cite.",
            "generation": {"temperature": 0, "stream": False},
        },
    }

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        meta = {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0}}
        if "Target passage to extract [p1]" in user:
            return json.dumps(
                {
                    "evidence_quote": "Sensor Alpha baseline was 10.0 ms.",
                    "supersedes": [],
                    "depends_on": [],
                }
            ), meta
        if "Target passage to extract [p_indep]" in user:
            return json.dumps(
                {
                    "evidence_quote": "Independent Channel Beta verified steady 22.5 ms output.",
                    "supersedes": [],
                    "depends_on": [],
                }
            ), meta
        if "Target passage to extract [p3]" in user:
            return json.dumps(
                {
                    "evidence_quote": "Sensor Alpha erratum corrected baseline to 14.2 ms.",
                    "supersedes": ["p1"],
                    "depends_on": [],
                }
            ), meta
        if "p_indep" in user and "22.5" in user:
            return json.dumps({"answer": "22.5", "cite": "p_indep"}), meta
        return json.dumps({"answer": "ABSTAIN", "cite": None}), meta

    def fp_decider(req: dict[str, Any]) -> dict[str, Any]:
        # Inject a false-positive depends_on edge p1 -> p_indep only when extracting p_indep.
        answers = {qname: {"type": "noul", "noul": 0.0} for qname in req["questions"]}
        state_obj = json.loads(req["state"])
        if state_obj["target"]["id"] == "p_indep" and "dep_p1" in answers:
            answers["dep_p1"] = {"type": "noul", "noul": 0.85}
        return {"answers": answers}

    strict_rep = run_e2e_extraction(
        data,
        encoder=_StubEncoder(),
        complete_fn=fake_complete,
        model="stub-model",
        decision_model="stub-decider",
        decision_fn=fp_decider,
        tms_policy="strict",
    )
    assert strict_rep["e2e_qa_pre_repair"]["summary"]["correct"] == 0

    tiered_rep = run_e2e_extraction(
        data,
        encoder=_StubEncoder(),
        complete_fn=fake_complete,
        model="stub-model",
        decision_model="stub-decider",
        decision_fn=fp_decider,
        tms_policy="tiered",
    )
    assert tiered_rep["tms_policy"] == "tiered"
    assert tiered_rep["needs_review_by_horizon"] == {"3": ["p_indep"]}
    assert tiered_rep["e2e_qa_pre_repair"]["summary"]["correct"] == 1
