# SPDX-License-Identifier: Apache-2.0
"""Known answers for overlapping paths, withdrawal, late disclosure and durability."""

import hashlib
import json
from contextlib import closing

import pytest

from kvcs_bench.round2_cost import Kernel, Table, corpus, gold_index, oracle, packed, stats, trial


@pytest.mark.parametrize("shape,targets", [("tree", [3, 4]), ("diamond", [3, 4, 5, 6])])
def test_prefix_gold_by_hand(shape, targets):
    c = corpus(8, 2, shape, 8, 0)
    history = c.load + c.updates
    # seed 0 permutes eight IDs to [4,1,5,2,0,3,7,6]; above indices are graph positions.
    ids = ["a00004", "a00001", "a00005", "a00002", "a00000", "a00003", "a00007", "a00006"]
    views = {q.name: oracle(history, q) for q in c.queries}

    def nodes(q):
        return {r[0]: r for r in views[q]["nodes"]}

    assert set(nodes("historical")) == set(ids[:-1])
    assert nodes("historical")[ids[0]][3:] == ["CLAIMED", None, None]
    assert nodes("corrected")[ids[0]][3:5] == ["SUPERSEDED", 2]
    assert nodes("corrected")[ids[1]][3:5] == ["CLAIMED", None]
    assert nodes("retracted")[ids[1]][3:5] == ["RETRACTED", 3]
    assert set(nodes("retracted")) == set(ids[:-1])
    assert set(nodes("direct")) == {ids[0], ids[1], ids[2], ids[7]}
    assert set(nodes("retracted_premise")) == {ids[1], *(ids[i] for i in targets)}
    assert set(nodes("unrelated")) == {"replacement"}
    assert len(views["late_edge"]["edges"]) == (7 if shape == "tree" else 11)
    late = next(e for e in views["late_edge"]["edges"] if e[1] == ids[7])
    source = "Synthetic evidence: corroborated:a00006."
    assert late == [
        ids[0],
        ids[7],
        "depends_on",
        4,
        {
            "doc_id": "round2-synthetic",
            "block_id": "corroborated:a00006",
            "char_start": 0,
            "char_end": len(source),
            "quote_sha256": hashlib.sha256(source.encode()).hexdigest(),
        },
    ]
    assert nodes("late_edge")[ids[7]][1] == 1
    assert nodes("late_edge")[ids[7]][3:] == ["CORROBORATED", 4, late[4]]


@pytest.mark.parametrize("cls", [Table, Kernel])
def test_durable_results_and_checkpoint(cls, tmp_path):
    c = corpus(20, 2, "diamond", 2, 19)
    gold = {q.name: oracle(c.load + c.updates, q) for q in c.queries}
    result = trial(cls, tmp_path / "db", c, gold, 2, list(reversed(c.queries)))
    assert result["kernel_checkpoints"] == ([10] if cls is Kernel else [])
    assert result["live_bytes"]["wal"] > 0
    assert result["checkpoint_bytes"]["wal"] == 0
    assert result["closed_bytes"]["total"] == result["closed_bytes"]["db"]
    assert all(len(row["warm_ms"]) == 2 for row in result["queries"].values())
    # Corrupt only an expected anchor. A matching set of assertion IDs is insufficient.
    gold["direct"]["edges"][0][4] = {}
    with pytest.raises(ValueError, match="Gold mismatch"):
        trial(cls, tmp_path / "other", c, gold, 1, c.queries)


def test_catalog_reconstructs_explicit_gold():
    c = corpus(30, 3, "diamond", 7, 42)
    gold = {q.name: oracle(c.load + c.updates, q) for q in c.queries}
    record = json.loads(packed(gold_index(gold, c.queries)))
    for name, q in record["queries"].items():
        answer = {}
        for key, positions in [("nodes", [2, 5]), ("edges", [4])]:
            answer[key] = []
            for i in q[key]:
                row = record["catalog"][key][i].copy()
                for pos in positions:
                    if row[pos] is not None:
                        row[pos] = record["anchors"][row[pos]]
                answer[key].append(row)
        assert answer == gold[name]
        assert hashlib.sha256(packed(answer).encode()).hexdigest() == q["answer_sha256"]


def test_unsealed_input_is_not_visible_after_reopen(tmp_path):
    c = corpus(8, 2, "tree", 8, 0)
    for cls in (Table, Kernel):
        path = tmp_path / cls.__name__
        with closing(cls(path, True)) as store:
            store.stage(c.load[0][1])
        with closing(cls(path, False)) as store:
            store.seal(1)
            store.stage(c.updates[0][1])
        with closing(cls(path, False)) as store:
            assert store.query(c.queries[1]) == oracle(c.load, c.queries[1])
            store.seal(2)
            assert store.query(c.queries[1]) == oracle(c.load + c.updates[:1], c.queries[1])


def test_nearest_rank_p95():
    assert stats(list(range(1, 101))) == {"n": 100, "median": 50.5, "p95": 95}
