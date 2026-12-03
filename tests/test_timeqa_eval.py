# SPDX-License-Identifier: Apache-2.0
"""Synthetic-only unit tests for TimeQA valid-time KVCS evaluation."""

from __future__ import annotations

import json
from typing import Any

from kvcs_bench.timeqa_eval import (
    ARMS,
    parse_query_as_of,
    parse_query_interval,
    run_timeqa_eval,
)


def _synthetic_timeqa() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    easy = [
        {
            "idx": "/wiki/Synthetic_Person#P1#0",
            "question": "Which club did Synthetic Person play for from 1991 to 1994?",
            "targets": ["South United"],
            "paragraphs": [
                {
                    "title": "Early Career",
                    "text": (
                        "Synthetic Person played for North FC from 1985 to 1989 "
                        "and scored 12 goals."
                    ),
                },
                {
                    "title": "Prime Years",
                    "text": "From 1991 to 1994 Synthetic Person played for South United.",
                },
                {
                    "title": "Late Career",
                    "text": "In 1999 Synthetic Person joined East Rovers.",
                },
            ],
        },
        {
            "idx": "/wiki/Synthetic_Person#P1#1",
            "question": "Which club did Synthetic Person play for in 2020?",
            "targets": [""],
            "paragraphs": [{"title": "Retirement", "text": "Synthetic Person retired in 2001."}],
        },
    ]
    hard = [
        {
            "idx": "/wiki/Synthetic_Org#P2#0",
            "question": "Who chaired Synthetic Org in Jul 2005?",
            "targets": ["Elena Vance"],
            "paragraphs": [
                {
                    "title": "Leadership",
                    "text": "Elena Vance chaired Synthetic Org between Jan 2004 and Dec 2006.",
                },
                {
                    "title": "Leadership",
                    "text": "Marcus Reed chaired Synthetic Org from 2010 to 2014.",
                },
            ],
        }
    ]
    return easy, hard


def test_timeqa_eval_valid_time_projection_and_separate_splits() -> None:
    """Verify valid-time as_of filtering, Easy/Hard separation, and KVCS/table parity."""
    assert parse_query_as_of("Which team between Mar 1995 and Dec 1995?") == "1995-06-15"
    easy, hard = _synthetic_timeqa()
    meta = {"usage": {"prompt_tokens": 30, "completion_tokens": 5, "cost": 0.0001}}

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        if "1991 to 1994" in user and "North FC" in user:
            return json.dumps({"answer": "North FC"}), meta
        if "South United" in user:
            return json.dumps({"answer": "South United"}), meta
        if "Elena Vance" in user:
            return json.dumps({"answer": "Elena Vance"}), meta
        return json.dumps({"answer": "ABSTAIN"}), meta

    report = run_timeqa_eval(
        easy,
        hard,
        complete_fn=fake_complete,
        model="stub-model",
        sample_per_split=2,
        top_k=1,
    )
    assert report["arms"] == list(ARMS)
    assert report["easy"]["sample_size"] == 2
    assert report["hard"]["sample_size"] == 1
    assert report["easy"]["doctor_all_ok"] is True
    assert report["hard"]["doctor_all_ok"] is True
    assert report["easy"]["kvcs_vs_table_request_parity"] == 2
    assert report["hard"]["kvcs_vs_table_request_parity"] == 1
    assert (
        report["easy"]["summary"]["kvcs-valid-time-bm25"]
        == report["easy"]["summary"]["matched-table-bm25"]
    )
    assert report["easy"]["summary"]["kvcs-valid-time-bm25"]["em"] == 2
    assert report["hard"]["summary"]["kvcs-valid-time-bm25"]["em"] == 1


def test_timeqa_eval_llm_temporal_mode_fills_missing_years() -> None:
    """In ``temporal_mode='llm'``, inferred bounds recover paragraphs lacking explicit years."""
    easy = [
        {
            "idx": "/wiki/NoYear#0",
            "question": "What role did Alice hold in 2015?",
            "targets": ["Director"],
            "paragraphs": [
                {"title": "Early", "text": "Alice worked as Intern in 2010."},
                {"title": "Later", "text": "Shortly afterward she became Director."},
            ],
        }
    ]
    hard: list[dict[str, Any]] = []
    meta = {"usage": {"prompt_tokens": 20, "completion_tokens": 5, "cost": 0.0}}

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        if "Infer valid-time ISO date intervals" in user:
            return json.dumps({"intervals": {"p001": ["2014-01-01", "2018-01-01"]}}), meta
        if "became Director" in user:
            assert payload["max_tokens"] == 256
            return json.dumps({"answer": "Director"}), meta
        return json.dumps({"answer": "Intern"}), meta

    report = run_timeqa_eval(
        easy,
        hard,
        complete_fn=fake_complete,
        model="stub-model",
        sample_per_split=1,
        top_k=1,
        temporal_mode="llm",
        max_tokens=256,
    )
    assert report["temporal_mode"] == "llm"
    assert report["max_tokens"] == 256
    assert report["easy"]["summary"]["kvcs-valid-time-bm25"]["em"] == 1
    assert report["easy"]["kvcs_vs_table_request_parity"] == 1


def test_timeqa_interval_soft_and_hybrid_rrf() -> None:
    """``interval_soft`` preserves undated context and overlaps; hybrid RRF aids paraphrases."""
    assert parse_query_interval("Role in 2015?") == ("2015-01-01", "2016-01-01")
    assert parse_query_interval("Club from 1991 to 1994?") == ("1991-01-01", "1995-01-01")
    assert parse_query_interval("Since 2012 what title?") == ("2012-01-01", None)
    assert parse_query_interval("Before 2005 what city?") == (None, "2006-01-01")

    easy = [
        {
            "idx": "/wiki/SoftInterval#0",
            "question": "Which organization did Alice lead from 2014 to 2018?",
            "targets": ["Orion Labs"],
            "paragraphs": [
                {
                    "title": "Early",
                    "text": "Between 2005 and 2008 Alice advised Vega Studio.",
                },
                {
                    "title": "Background",
                    "text": "She later took executive charge at Orion Labs without interruption.",
                },
            ],
        }
    ]

    class StubEncoder:
        def encode(self, texts):
            out = []
            for t in texts:
                if "executive charge" in t or "organization" in t:
                    out.append([1.0, 0.0])
                else:
                    out.append([0.0, 1.0])
            return out

        def provenance(self):
            return {"backend": "stub"}

    meta = {"usage": {"prompt_tokens": 20, "completion_tokens": 5, "cost": 0.0}}

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        user = payload["messages"][1]["content"]
        if "Orion Labs" in user and "Vega Studio" not in user:
            return json.dumps({"answer": "Orion Labs"}), meta
        return json.dumps({"answer": "ABSTAIN"}), meta

    report = run_timeqa_eval(
        easy,
        [],
        complete_fn=fake_complete,
        model="stub-model",
        sample_per_split=1,
        top_k=1,
        filter_mode="interval_soft",
        encoder=StubEncoder(),
    )
    assert report["filter_mode"] == "interval_soft"
    assert report["retrieval_mode"] == "hybrid-rrf"
    assert report["easy"]["kvcs_vs_table_request_parity"] == 1
    assert report["easy"]["summary"]["kvcs-valid-time-bm25"]["em"] == 1
    assert report["easy"]["summary"]["global-bm25"]["em"] == 0
