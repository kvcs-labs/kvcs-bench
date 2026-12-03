# SPDX-License-Identifier: Apache-2.0
"""Offline contract tests: no credentials, local servers or hosted connections."""

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from kvcs_bench import decision_review as local
from kvcs_bench import hosted_decision as hosted

ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "paper-corrections"
SYNTHETIC = ROOT / "decision-synthetic.json"
PAPER = ROOT / "decision-planck.json"
CONFIG = {
    "model": "deepseek/deepseek-v4.1-flash-1017",
    "endpoint": "https://openrouter.ai/api/v1/chat/completions",
    "max_calls": 56,
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected credential access or network call")

    monkeypatch.setattr(hosted, "_runtime_key", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


def test_offline_report_and_global_cap(tmp_path):
    with pytest.raises(hosted.HostedError, match="56"):
        hosted.run_hosted_decision(
            [SYNTHETIC, PAPER],
            **(CONFIG | {"max_calls": 55}),
            live=True,
            source_cleared=True,
            output=tmp_path / "out.json",
        )
    assert not (tmp_path / "out.json").exists()
    report = hosted.run_hosted_decision([SYNTHETIC, PAPER], **CONFIG, output=tmp_path / "out.json")
    assert json.loads((tmp_path / "out.json").read_bytes()) == report
    assert report["planned_calls"] == 56
    assert report["attempted_calls"] == report["model_calls"] == 0
    for fixture, case in zip([SYNTHETIC, PAPER], report["cases"], strict=True):
        baseline = local.run_decision_review(fixture)
        assert case["fixture_sha256"] == baseline["fixture_sha256"]
        assert [p["schedule"] for p in case["pairs"]] == [p["schedule"] for p in baseline["pairs"]]
        assert case["scores"] is None


@pytest.mark.parametrize(
    "override",
    [
        {"endpoint": "http://openrouter.ai/api/v1/chat/completions"},
        {"endpoint": "https://openrouter.ai@example.invalid/api/v1/chat/completions"},
        {"endpoint": "https://openrouter.ai/api/v1/batches"},
        {"model": CONFIG["model"] + ":free"},
        {"model": ""},
        {"reasoning": "high"},
        {"max_calls": 0},
    ],
)
def test_policy_fails_closed(override, tmp_path):
    out = tmp_path / "out.json"
    with pytest.raises(hosted.HostedError):
        hosted.run_hosted_decision(
            [SYNTHETIC], **(CONFIG | override), live=True, source_cleared=True, output=out
        )
    assert not out.exists()


def test_live_requires_clearance_valid_inputs_and_exclusive_destination(tmp_path):
    out = tmp_path / "new.json"
    with pytest.raises(hosted.HostedError, match="clearance"):
        hosted.run_hosted_decision([SYNTHETIC], **CONFIG, live=True, output=out)
    with pytest.raises(hosted.HostedError, match="report"):
        hosted.run_hosted_decision([SYNTHETIC], **CONFIG, live=True, source_cleared=True)
    with pytest.raises(hosted.HostedError, match="preflight"):
        hosted.run_hosted_decision(
            [SYNTHETIC, tmp_path / "absent.json"],
            **CONFIG,
            live=True,
            source_cleared=True,
            output=out,
        )
    with pytest.raises(hosted.HostedError, match="Duplicate"):
        hosted.run_hosted_decision(
            [SYNTHETIC, SYNTHETIC], **CONFIG, live=True, source_cleared=True, output=out
        )
    assert not out.exists()
    out.write_text("prior report")
    with pytest.raises(hosted.HostedError, match="new file"):
        hosted.run_hosted_decision(
            [SYNTHETIC], **CONFIG, live=True, source_cleared=True, output=out
        )
    assert out.read_text() == "prior report"


def fake_http(monkeypatch, responder):
    requests = []

    class Connection:
        def __init__(self, host, *, timeout):
            assert host == "openrouter.ai" and timeout == local.TIMEOUT

        def set_debuglevel(self, level):
            assert level == 0

        def request(self, method, path, *, body, headers):
            assert (method, path) == ("POST", "/api/v1/chat/completions")
            assert headers["Authorization"] == "Bearer test-sentinel"
            requests.append(json.loads(body))

        def getresponse(self):
            status, value = responder(requests[-1])
            return SimpleNamespace(
                status=status, read=lambda limit: json.dumps(value).encode()[:limit]
            )

        def close(self):
            pass

    monkeypatch.setattr(hosted, "_runtime_key", lambda: "test-sentinel")
    monkeypatch.setattr(hosted.http.client, "HTTPSConnection", Connection)
    return requests


def verdict(messages):
    target = json.loads(messages[-1]["content"])["target_card"]
    return json.dumps({"label": "unaffected", "evidence_ids": [target]})


@pytest.mark.parametrize("reasoning", ["none", "low"])
def test_wire_and_scores_match_local(tmp_path, monkeypatch, capsys, reasoning):
    def respond(payload):
        return 200, {
            "model": payload["model"],
            "choices": [
                {
                    "message": {
                        "content": verdict(payload["messages"]),
                        "reasoning": "private-thought",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {"total_tokens": 44, "other": "private-thought"},
        }

    requests = fake_http(monkeypatch, respond)
    path = tmp_path / "replication.json"
    report = hosted.run_hosted_decision(
        [SYNTHETIC], **CONFIG, reasoning=reasoning, live=True, source_cleared=True, output=path
    )
    trials, _ = local._prepare(SYNTHETIC)
    assert len(requests) == report["model_calls"] == report["attempted_calls"] == len(trials)
    assert report["status"] == "completed"
    for payload, trial in zip(requests, trials, strict=True):
        assert payload == {
            **local.SETTINGS,
            "model": CONFIG["model"],
            "messages": trial.messages,
            "reasoning": {"effort": reasoning, "exclude": True},
            "provider": {
                "allow_fallbacks": False,
                "require_parameters": True,
                "data_collection": "deny",
            },
        }
    baseline = local._execute(
        trials,
        {"model_calls": 0},
        lambda msgs: local.Reply(verdict(msgs), "stop", {"total_tokens": 44}),
    )
    assert report["cases"][0]["scores"] == baseline["scores"]
    assert [p["outcomes"] for p in report["cases"][0]["pairs"]] == [
        p["outcomes"] for p in baseline["pairs"]
    ]
    persisted = path.read_text()
    assert json.loads(persisted) == report
    for private in (
        "private-thought",
        "test-sentinel",
        str(ROOT),
        local.SYSTEM,
        json.loads(trials[0].messages[-1]["content"])["cards"][0]["text"],
    ):
        assert private not in persisted
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "problem",
    ["redirect", "rate_limit", "model_mismatch", "malformed", "exception", "provider_error"],
)
def test_failure_counts_attempt_once_and_redacts(problem, tmp_path, monkeypatch, capsys):
    def respond(payload):
        if problem == "exception":
            raise ValueError("private-wire-data test-sentinel")
        if problem == "model_mismatch":
            return 200, {"model": "private-wire-data"}
        if problem == "provider_error":
            return 200, {
                "model": payload["model"],
                "choices": [{"finish_reason": "error", "error": "private-wire-data"}],
            }
        return {"redirect": 307, "rate_limit": 429, "malformed": 200}[problem], "private-wire-data"

    requests = fake_http(monkeypatch, respond)
    out = tmp_path / "run.json"
    assert (
        hosted.main(
            [
                "--run",
                "--source-cleared",
                "--fixture",
                str(SYNTHETIC),
                "--model",
                CONFIG["model"],
                "--endpoint",
                CONFIG["endpoint"],
                "--max-calls",
                "32",
                "--json",
                str(out),
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    report = json.loads(out.read_bytes())
    assert report["status"] == "failed" and report["attempted_calls"] == len(requests) == 1
    assert report["model_calls"] == 0
    for secret in ("private-wire-data", "test-sentinel"):
        assert secret not in captured.err + captured.out + out.read_text()


def fake_http_custom(
    monkeypatch,
    responder,
    *,
    expected_host: str,
    expected_port: int | None = None,
    expected_path: str,
    expected_tunnel: tuple[str, int] | None = None,
    expected_env: str | None = None,
):
    requests = []
    seen = {"tunnels": [], "envs": []}

    class Connection:
        def __init__(self, host, port=None, *, timeout):
            assert host == expected_host
            assert port == expected_port
            assert timeout == local.TIMEOUT

        def set_tunnel(self, host, port=None):
            seen["tunnels"].append((host, port))
            assert (host, port) == expected_tunnel

        def set_debuglevel(self, level):
            assert level == 0

        def request(self, method, path, *, body, headers):
            assert (method, path) == ("POST", expected_path)
            assert headers["Authorization"] == "Bearer test-sentinel"
            requests.append(json.loads(body))

        def getresponse(self):
            status, value = responder(requests[-1])
            return SimpleNamespace(
                status=status, read=lambda limit: json.dumps(value).encode()[:limit]
            )

        def close(self):
            pass

    def fake_key(*args):
        seen["envs"].append(args)
        if expected_env is not None:
            assert args == (expected_env,)
        return "test-sentinel"

    monkeypatch.setattr(hosted, "_runtime_key", fake_key)
    monkeypatch.setattr(hosted.http.client, "HTTPSConnection", Connection)
    return requests, seen


@pytest.mark.parametrize(
    "model", ["sale/claude-haiku-5-5", "claude-haiku-5-5", "gemini-4-hydrogen"]
)
def test_ai302_offline_preflight(tmp_path, model):
    out = tmp_path / "preflight-302.json"
    report = hosted.run_hosted_decision(
        [SYNTHETIC],
        endpoint=hosted.AI302_ENDPOINT,
        model=model,
        max_calls=32,
        output=out,
    )
    assert report["status"] == "preflight"
    assert report["planned_calls"] == 32
    assert report["attempted_calls"] == report["model_calls"] == 0
    assert report["config"]["endpoint"] == hosted.AI302_ENDPOINT
    assert report["config"]["model"] == model
    assert report["config"]["api_key_env"] == "AI302_API_KEY"
    assert report["config"]["provider"] is None
    assert report["config"]["proxy_configured"] is False
    assert json.loads(out.read_bytes()) == report


@pytest.mark.parametrize(
    "override",
    [
        {"endpoint": hosted.ALLOWED_ENDPOINT, "model": "sale/claude-haiku-5-5"},
        {"endpoint": hosted.AI302_ENDPOINT, "model": hosted.ALLOWED_MODEL},
        {"endpoint": "http://api.302.ai/v1/chat/completions", "model": "sale/claude-haiku-5-5"},
        {"endpoint": hosted.AI302_ENDPOINT, "model": "claude-sonnet-4-5"},
        {
            "endpoint": hosted.AI302_ENDPOINT,
            "model": "sale/claude-haiku-5-5",
            "proxy": "ftp://127.0.0.1:4080",
        },
        {
            "endpoint": hosted.AI302_ENDPOINT,
            "model": "sale/claude-haiku-5-5",
            "proxy": "http://user:pass@127.0.0.1:4080",
        },
        {
            "endpoint": hosted.AI302_ENDPOINT,
            "model": "sale/claude-haiku-5-5",
            "proxy": "http://127.0.0.1",
        },
        {"endpoint": hosted.AI302_ENDPOINT, "model": "sale/claude-haiku-5-5", "api_key_env": ""},
        {
            "endpoint": hosted.AI302_ENDPOINT,
            "model": "sale/claude-haiku-5-5",
            "api_key_env": "BAD KEY",
        },
    ],
)
def test_ai302_policy_fails_closed(override, tmp_path):
    out = tmp_path / "out.json"
    with pytest.raises(hosted.HostedError):
        hosted.run_hosted_decision(
            [SYNTHETIC],
            **(CONFIG | override),
            live=True,
            source_cleared=True,
            output=out,
        )
    assert not out.exists()


@pytest.mark.parametrize("reasoning", ["none", "low"])
def test_ai302_wire_uses_ai302_key_and_matches_local(tmp_path, monkeypatch, capsys, reasoning):
    def respond(payload):
        return 200, {
            "model": payload["model"],
            "choices": [
                {
                    "message": {
                        "content": verdict(payload["messages"]),
                        "reasoning": "private-thought",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {"total_tokens": 44, "other": "private-thought"},
        }

    requests, seen = fake_http_custom(
        monkeypatch,
        respond,
        expected_host="api.302.ai",
        expected_port=None,
        expected_path="/v1/chat/completions",
        expected_env="AI302_API_KEY",
    )
    path = tmp_path / "replication-302.json"
    report = hosted.run_hosted_decision(
        [SYNTHETIC],
        endpoint=hosted.AI302_ENDPOINT,
        model="sale/claude-haiku-5-5",
        max_calls=32,
        reasoning=reasoning,
        live=True,
        source_cleared=True,
        output=path,
    )
    trials, _ = local._prepare(SYNTHETIC)
    assert len(requests) == report["model_calls"] == report["attempted_calls"] == len(trials)
    assert seen["envs"] == [("AI302_API_KEY",)]
    assert seen["tunnels"] == []
    assert report["status"] == "completed"
    for payload, trial in zip(requests, trials, strict=True):
        expected = {
            **local.SETTINGS,
            "model": "sale/claude-haiku-5-5",
            "messages": trial.messages,
        }
        if reasoning != "none":
            expected["reasoning"] = {"effort": reasoning, "exclude": True}
        assert payload == expected
        assert "provider" not in payload
    baseline = local._execute(
        trials,
        {"model_calls": 0},
        lambda msgs: local.Reply(verdict(msgs), "stop", {"total_tokens": 44}),
    )
    assert report["cases"][0]["scores"] == baseline["scores"]
    persisted = path.read_text()
    assert json.loads(persisted) == report
    for private in (
        "private-thought",
        "test-sentinel",
        str(ROOT),
        local.SYSTEM,
        json.loads(trials[0].messages[-1]["content"])["cards"][0]["text"],
    ):
        assert private not in persisted
    assert capsys.readouterr() == ("", "")


def test_explicit_proxy_uses_connect_tunnel_and_redacts_url(tmp_path, monkeypatch):
    def respond(payload):
        return 200, {
            "model": payload["model"],
            "choices": [
                {"message": {"content": verdict(payload["messages"])}, "finish_reason": "stop"}
            ],
            "usage": {"total_tokens": 40},
        }

    requests, seen = fake_http_custom(
        monkeypatch,
        respond,
        expected_host="127.0.0.1",
        expected_port=4080,
        expected_path="/v1/chat/completions",
        expected_tunnel=("api.302.ai", 443),
        expected_env="AI302_API_KEY",
    )
    out = tmp_path / "proxy-302.json"
    rc = hosted.main(
        [
            "--run",
            "--source-cleared",
            "--fixture",
            str(SYNTHETIC),
            "--endpoint",
            hosted.AI302_ENDPOINT,
            "--model",
            "sale/claude-haiku-5-5",
            "--max-calls",
            "32",
            "--proxy",
            "http://127.0.0.1:4080",
            "--json",
            str(out),
        ]
    )
    assert rc == 0
    assert len(requests) == 32
    assert seen["tunnels"] == [("api.302.ai", 443)] * 32
    persisted = out.read_text()
    report = json.loads(persisted)
    assert report["config"]["proxy_configured"] is True
    assert "127.0.0.1" not in persisted
    assert "4080" not in persisted


def test_api_key_env_override(tmp_path, monkeypatch):
    def respond(payload):
        return 200, {
            "model": payload["model"],
            "choices": [
                {"message": {"content": verdict(payload["messages"])}, "finish_reason": "stop"}
            ],
            "usage": {"total_tokens": 40},
        }

    _, seen = fake_http_custom(
        monkeypatch,
        respond,
        expected_host="api.302.ai",
        expected_port=None,
        expected_path="/v1/chat/completions",
        expected_env="CUSTOM_API_KEY",
    )
    out = tmp_path / "custom-env.json"
    report = hosted.run_hosted_decision(
        [SYNTHETIC],
        endpoint=hosted.AI302_ENDPOINT,
        model="sale/claude-haiku-5-5",
        max_calls=32,
        live=True,
        source_cleared=True,
        api_key_env="CUSTOM_API_KEY",
        output=out,
    )
    assert seen["envs"] == [("CUSTOM_API_KEY",)]
    assert report["config"]["api_key_env"] == "CUSTOM_API_KEY"


def test_max_tokens_override_and_validation(tmp_path, monkeypatch):
    bad_out = tmp_path / "bad-max.json"
    with pytest.raises(hosted.HostedError, match="max_tokens"):
        hosted.run_hosted_decision(
            [SYNTHETIC],
            endpoint=hosted.AI302_ENDPOINT,
            model="sale/claude-haiku-5-5",
            max_calls=32,
            max_tokens=0,
            output=bad_out,
        )
    assert not bad_out.exists()

    def respond(payload):
        return 200, {
            "model": payload["model"],
            "choices": [
                {"message": {"content": verdict(payload["messages"])}, "finish_reason": "stop"}
            ],
            "usage": {"total_tokens": 40},
        }

    requests, _ = fake_http_custom(
        monkeypatch,
        respond,
        expected_host="api.302.ai",
        expected_port=None,
        expected_path="/v1/chat/completions",
        expected_env="AI302_API_KEY",
    )
    out = tmp_path / "max-4096.json"
    report = hosted.run_hosted_decision(
        [SYNTHETIC],
        endpoint=hosted.AI302_ENDPOINT,
        model="sale/claude-haiku-5-5",
        max_calls=32,
        live=True,
        source_cleared=True,
        max_tokens=4096,
        output=out,
    )
    assert report["config"]["sampling"]["max_tokens"] == 4096
    assert all(req["max_tokens"] == 4096 for req in requests)
