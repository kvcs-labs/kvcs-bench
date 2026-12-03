# SPDX-License-Identifier: Apache-2.0
"""Offline paired-design, scoring, and transport contract tests; no inference."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import pytest

from kvcs_bench import decision_review as dr
from kvcs_bench.cli import main

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "paper-corrections"
SYNTH = FIXTURES / "decision-synthetic.json"
PAPER = FIXTURES / "decision-planck.json"


@pytest.mark.parametrize(("path", "count"), [(SYNTH, 32), (PAPER, 24)])
def test_paired_ablation_and_no_metadata_leak(path: Path, count: int) -> None:
    trials, report = dr._prepare(path)
    data, records, _ = dr._load(path)
    assert len(trials) == count
    assert all(v["table_bfs_matches_kvcs"] for v in report["projections"])
    for horizon in data["horizons"]:
        scheduled = [t for t in trials if t.horizon == horizon]
        assert [t.target for t in scheduled[::4]] == data["candidates"]
        for start in range(0, len(scheduled), 4):
            group = scheduled[start : start + 4]
            assert {t.arm for t in group} == dr.ARMS.keys()
            packets = [json.loads(t.messages[1]["content"]) for t in group]
            visible = {k for k, r in records.items() if r.ordinal <= horizon}
            for t, packet in zip(group, packets, strict=True):
                assert t.messages[0] == {"role": "system", "content": dr.SYSTEM}
                assert packet.keys() == {
                    "cards",
                    "horizon",
                    "target_card",
                    "correction_notice",
                    "corrected_premise",
                    "paths",
                    "history",
                }
                assert packet["cards"] == [
                    {"id": k, "text": records[k].text} for k in sorted(visible)
                ]
                assert all(k not in str(t.messages) for k in data.get("aliases", {}))
                assert all(
                    k not in str(t.messages) and r.text not in str(t.messages)
                    for k, r in records.items()
                    if k not in visible
                )
                assert all(dr.OPAQUE.fullmatch(k) for k in visible)
                assert (
                    packet.pop("paths") is not None,
                    packet.pop("history") is not None,
                ) == dr.ARMS[t.arm]
            assert all(packet == packets[0] for packet in packets)


def test_synthetic_horizon_flip_and_ambiguous_path_support() -> None:
    trials, _ = dr._prepare(SYNTH)

    def one(horizon, target, arm):
        return next(t for t in trials if (t.horizon, t.target, t.arm) == (horizon, target, arm))

    assert one(4, "e39ac64", "text").gold["label"] == "needs_review"
    assert one(5, "e39ac64", "text").gold["label"] == "unaffected"
    for target, horizon, supporting_arm in [("eb34a90", 4, "paths"), ("e39ac64", 5, "history")]:
        trial = one(horizon, target, "text")

        def answer(refs, label=trial.gold["label"]):
            return dr.Reply(json.dumps({"label": label, "evidence_ids": refs}), "stop", {})

        unrelated = dr._score(trial, answer(["e049c23"]))
        assert unrelated["correct"] and unrelated["references_resolve"]
        assert not unrelated["citation_set_matches"] and not unrelated["supported_correct"]
        reply = answer(trial.gold["required"])
        assert dr._score(trial, reply)["citation_set_matches"]
        assert not dr._score(trial, reply)["supported_correct"]
        assert dr._score(one(horizon, target, supporting_arm), reply)["supported_correct"]
        assert not dr._score(one(horizon, target, supporting_arm), answer(sorted(trial.visible)))[
            "supported_correct"
        ]


def test_preflight_is_offline_deterministic_and_free_of_source(
    tmp_path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(
        dr.LocalChat, "configured", Mock(side_effect=AssertionError("No network configuration"))
    )
    dest = tmp_path / "preflight.json"
    assert (
        main(["decision-review", "--fixture", str(PAPER), "--preflight", "--json", str(dest)]) == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report == json.loads(dest.read_bytes()) == dr.run_decision_review(PAPER)
    assert report["scores"] is None and report["model_calls"] == 0 and report["planned_calls"] == 24
    assert all(not r["outcomes"] for r in report["pairs"])
    assert Counter(r["gold"]["label"] for r in report["pairs"]) == {
        "needs_review": 4,
        "unaffected": 2,
    }
    source = json.loads((FIXTURES / "planck-relike.json").read_bytes())
    assert all(r["text"] not in dest.read_text() for r in source["records"])
    assert dr.SYSTEM not in dest.read_text()


def test_fails_closed_on_digest_gold_parity_and_budget(tmp_path, monkeypatch) -> None:
    data = json.loads(PAPER.read_bytes())
    path = tmp_path / PAPER.name
    src = tmp_path / data["source"]
    path.write_text(json.dumps(data))
    src.write_bytes(b"{}")
    with pytest.raises(ValueError, match="digest mismatch"):
        dr._prepare(path)
    src.write_bytes((FIXTURES / data["source"]).read_bytes())
    data["gold"]["3"][data["candidates"][0]]["label"] = "insufficient_evidence"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="frozen review marks"):
        dr._prepare(path)
    with monkeypatch.context() as m:
        m.setattr(dr, "_plain_view", lambda *_: {})
        with pytest.raises(ValueError, match="projections disagree"):
            dr._prepare(SYNTH)
    monkeypatch.setattr(dr, "INPUT_BYTES", 50)
    with pytest.raises(ValueError, match="Input budget exceeded"):
        dr._prepare(SYNTH)


def test_count_invalid_outputs_and_preserve_pairs() -> None:
    trials, config = dr._prepare(PAPER)
    private = "untrusted free-form reply"

    def scripted(messages):
        packet = json.loads(messages[-1]["content"])
        if packet["paths"] is None:
            return dr.Reply(private, "stop", {})
        return dr.Reply(
            json.dumps({"label": "needs_review", "evidence_ids": [packet["target_card"]]}),
            "stop",
            {},
        )

    report = dr._execute(trials, {**config, "model_calls": 0}, scripted)
    assert report["model_calls"] == 24
    assert private not in json.dumps(report)
    scores = report["scores"]
    assert scores["paired_correctness"]["text_vs_paths"] == {
        "both_correct": 0,
        "first_only": 0,
        "second_only": 4,
        "neither": 2,
    }
    assert scores["by_arm"]["text"]["invalid"] == 6
    assert scores["by_arm"]["text"]["classes"]["needs_review"]["recall"] == 0
    assert scores["by_arm"]["text"]["classes"]["insufficient_evidence"]["recall"] is None
    assert scores["by_arm"]["paths"]["correct"] == 4
    assert scores["by_arm"]["paths"]["supported_correct"] == 0


def test_reject_duplicate_unknown_future_and_truncated_citations() -> None:
    trials, _ = dr._prepare(SYNTH)
    t = trials[0]
    for refs in [[t.target, t.target], ["e736e81"], ["private-text"], [], [None]]:
        obj = json.dumps({"label": "unaffected", "evidence_ids": refs})
        score = dr._score(t, dr.Reply(obj, "stop", {}))
        assert not score["valid"] and not score["evidence_ids"]
        assert "private-text" not in json.dumps(score)
    for body, finish, why in [
        (
            '{"label":"unaffected","label":"unaffected","evidence_ids":["e5ae048"]}',
            "stop",
            "schema",
        ),
        ("{}", "length", "truncated"),
        (None, "stop", "schema"),
    ]:
        assert dr._score(t, dr.Reply(body, finish, {}))["invalid_reason"] == why


def test_common_chat_contract_no_redirect_or_error_body(monkeypatch) -> None:
    mock = Mock()
    monkeypatch.setattr(dr.http.client, "HTTPConnection", mock)
    for url in [
        "https://localhost/v1",
        "http://127.0.0.1/v1?key=x",
        "http://user@localhost/v1",
        "http://example.com/v1",
        "http://192.0.2.1/v1",
    ]:
        with pytest.raises(ValueError):
            dr.LocalChat.configured(url, "local-alias")
    chat = dr.LocalChat.configured("http://localhost:12345/v1", "local-alias")
    resp = mock.return_value.getresponse.return_value
    resp.status = 200
    data = {
        "model": "local-alias",
        "choices": [
            {"message": {"content": "{}", "reasoning_content": "PRIVATE"}, "finish_reason": "stop"}
        ],
        "usage": {"total_tokens": 15, "notes": "PRIVATE"},
    }
    resp.read.return_value = json.dumps(data).encode()
    messages = [{"role": "user", "content": "synthetic request"}]
    assert chat.complete(messages) == dr.Reply("{}", "stop", {"total_tokens": 15})
    call = mock.return_value.request.call_args
    assert call.args == ("POST", "/v1/chat/completions")
    assert json.loads(call.kwargs["body"]) == {
        **dr.SETTINGS,
        "model": "local-alias",
        "messages": messages,
    }
    assert "Authorization" not in call.kwargs["headers"]
    data["model"] = "wrong-model"
    resp.read.return_value = json.dumps(data).encode()
    with pytest.raises(RuntimeError, match="differs from requested alias"):
        chat.complete(messages)
    resp.status = 307
    resp.read.reset_mock()
    with pytest.raises(RuntimeError, match="HTTP 307"):
        chat.complete(messages)
    resp.read.assert_not_called()
    assert mock.return_value.close.call_count == 3
