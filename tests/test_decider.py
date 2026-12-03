# SPDX-License-Identifier: Apache-2.0
"""Typed Decisions protocol tests with an offline clock and HTTPS responder."""

import hashlib
import io
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from kvcs_bench import decider
from kvcs_bench import decision_review as local

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "paper-corrections"
FIXTURE = ROOT / "decision-synthetic.json"
CONFIG = {
    "endpoint": "https://openrouter.ai/api/alpha/decisions",
    "model": "perplexity/pplx-decider-v1.3:free",
    "max_calls": 32,
}
SENTINEL = "private-test-content"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected network, credential access, or real delay")

    for name in ("_runtime_key", "build_opener", "sleep"):
        monkeypatch.setattr(decider, name, forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


@pytest.fixture(scope="module")
def trials():
    return local._prepare(FIXTURE)[0]


def reply(trial, *, use_refs=True):
    label = trial.gold["label"]
    answers = {
        "label": {
            "type": "choice",
            "choice": label,
            "confidence": 0.88,
            "probabilities": {k: 0.90 if k == label else 0.05 for k in local.LABELS},
        }
    }
    for key in trial.visible:
        selected = use_refs and key in trial.gold["required"]
        answers[f"cite_{key}"] = {"type": "noul", "noul": 0.5 if selected else 0.4999}
    return {
        "id": "gen-dec-test",
        "model": "perplexity/pplx-decider-v1.3-20261112",
        "provider": "Perplexity",
        "answers": answers,
        "usage": {"cost": 0, "input_tokens": 476, "output_tokens": 0, "other": SENTINEL},
        "extra": SENTINEL,
    }


def fake_wire(monkeypatch, responder):
    calls = []
    now = 0

    def sleep(seconds):
        nonlocal now
        now += round(seconds * 1e9)

    def open_request(request, *, timeout):
        nonlocal now
        assert request.full_url == CONFIG["endpoint"] and request.get_method() == "POST"
        assert request.get_header("Authorization") == "Bearer " + SENTINEL
        assert timeout == local.TIMEOUT
        calls.append((now, json.loads(request.data)))
        now += 500_000_000  # Service time contributes to start-to-start spacing.
        raw = responder(len(calls) - 1)
        response = io.BytesIO(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
        response.status = 200
        return response

    def opener(handler):
        assert (
            handler.redirect_request(None, None, 302, SENTINEL, {}, "https://example.invalid")
            is None
        )
        return SimpleNamespace(open=open_request)

    monkeypatch.setattr(decider, "_runtime_key", lambda: SENTINEL)
    monkeypatch.setattr(decider, "monotonic_ns", lambda: now)
    monkeypatch.setattr(decider, "sleep", sleep)
    monkeypatch.setattr(decider, "build_opener", opener)
    return calls


def test_offline_schedule_and_no_overwrite(tmp_path, trials):
    out = tmp_path / "preflight.json"
    report = decider.run_decider(FIXTURE, **CONFIG, output=out)
    assert json.loads(out.read_bytes()) == report
    assert (report["planned_calls"], report["attempted_calls"], report["model_calls"]) == (32, 0, 0)
    assert report["scores"] is None and report["status"] == "preflight"
    assert report["table_bfs_matches_kvcs"] == {"4": True, "5": True}
    schedule = [s for p in report["pairs"] for s in p["schedule"]]
    for s, t in zip(schedule, trials, strict=True):
        assert s["messages_sha256"] == hashlib.sha256(local._json(t.messages).encode()).hexdigest()
        assert s["arm"] == t.arm and s["question_count"] == {4: 9, 5: 10}[t.horizon]
    with pytest.raises(decider.HostedError, match="new file"):
        decider.run_decider(FIXTURE, **CONFIG, live=True, output=out)
    assert json.loads(out.read_bytes()) == report


@pytest.mark.parametrize(
    "override",
    [
        {"max_calls": 31},
        {"max_calls": 33},
        {"max_calls": True},
        {"endpoint": "http://openrouter.ai/api/alpha/decisions"},
        {"endpoint": "https://openrouter.ai@other.invalid/api/alpha/decisions"},
        {"model": "perplexity/pplx-decider-v1.3"},
        {"model": "perplexity/pplx-decider-v1.3-20261112:free"},
    ],
)
def test_admission_precedes_key_and_output(tmp_path, override):
    out = tmp_path / "run.json"
    with pytest.raises(decider.HostedError):
        decider.run_decider(FIXTURE, **(CONFIG | override), live=True, output=out)
    assert not out.exists()


def test_fixture_digest_checked_before_following_source(tmp_path, monkeypatch):
    disguised = tmp_path / FIXTURE.name
    disguised.write_text(json.dumps(json.loads(FIXTURE.read_bytes()) | {"source": "private.json"}))
    other = tmp_path / "renamed.json"
    other.write_bytes(FIXTURE.read_bytes() + b" ")
    monkeypatch.setattr(local, "_prepare", lambda *_: pytest.fail("unapproved input parsed"))
    for path in (disguised, other, ROOT / "decision-planck.json"):
        with pytest.raises(decider.HostedError, match="frozen original synthetic fixture"):
            decider.run_decider(path, **CONFIG, live=True, output=tmp_path / "out.json")
    assert not (tmp_path / "out.json").exists()


def test_paced_exact_wire_and_independent_scores(tmp_path, monkeypatch, trials):
    out = tmp_path / "out.json"

    def respond(i):
        snapshot = json.loads(out.read_bytes())
        assert snapshot["attempted_calls"] == i + 1 and snapshot["model_calls"] == i
        assert snapshot["in_flight"]["arm"] == trials[i].arm
        return reply(trials[i], use_refs=i != 0)

    calls = fake_wire(monkeypatch, respond)
    report = decider.run_decider(FIXTURE, **CONFIG, live=True, output=out)
    assert report["status"] == "completed" and report["in_flight"] is None
    assert report["attempted_calls"] == report["model_calls"] == len(calls) == 32
    assert [start for start, _ in calls] == [i * 3_200_000_000 for i in range(32)]
    outcomes = [p["outcomes"][s["arm"]] for p in report["pairs"] for s in p["schedule"]]
    for i, ((_, payload), t, outcome) in enumerate(zip(calls, trials, outcomes, strict=True)):
        assert payload.keys() == {"model", "state", "questions"}
        assert payload["model"] == CONFIG["model"] and payload["state"] == t.messages[-1]["content"]
        questions = payload["questions"]
        assert questions.keys() == {"label", *(f"cite_{k}" for k in t.visible)}
        for name, question in questions.items():
            assert question.keys() == {"instructions", "type", "criteria"}
            if name == "label":
                assert question["type"] == "choice" and set(question["criteria"]) == set(
                    local.LABELS
                )
            else:
                assert question["type"] == "noul" and set(question["criteria"]) == {"true", "false"}
                assert name.removeprefix("cite_") in question["instructions"]
        assert outcome["valid"] and outcome["correct"]
        assert outcome["evidence_ids"] == (sorted(t.gold["required"]) if i else [])
        assert outcome["references_resolve"] == outcome["citation_set_matches"] == bool(i)
        path, hist = local.ARMS[t.arm]
        context = (path or not t.gold.get("requires_paths")) and (
            hist or not t.gold.get("requires_history")
        )
        assert outcome["supported_correct"] == bool(i and context)
        assert (
            outcome["response_sha256"]
            == hashlib.sha256(json.dumps(reply(t, use_refs=i != 0)).encode()).hexdigest()
        )
    summary = report["scores"]["by_arm"]
    assert {s["correct"] for s in summary.values()} == {8}
    assert summary["both"]["supported_correct"] == 8 and summary["text"]["supported_correct"] == 4
    assert summary["text"]["classes"]["unaffected"]["citation_set_matches"] == 2
    assert report["scores"]["paired_correctness"]["text_vs_both"]["both_correct"] == 8
    assert json.loads(out.read_bytes()) == report
    for private in (
        SENTINEL,
        str(ROOT),
        decider.JUDGMENT,
        json.loads(calls[0][1]["state"])["cards"][0]["text"],
    ):
        assert private not in out.read_text()


@pytest.mark.parametrize(
    "name",
    [
        "perplexity/pplx-decider-v1.3:free",
        "perplexity/pplx-decider-v1.3",
        "perplexity/pplx-decider-v1.3-20261112:free",
        "perplexity/pplx-decider-v1.3-20261112",
    ],
)
def test_response_only_identities_and_rounded_mass(trials, name):
    t = trials[0]
    data = reply(t) | {"model": name}
    choice = data["answers"]["label"]
    for top, rest in [(0.33, 0.33), (0.51, 0.25)]:
        choice["probabilities"] = {k: top if k == choice["choice"] else rest for k in local.LABELS}
        assert decider._score(t, json.dumps(data).encode())["returned_model"] == name


@pytest.mark.parametrize(
    "bad",
    [
        "model",
        "dated",
        "cost",
        "missing_cost",
        "boolean_cost",
        "tiny_cost",
        "missing_answer",
        "extra_answer",
        "noul_type",
        "noul_bool",
        "noul_infinite",
        "noul_negative",
        "noul_text",
        "mass",
        "missing_label",
        "choice_type",
        "winner",
        "duplicate",
        "malformed",
        "provider_error",
    ],
)
def test_invalid_typed_responses_rejected(trials, bad):
    t = trials[0]
    data = reply(t)
    answers = data["answers"]
    cite = f"cite_{t.target}"
    choice = answers["label"]
    match bad:
        case "model":
            data["model"] = "openrouter/free"
        case "dated":
            data["model"] = "perplexity/pplx-decider-v1.3-20261113:free"
        case "cost":
            data["usage"]["cost"] = 0.00001
        case "boolean_cost":
            data["usage"]["cost"] = False
        case "missing_cost":
            del data["usage"]["cost"]
        case "missing_answer":
            del answers[cite]
        case "extra_answer":
            answers["cite_e000000"] = answers[cite]
        case "noul_type":
            answers[cite]["type"] = "score"
        case "noul_bool":
            answers[cite]["noul"] = True
        case "noul_infinite":
            answers[cite]["noul"] = float("inf")
        case "noul_negative":
            answers[cite]["noul"] = -0.1
        case "noul_text":
            answers[cite]["noul"] = "0.5"
        case "mass":
            choice["probabilities"] = dict.fromkeys(local.LABELS, 0.3)
        case "missing_label":
            del choice["probabilities"]["needs_review"]
        case "choice_type":
            choice["type"] = "noul"
        case "winner":
            choice["choice"] = "needs_review"
        case "provider_error":
            data["error"] = SENTINEL
    raw = json.dumps(data).encode()
    if bad == "tiny_cost":
        raw = raw.replace(b'"cost": 0', b'"cost": 1e-9999')
    if bad == "duplicate":
        raw = raw.replace(b'"noul": 0.5', b'"noul": 0, "noul": 0.5')
    if bad == "malformed":
        raw = b"not a JSON response"
    with pytest.raises(decider.HostedError):
        decider._score(t, raw)


@pytest.mark.parametrize("status", [302, 429, 503, None])
def test_failed_run_keeps_prior_outcomes_without_retry_or_raw_errors(
    tmp_path, monkeypatch, trials, capsys, status
):
    def respond(i):
        if i == 0:
            return reply(trials[0])
        if status is not None:
            raise HTTPError(CONFIG["endpoint"], status, SENTINEL, {}, io.BytesIO(SENTINEL.encode()))
        return {"model": SENTINEL}

    calls = fake_wire(monkeypatch, respond)
    out = tmp_path / "run.json"
    args = [
        "--run",
        "--fixture",
        str(FIXTURE),
        "--endpoint",
        CONFIG["endpoint"],
        "--model",
        CONFIG["model"],
        "--max-calls",
        "32",
        "--json",
        str(out),
    ]
    assert decider.main(args) == 1
    captured = capsys.readouterr()
    report = json.loads(out.read_bytes())
    assert len(calls) == report["attempted_calls"] == 2 and report["model_calls"] == 1
    assert report["status"] == "failed" and report["scores"] is None
    assert list(report["pairs"][0]["outcomes"]) == [trials[0].arm]
    assert report["in_flight"]["arm"] == trials[1].arm
    if status is not None:
        assert f"HTTP {status}" in captured.err and f"HTTP {status}" in report["error"]
    assert SENTINEL not in out.read_text() + captured.out + captured.err
