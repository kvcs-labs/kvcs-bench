# SPDX-License-Identifier: Apache-2.0
"""Synthetic-only unit tests for hosted MQuAKE-T end-to-end QA benchmark."""

from __future__ import annotations

import json
from typing import Any

from kvcs_bench.mquake_e2e_qa import ARMS, run_mquake_e2e_qa


def _synthetic_cases() -> list[dict[str, Any]]:
    return [
        {
            "case_id": 101,
            "requested_rewrite": [
                {
                    "prompt": "The current director of {} is",
                    "relation_id": "P57",
                    "target_new": {"str": "Bob Vance", "id": "Q2"},
                    "target_true": {"str": "Alice Smith", "id": "Q1"},
                    "subject": "North Lab",
                    "question": "Who is the current director of North Lab?",
                }
            ],
            "questions": ["Who directs the parent lab of Alpha Sensor?"],
            "answer": "Alice Smith",
            "answer_alias": ["A. Smith"],
            "new_answer": "Bob Vance",
            "new_answer_alias": ["B. Vance"],
            "single_hops": [
                {
                    "question": "Which lab built Alpha Sensor?",
                    "cloze": "Alpha Sensor was built by",
                    "answer": "North Lab",
                    "answer_alias": [],
                },
                {
                    "question": "Who is the current director of North Lab?",
                    "cloze": "The current director of North Lab is",
                    "answer": "Alice Smith",
                    "answer_alias": [],
                },
            ],
            "new_single_hops": [
                {
                    "question": "Which lab built Alpha Sensor?",
                    "cloze": "Alpha Sensor was built by",
                    "answer": "North Lab",
                    "answer_alias": [],
                },
                {
                    "question": "Who is the current director of North Lab?",
                    "cloze": "The current director of North Lab is",
                    "answer": "Bob Vance",
                    "answer_alias": [],
                },
            ],
        },
        {
            "case_id": 102,
            "requested_rewrite": [
                {
                    "prompt": "The chair of {} is",
                    "relation_id": "P488",
                    "target_new": {"str": "Diana Prince", "id": "Q4"},
                    "target_true": {"str": "Carl Sagan", "id": "Q3"},
                    "subject": "Beta Institute",
                    "question": "Who is the chair of Beta Institute?",
                }
            ],
            "questions": ["Who chairs the parent institute of Beta Widget?"],
            "answer": "Carl Sagan",
            "answer_alias": [],
            "new_answer": "Diana Prince",
            "new_answer_alias": [],
            "single_hops": [
                {
                    "question": "Which institute hosts Beta Widget?",
                    "cloze": "Beta Widget is hosted by",
                    "answer": "Beta Institute",
                    "answer_alias": [],
                },
                {
                    "question": "Who is the chair of Beta Institute?",
                    "cloze": "The chair of Beta Institute is",
                    "answer": "Carl Sagan",
                    "answer_alias": [],
                },
                {
                    "question": "What country hosts Beta Widget?",
                    "cloze": "Beta Widget operates in",
                    "answer": "Exampleland",
                    "answer_alias": [],
                },
            ],
            "new_single_hops": [
                {
                    "question": "Which institute hosts Beta Widget?",
                    "cloze": "Beta Widget is hosted by",
                    "answer": "Beta Institute",
                    "answer_alias": [],
                },
                {
                    "question": "Who is the chair of Beta Institute?",
                    "cloze": "The chair of Beta Institute is",
                    "answer": "Diana Prince",
                    "answer_alias": [],
                },
                {
                    "question": "What country hosts Beta Widget?",
                    "cloze": "Beta Widget operates in",
                    "answer": "Exampleland",
                    "answer_alias": [],
                },
            ],
        },
    ]


def test_mquake_e2e_qa_four_arms_parity_and_leaks() -> None:
    """Verify H1 future leaks in unfiltered, H2 stale leaks in cutoff, and KVCS/table parity."""
    cases = _synthetic_cases()
    meta = {"usage": {"prompt_tokens": 25, "completion_tokens": 8, "cost": 0.0001}}

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        # Simulate unfiltered retrieving H2 edit at H1 -> future leak!
        if "Bob Vance" in user and "Alice Smith" in user:
            return json.dumps({"answer": "Bob Vance", "cite": ["f_h2_1"]}), meta
        if "Bob Vance" in user:
            return json.dumps({"answer": "Bob Vance", "cite": ["f_h2_1"]}), meta
        if "Alice Smith" in user:
            return json.dumps({"answer": "Alice Smith", "cite": ["f_h1_2"]}), meta
        # Simulate stale confusion on case 102 when both Carl Sagan and Diana Prince are present.
        if "Carl Sagan" in user and "Diana Prince" in user:
            return json.dumps({"answer": "Carl Sagan", "cite": ["f_h1_2"]}), meta
        if "Diana Prince" in user:
            return json.dumps({"answer": "Diana Prince", "cite": ["f_h2_1"]}), meta
        return json.dumps({"answer": "Carl Sagan", "cite": ["f_h1_2"]}), meta

    report = run_mquake_e2e_qa(cases, complete_fn=fake_complete, model="stub-model", sample_size=2)
    assert report["arms"] == list(ARMS)
    assert report["doctor_all_ok"] is True
    assert report["kvcs_vs_table_request_parity"] == report["kvcs_vs_table_total_pairs"]
    assert report["identical_replays"] > 0

    s = report["summary"]
    assert s["unfiltered-all"]["h1_future_leaks"] >= 1
    assert s["append-only-cutoff"]["h2_stale_leaks"] >= 1
    assert s["kvcs-projected"] == s["table-matched"]
    assert s["kvcs-projected"]["overall_correct"] == 4
    assert s["kvcs-projected"]["h1_future_leaks"] == 0
    assert s["kvcs-projected"]["h2_stale_leaks"] == 0


def test_mquake_e2e_qa_distractors_hidden_tags_and_cascaded_hops() -> None:
    """Verify global distractors, hidden horizon tags, and cascaded hop supersessions."""
    cases = _synthetic_cases()
    # Add a cascaded hop difference in new_single_hops beyond requested_rewrite on case 101.
    cases[0]["new_single_hops"][1] = {
        "question": "Which country contains Alpha?",
        "cloze": "Alpha is located in",
        "answer": "Exampleland",
        "answer_alias": [],
    }
    cases[0]["single_hops"][1] = {
        "question": "Which country contains Alpha?",
        "cloze": "Alpha is located in",
        "answer": "Oldland",
        "answer_alias": [],
    }
    seen_users: list[str] = []
    seen_max_tokens: list[int] = []
    meta = {"usage": {"prompt_tokens": 20, "completion_tokens": 5, "cost": 0.0}}

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        seen_max_tokens.append(payload["max_tokens"])
        user = payload["messages"][1]["content"]
        seen_users.append(user)
        return json.dumps({"answer": "Bob Vance"}), meta

    report = run_mquake_e2e_qa(
        cases,
        complete_fn=fake_complete,
        model="stub-model",
        sample_size=2,
        global_distractors=2,
        hide_horizon_tags=True,
        include_cascaded_hops=True,
        max_tokens=4096,
    )
    assert report["max_tokens"] == 4096
    assert seen_max_tokens and all(mt == 4096 for mt in seen_max_tokens)
    assert report["global_distractors"] == 2
    assert report["hide_horizon_tags"] is True
    assert report["include_cascaded_hops"] is True
    assert report["doctor_all_ok"] is True
    assert report["kvcs_vs_table_request_parity"] == report["kvcs_vs_table_total_pairs"]
    assert any("[dist_" in u for u in seen_users)
    assert all("Query horizon:" not in u and "; horizon " not in u for u in seen_users)
    assert any("f_h2_casc_2" in u for u in seen_users)
