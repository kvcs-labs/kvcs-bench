# SPDX-License-Identifier: Apache-2.0
"""Synthetic-only tests for the VersionQA routing protocol."""

from __future__ import annotations

import pytest

from kvcs_bench.versionqa import (
    BM25,
    QUESTION_TYPE,
    Chunk,
    Question,
    Route,
    canonical,
    catalog,
    curate,
    evaluate,
    kvcs_select,
    read_questions,
    route_request,
    score,
    table_select,
)


def test_csv_row_identity_and_freeze_deduplication(tmp_path):
    path = tmp_path / "questions.csv"
    question = "What changed in NumPy 2.4.0?"
    path.write_text(
        f'Type,Question,Answer\n{QUESTION_TYPE},"{question}","unused\nanswer"\n'
        f'{QUESTION_TYPE},"{question}",different\n'
        f'{QUESTION_TYPE},"What changed in NumPy 2.5.0?",unused\n'
        f'Content Retrieval,"{question}",unused\n',
        encoding="utf-8",
    )
    questions = read_questions(path)
    assert [q.row for q in questions] == [1, 2, 3, 4]
    lineage = "changelog/numpy/numpy"
    corpus = catalog("software", [Chunk("a", lineage, "240", 0, "NumPy 2.4.0", "example")])
    freeze, tasks = curate("software", questions, corpus)
    assert [p[0].row for p in tasks] == [1]
    assert freeze["dispositions"] == {
        "included": 1,
        "duplicate_question": 1,
        "missing_exact_snapshot": 1,
        "other_official_category": 1,
    }
    assert question.encode() not in canonical(freeze)
    assert b"unused" not in canonical(freeze)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("What changed in NumPy 2.4.0 and pandas 2.4.0?", "outside_software_scope"),
        ("What changed in SciPy 1.0.0 or 1.0.1?", "not_one_release"),
        ("What changed in SciPy 1.0.0-rc1?", "not_one_release"),
        ("What security notes are in NumPy 2.4.0?", "security_topic_excluded"),
    ],
)
def test_software_scope_and_release_constraints(text, reason):
    assert route_request("software", Question(1, QUESTION_TYPE, text)) == (None, reason)


def test_legal_parser_requires_an_explicit_lineage():
    question = (
        "Compare Schedule 4ZA Part 3 of the Finance Act 2003 between 2018-03-15 and 2020-07-22."
    )
    route, reason = route_request("legal", Question(1, QUESTION_TYPE, question))
    assert reason == ""
    assert route == Route(
        "legal/finance_act_2003/finance_act_2003__schedule_4ZA_part_3",
        ("2018-03-15", "2020-07-22"),
        "finance_act_2003",
    )
    assert route_request("legal", Question(2, QUESTION_TYPE, question.replace(" Part 3", ""))) == (
        None,
        "not_one_explicit_part",
    )


def test_catalog_rejects_bad_snapshot_provenance():
    lineage = "changelog/numpy/numpy"
    with pytest.raises(ValueError, match="ambiguous changelog release label"):
        catalog("software", [Chunk("a", lineage, "1110", 0, "1.1.10 or 1.11.0", "example")])
    rows = [Chunk("a", lineage, "240", i, "NumPy 2.4.0", "example") for i in range(2)]
    with pytest.raises(ValueError, match="duplicate chunk ID"):
        catalog("software", rows)


def test_native_software_index_retains_old_release_without_matching_other_lineage():
    lineage = "changelog/numpy/numpy"
    snapshots = catalog(
        "software",
        [
            Chunk("old", lineage, "240", 0, "NumPy 2.4.0", "old"),
            Chunk("new", lineage, "250", 0, "NumPy 2.5.0", "new"),
            Chunk("docs", "docs/numpy/numpy", "2.4.0", 0, "NumPy 2.4.0", "docs"),
        ],
    )
    old = Route(lineage, ("2.4.0",), "numpy")
    absent = Route(lineage, ("2.4.1",), "numpy")
    assert kvcs_select("software", snapshots.values(), [old, absent]) == {
        old: {(lineage, "2.4.0")},
        absent: set(),
    }


def test_native_legal_projection_and_independent_table_agree_on_boundaries():
    lineage = "legal/act/part_1"
    labels = ("2000-01-03", "2000-01-05", "2000-01-10")
    existing = catalog(
        "legal",
        [
            Chunk(str(i), lineage, label, 0, "clause", f"part_1_{label}")
            for i, label in enumerate(labels)
        ],
    )
    projections = {
        Route(lineage, ("2000-01-02",), "act"): set(),
        Route(lineage, ("2000-01-04", "2000-01-05"), "act"): {
            (lineage, labels[0]),
            (lineage, labels[1]),
        },
        Route(lineage, ("2000-01-10", "2000-01-12"), "act"): {(lineage, labels[2])},
    }
    assert kvcs_select("legal", existing.values(), projections) == projections
    assert {route: table_select("legal", existing.values(), route) for route in projections} == (
        projections
    )


def test_bm25_and_two_endpoint_scoring_are_deterministic():
    chunks = [
        Chunk(key, "example", "1", i, "subject", "example") for i, key in enumerate(("b", "a"))
    ]
    bm25 = BM25(chunks)
    assert bm25.rank("subject subject") == ["a", "b"]
    assert bm25.rank("absent") == []
    older, newer, other = [("example", label) for label in ("1", "2", "3")]
    expected = frozenset((older, newer))
    ranking = [older, older, other, newer]
    assert score(ranking, expected, 2) == (0, 1, 0)
    assert score(ranking, expected, 3) == (0, 1, 1)
    assert score(ranking, expected, 4) == (1, 2, 1)


def test_evaluate_shares_ranking_and_preserves_no_hit_as_miss():
    lineage = "changelog/numpy/numpy"
    chunks = [
        Chunk("rank-first", lineage, "250", 0, "NumPy 2.5.0 subject subject", "later"),
        Chunk("target", lineage, "240", 0, "NumPy 2.4.0 subject", "earlier"),
        Chunk("out-of-scope", "changelog/train/train", "240", 0, "subject", "train"),
    ]
    snapshots = catalog("software", chunks)
    route = Route(lineage, ("2.4.0",), "numpy")
    expected = frozenset({(lineage, "2.4.0")})
    tasks = [
        (Question(1, QUESTION_TYPE, "subject only"), route, expected),
        (Question(2, QUESTION_TYPE, "unknown"), route, expected),
    ]
    result = evaluate("software", chunks, snapshots, tasks, {})
    totals = result["totals"]["all"]
    assert totals["cases"] == totals["table_exact"] == totals["kvcs_exact"] == 2
    assert totals["table_bm25_complete@1"] == totals["kvcs_bm25_complete@1"] == 1
    assert totals["ranking_disagreements"] == 0
    assert result["rows"][1]["ranked_chunk_ids"]["kvcs_bm25"] == []
