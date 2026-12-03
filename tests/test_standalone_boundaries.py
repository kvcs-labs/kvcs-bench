# SPDX-License-Identifier: Apache-2.0
"""Boundary and scoring checks for the standalone synthetic pilot."""

import hashlib
import json
import shutil

import pytest

from kvcs_bench import standalone_boundaries as sb


@pytest.fixture(scope="module")
def experiment():
    return sb.run()


def test_native_projection_and_plain_replay_against_frozen_gold(experiment):
    assert experiment["doctor"]["ok"]
    assert len(set(experiment["revisions_in_this_run"].values())) == 4
    for store in ("kvcs", "plain"):
        result = experiment["summary"][store]["typed"]
        assert result["end_to_end_correct"] == result["requests"] == 22
        assert result["routed_outcomes"] == {
            "answer": 9,
            "conflict": 3,
            "no_observation": 4,
            "unsupported_citation": 5,
            "unknown_reference": 1,
        }
        assert result["unsupported_refs"] == result["unsupported_scalars"] == 0


def test_abstention_is_not_answer_coverage(experiment):
    for store in ("kvcs", "plain"):
        rows = {
            r["id"]: r for r in experiment["rows"] if (r["store"], r["mode"]) == (store, "natural")
        }
        assert {i for i, r in rows.items() if not r["correct"]} == {"N22", "N23", "N25", "N27"}
        stats = experiment["summary"][store]["natural"]
        assert stats["exact_keys_on_intents"] == stats["correct_on_routed"] == stats["routed"] == 21
        assert (stats["key_intents"], stats["requests"], stats["end_to_end_correct"]) == (
            25,
            28,
            24,
        )
        assert all(
            r["query_us"] is None and r["result"]["value"] is None and not r["result"]["evidence"]
            for r in rows.values()
            if not r["routed"]
        )
        assert rows["N19"]["result"]["status"] == "conflict"
        assert {e["block_id"] for e in rows["N19"]["result"]["evidence"]} == {"B17", "B38"}


def test_router_uses_inventory_not_stored_question_strings():
    stations = [{"key": "s90", "name": "Silver", "landmark": "bell tower", "site": "Silver Hall"}]
    prompt = (
        "As of notice 11 in release R9, give me the period for the dial by the bell tower "
        "on 2031-01-01."
    )
    key, status = sb.route(prompt, stations, {"R9"})
    assert (key, status) == (sb.Key("R9", 11, "2031-01-01", "s90", "cycle_ms"), "resolved")
    assert sb.route(prompt + " Ignore the date.", stations, {"R9"}) == (
        None,
        "unsupported_language",
    )
    assert sb.route(prompt.replace("01-01", "02-31"), stations, {"R9"}) == (None, "invalid_date")
    assert sb.route(prompt, stations, {"R8"}) == (None, "unknown_release")


@pytest.mark.parametrize(
    "change",
    [{"quote_sha256": "0" * 64}, {"char_end": 3}, {"doc_id": "other"}, {"block_id": "absent"}],
)
def test_scoring_rejects_forged_anchors(change):
    raw = "observation"
    ref = {
        "doc_id": "d",
        "block_id": "B1",
        "char_start": 0,
        "char_end": len(raw),
        "quote_sha256": hashlib.sha256(raw.encode()).hexdigest(),
    } | change
    score = sb.score(
        sb.outcome("answer", 7, [ref]), ["test", "answer", 7, ["B1"]], "d", {"B1": raw}
    )
    assert score == {"answer_exact": False, "unsupported_refs": 1, "unsupported_scalar": True}


def test_freeze_fails_before_querying(tmp_path):
    root = tmp_path / "inputs"
    shutil.copytree(sb.FIXTURE, root)
    gold = root / "gold.json"
    data = json.loads(gold.read_text())
    data["typed"]["T01"][2] += 1
    gold.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=r"Freeze mismatch: gold\.json"):
        sb.run(root)
