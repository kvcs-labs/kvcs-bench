# SPDX-License-Identifier: Apache-2.0
"""Offline synthetic unit tests for hosted 7-arm Round 2 RAG benchmark."""

from __future__ import annotations

import json
import re
import time
import urllib.error
from typing import Any

import pytest

from kvcs_bench import round2_rag_hosted as r2h
from kvcs_bench.round2_rag_hosted import (
    ARMS,
    _prepare_wire_payload,
    _resolve_api_key_env,
    _strip_json_fence,
    complete_openrouter,
    run_hosted_round2_rag,
)


class _StubEncoder:
    def encode(self, texts):
        vecs = []
        for t in texts:
            low = t.lower()
            vecs.append(
                [
                    1.0 if "widget" in low else 0.1,
                    1.0 if "12.5" in low or "updated" in low else 0.1,
                    1.0 if "derived" in low else 0.1,
                ]
            )
        return vecs

    def provenance(self):
        return {"backend": "stub", "model_sha256": "0" * 64}


def test_round2_rag_hosted_seven_arms_and_leaks() -> None:
    """Verify 7-arm execution, KVCS/table parity, future leaks, and stale detection."""
    data: dict[str, Any] = {
        "corpus": [
            {"id": "c1", "ordinal": 1, "text": "Widget Alpha original reading is 10.0 ms."},
            {"id": "c2", "ordinal": 2, "text": "Derived note uses Widget Alpha reading 10.0 ms."},
            {"id": "c3", "ordinal": 3, "text": "Widget Alpha updated correction is 12.5 ms."},
            {"id": "c4", "ordinal": 5, "text": "Future Widget Alpha later reading is 15.0 ms."},
        ],
        "questions": [
            ["q1", 3, "What is the current Widget Alpha reading?"],
            ["q2", 3, "Should the derived note still be used?"],
        ],
        "annotations": {"depends": [["c1", "c2"]], "supersedes": [["c1", "c3"]]},
        "gold": {
            "domains": {"d1": ["c1", "c2", "c3", "c4"]},
            "unsafe_from": {"c1": 3, "c2": 3},
            "numeric_anchors": {"c1": "10.0", "c2": "10.0", "c3": "12.5", "c4": "15.0"},
            "tasks": {
                "q1": ["d1", "current", "12.5", "c3"],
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

    calls = 0

    def fake_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        nonlocal calls
        calls += 1
        user = payload["messages"][1]["content"]
        # Simulate model answering with newest/present passage in context.
        if "c4" in user:
            return json.dumps({"answer": "15.0", "cite": "c4"}), {
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.0001}
            }
        if "c3" in user and "What is the current" in user:
            return json.dumps({"answer": "12.5", "cite": "c3"}), {
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.0001}
            }
        if "c2" in user and "derived" in user:
            return json.dumps({"answer": "10.0", "cite": "c2"}), {
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.0001}
            }
        return json.dumps({"answer": "ABSTAIN", "cite": None}), {
            "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.0001}
        }

    report = run_hosted_round2_rag(
        data, encoder=_StubEncoder(), complete_fn=fake_complete, model="stub-model"
    )
    assert report["arms"] == list(ARMS)
    assert report["paired_tasks"] == 2
    assert report["model_calls"] == calls
    assert report["identical_replays"] > 0  # kvcs and table share identical request bytes

    overall = report["summary"]["overall"]
    # Unfiltered retrieves c4 -> future leak on q1/q2.
    assert overall["hybrid/unfiltered"]["context_future"] >= 1
    # Cutoff keeps stale c2 -> stale leak on q2.
    assert overall["hybrid/cutoff"]["context_stale"] >= 1
    # KVCS and Table match 2/2 with 0 leaks.
    assert overall["hybrid/kvcs"] == overall["hybrid/table"]
    assert overall["hybrid/kvcs"]["correct"] == 2
    assert overall["hybrid/kvcs"]["context_stale"] == 0
    assert overall["hybrid/kvcs"]["context_future"] == 0
    assert overall["graph/kvcs"] == overall["graph/table"]
    # Suppress unused re import check if needed.
    assert re.search(r"stub", report["answer_model"])
    assert report["reasoning"] == "none"
    assert report["max_tokens"] == 256

    seen_payloads: list[dict[str, Any]] = []

    def capture_complete(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        seen_payloads.append(payload)
        return fake_complete(payload)

    upgraded = run_hosted_round2_rag(
        data,
        encoder=_StubEncoder(),
        complete_fn=capture_complete,
        model="stub-model",
        reasoning="medium",
        max_tokens=1024,
    )
    assert upgraded["reasoning"] == "medium"
    assert upgraded["max_tokens"] == 1024
    assert seen_payloads[0]["reasoning"] == {"effort": "medium"}
    assert seen_payloads[0]["max_tokens"] == 1024


def test_dual_provider_key_resolution_and_wire_payload_normalization() -> None:
    """Resolve OpenRouter vs 302.ai keys cleanly and strip OpenRouter-only keys for 302.ai."""
    assert _resolve_api_key_env("https://openrouter.ai/api/v1") == "OPENROUTER_API_KEY"
    assert _resolve_api_key_env("https://api.302.ai/v1") == "AI302_API_KEY"
    assert _resolve_api_key_env("https://api.302ai.cn/v1") == "AI302_API_KEY"
    assert _resolve_api_key_env("https://api.302.ai/v1", "CUSTOM_KEY") == "CUSTOM_KEY"

    orig = {
        "model": "sale/claude-haiku-5-5",
        "messages": [{"role": "user", "content": "hi"}],
        "reasoning": {"enabled": False},
        "provider": {"allow_fallbacks": False, "data_collection": "deny"},
    }
    openrouter_wire = _prepare_wire_payload(orig, "https://openrouter.ai/api/v1")
    assert "provider" in openrouter_wire
    assert openrouter_wire["reasoning"] == {"enabled": False}

    ai302_wire = _prepare_wire_payload(orig, "https://api.302.ai/v1")
    assert "provider" not in ai302_wire
    assert "reasoning" not in ai302_wire
    # Original payload stays intact for deterministic request hashing.
    assert "provider" in orig
    assert orig["reasoning"] == {"enabled": False}


def test_strip_json_fence() -> None:
    """Verify outer markdown JSON code fences unwrap cleanly without altering invalid text."""
    fenced = '```json\n{"answer":"23.8","cite":"dovu"}\n```'
    assert _strip_json_fence(fenced) == '{"answer":"23.8","cite":"dovu"}'
    plain = '{"answer":"23.8","cite":"dovu"}'
    assert _strip_json_fence(plain) == plain
    malformed = "Not JSON: 71.3"
    assert _strip_json_fence(malformed) == malformed


def test_complete_openrouter_retries_timeout_but_not_http_400(monkeypatch) -> None:
    """Verify transient TimeoutError retries while client HTTP 400 fails immediately."""
    monkeypatch.setenv("AI302_API_KEY", "test-key")
    monkeypatch.setattr(time, "sleep", lambda _sec: None)

    class _Resp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._raw = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._raw

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

    attempts = {"count": 0}

    class _RetryOpener:
        def open(self, req: Any, timeout: int = 60) -> _Resp:
            assert req.headers.get("Connection") == "close"
            assert timeout == 60
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("transient read timeout")
            return _Resp(
                {
                    "model": "sale/claude-haiku-5-5",
                    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 3},
                }
            )

    monkeypatch.setattr(r2h, "_opener", lambda: _RetryOpener())
    content, meta = complete_openrouter(
        {"model": "sale/claude-haiku-5-5", "messages": [{"role": "user", "content": "hi"}]},
        api_base="https://api.302.ai/v1",
    )
    assert attempts["count"] == 2
    assert content == '{"ok": true}'
    assert meta["finish_reason"] == "stop"

    bad_attempts = {"count": 0}

    class _BadOpener:
        def open(self, _req: Any, timeout: int = 60) -> _Resp:
            _ = timeout
            bad_attempts["count"] += 1
            raise urllib.error.HTTPError(
                "https://api.302.ai/v1/chat/completions", 400, "Bad Request", {}, None
            )

    monkeypatch.setattr(r2h, "_opener", lambda: _BadOpener())
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        complete_openrouter(
            {"model": "sale/claude-haiku-5-5", "messages": [{"role": "user", "content": "hi"}]},
            api_base="https://api.302.ai/v1",
        )
    assert exc_info.value.code == 400
    assert bad_attempts["count"] == 1


def test_complete_openrouter_fallback_model_on_transient_error(monkeypatch) -> None:
    """Verify two transient failures switch cleanly to fallback_model, while 400 fails fast."""
    monkeypatch.setenv("AI302_API_KEY", "test-key")
    monkeypatch.setattr(time, "sleep", lambda _sec: None)

    class _Resp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._raw = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._raw

        def __enter__(self) -> _Resp:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

    seen_models: list[str] = []

    class _FailoverOpener:
        def open(self, req: Any, timeout: int = 60) -> _Resp:
            _ = timeout
            wire = json.loads(req.data.decode("utf-8"))
            seen_models.append(wire["model"])
            if len(seen_models) <= 2:
                raise TimeoutError("primary timed out")
            return _Resp(
                {
                    "model": wire["model"],
                    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 6, "completion_tokens": 4},
                }
            )

    monkeypatch.setattr(r2h, "_opener", lambda: _FailoverOpener())
    orig_payload = {
        "model": "sale/claude-haiku-5-5",
        "messages": [{"role": "user", "content": "hi"}],
    }
    content, meta = complete_openrouter(
        orig_payload,
        api_base="https://api.302.ai/v1",
        fallback_model="claude-haiku-5-5",
    )
    assert seen_models == [
        "sale/claude-haiku-5-5",
        "sale/claude-haiku-5-5",
        "claude-haiku-5-5",
    ]
    assert orig_payload["model"] == "sale/claude-haiku-5-5"
    assert content == '{"ok": true}'
    assert meta["served_model"] == "claude-haiku-5-5"
    assert meta["used_fallback"] is True

    seen_bad: list[str] = []

    class _BadPrimaryOpener:
        def open(self, req: Any, timeout: int = 60) -> _Resp:
            _ = timeout
            wire = json.loads(req.data.decode("utf-8"))
            seen_bad.append(wire["model"])
            raise urllib.error.HTTPError(
                "https://api.302.ai/v1/chat/completions", 400, "Bad Request", {}, None
            )

    monkeypatch.setattr(r2h, "_opener", lambda: _BadPrimaryOpener())
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        complete_openrouter(
            orig_payload,
            api_base="https://api.302.ai/v1",
            fallback_model="claude-haiku-5-5",
        )
    assert exc_info.value.code == 400
    assert seen_bad == ["sale/claude-haiku-5-5"]
