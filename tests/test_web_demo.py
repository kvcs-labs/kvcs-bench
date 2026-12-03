# SPDX-License-Identifier: Apache-2.0
"""Synthetic-only HTTP API tests for configurable KVCS Web visualization demo."""

from __future__ import annotations

import json
import threading
import urllib.request

from kvcs_bench.web_demo import DemoConfig, DemoWorkspace, create_server, load_demo_config


def _has_key(node: object, target: str) -> bool:
    if isinstance(node, dict):
        if target in node:
            return True
        return any(_has_key(v, target) for v in node.values())
    if isinstance(node, list):
        return any(_has_key(v, target) for v in node)
    return False


def test_demo_config_env_override(monkeypatch) -> None:
    """Verify CLI/env configuration without hardcoded parameters."""
    monkeypatch.setenv("KVCS_DEMO_PORT", "9123")
    monkeypatch.setenv("KVCS_DEMO_FIXTURE", "ablation")
    cfg = load_demo_config(["--host", "127.0.0.1"])
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 9123
    assert cfg.fixture == "ablation"


def test_web_demo_api_endpoints() -> None:
    """Exercise /api/config, /api/state, /api/impact, /api/doctor, /api/export, and /."""
    ws = DemoWorkspace(DemoConfig(host="127.0.0.1", port=0, fixture="ablation"))
    srv = create_server(ws)
    host, port = srv.server_address[:2]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://{host}:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(base + "/") as resp:
            html = resp.read().decode("utf-8")
            assert "KVCS Knowledge Version Control Explorer" in html

        with opener.open(base + "/api/config") as resp:
            cfg = json.loads(resp.read().decode("utf-8"))
            assert cfg["max_ordinal"] == 5

        with opener.open(base + "/api/state?max_reveal_ordinal=3") as resp:
            st = json.loads(resp.read().decode("utf-8"))
            ids = {a["assertion_id"] for a in st["assertions"]}
            assert "ast:base_v1" in ids
            assert "ast:base_v2" not in ids

        with opener.open(base + "/api/impact?premise_id=ast:base_v1&max_reveal_ordinal=5") as resp:
            imp = json.loads(resp.read().decode("utf-8"))
            assert set(imp["affected_assertion_ids"]) == {"ast:d1", "ast:d2"}

        with opener.open(base + "/api/doctor") as resp:
            doc = json.loads(resp.read().decode("utf-8"))
            assert doc["ok"] is True

        with opener.open(base + "/api/export?format=state&max_reveal_ordinal=5") as resp:
            exp = json.loads(resp.read().decode("utf-8"))
            assert exp["publication"] is True
            assert not _has_key(exp["state"], "quote")
            assert _has_key(exp["state"], "quote_sha256")
    finally:
        srv.shutdown()
        srv.server_close()
        ws.close()
