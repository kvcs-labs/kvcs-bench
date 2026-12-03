# SPDX-License-Identifier: Apache-2.0
"""Opt-in, non-batch hosted transport (OpenRouter and 302.ai) for decision-review."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
from collections.abc import Sequence
from contextlib import closing, nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from kvcs_core import sha256_hex

from kvcs_bench import decision_review as local

# Admission policy, not deployment defaults. Both values must be supplied by the caller.
ALLOWED_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
ALLOWED_MODEL = "deepseek/deepseek-v4.1-flash-1017"
AI302_ENDPOINT = "https://api.302.ai/v1/chat/completions"
AI302_ALLOWED_MODELS = frozenset({"sale/claude-haiku-5-5", "claude-haiku-5-5", "gemini-4-hydrogen"})
ALLOWED_ENDPOINT_MODELS: dict[str, frozenset[str]] = {
    ALLOWED_ENDPOINT: frozenset({ALLOWED_MODEL}),
    AI302_ENDPOINT: AI302_ALLOWED_MODELS,
}
ROUTING = {"allow_fallbacks": False, "require_parameters": True, "data_collection": "deny"}


class HostedError(RuntimeError):
    """A fixed diagnostic safe for a report or stderr."""


def _is_openrouter_endpoint(endpoint: str) -> bool:
    return urlsplit(endpoint).hostname == "openrouter.ai"


def _resolve_api_key_env(endpoint: str, api_key_env: str | None = None) -> str:
    if api_key_env is not None:
        env_name = api_key_env.strip()
        if (
            not env_name
            or not env_name.isascii()
            or not env_name.isprintable()
            or any(c.isspace() for c in env_name)
        ):
            raise HostedError("Invalid API key environment variable name")
        return env_name
    host = (urlsplit(endpoint).hostname or "").lower()
    if host == "api.302.ai" or host.endswith(".302.ai") or host.endswith(".302ai.cn"):
        return "AI302_API_KEY"
    return "OPENROUTER_API_KEY"


def _parse_proxy(proxy: str) -> tuple[str, int]:
    url = urlsplit(proxy)
    try:
        port = url.port
    except ValueError:
        raise HostedError("Invalid proxy URL") from None
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or port is None
        or not 1 <= port <= 65535
        or url.username is not None
        or url.password is not None
        or url.query != ""
        or url.fragment != ""
        or url.path not in ("", "/")
    ):
        raise HostedError("Invalid proxy URL")
    return url.hostname, port


def _sampling_settings(endpoint: str, *, max_tokens: int | None = None) -> dict:
    # Both OpenRouter and 302.ai accept local.SETTINGS; allow explicit max_tokens override.
    _ = endpoint
    settings = dict(local.SETTINGS)
    if max_tokens is not None:
        settings["max_tokens"] = max_tokens
    return settings


def _build_payload(
    endpoint: str,
    model: str,
    messages: list[dict[str, str]],
    reasoning: str,
    *,
    max_tokens: int | None = None,
) -> dict:
    payload = {
        **_sampling_settings(endpoint, max_tokens=max_tokens),
        "messages": messages,
        "model": model,
    }
    if _is_openrouter_endpoint(endpoint):
        payload["reasoning"] = {"effort": reasoning, "exclude": True}
        payload["provider"] = ROUTING
    elif reasoning != "none":
        payload["reasoning"] = {"effort": reasoning, "exclude": True}
    return payload


def _runtime_key(env_name: str = "OPENROUTER_API_KEY") -> str:
    key = os.getenv(env_name)
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise HostedError("Missing or invalid runtime API key")
    return key


def _post(endpoint: str, key: str, payload: dict, *, proxy: str | None = None) -> local.Reply:
    # Direct TLS by default; use explicit HTTP CONNECT tunnel only when proxy is supplied.
    url = urlsplit(endpoint)
    try:
        if proxy is None:
            connection = http.client.HTTPSConnection(url.hostname, timeout=local.TIMEOUT)
        else:
            proxy_host, proxy_port = _parse_proxy(proxy)
            connection = http.client.HTTPSConnection(proxy_host, proxy_port, timeout=local.TIMEOUT)
            connection.set_tunnel(url.hostname, url.port or 443)
        with closing(connection) as conn:
            conn.set_debuglevel(0)
            conn.request(
                "POST",
                url.path,
                body=local._json(payload).encode(),
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            )
            response = conn.getresponse()
            if response.status != 200:
                raise HostedError("Hosted HTTP request rejected")
            raw = response.read(local.MAX_RESPONSE_BYTES + 1)
        if len(raw) > local.MAX_RESPONSE_BYTES:
            raise HostedError("Hosted response exceeds size limit")
        data = json.loads(raw, object_pairs_hook=local._unique)
        if data["model"] != payload["model"]:
            raise HostedError("Returned model differs from requested model")
        (choice,) = data["choices"]
        if "error" in data or "error" in choice or choice.get("finish_reason") == "error":
            raise HostedError("Hosted completion failed")
        content = choice["message"].get("content")
        usage = {
            k: v
            for k, v in (data.get("usage") or {}).items()
            if k in ("prompt_tokens", "completion_tokens", "total_tokens") and type(v) is int
        }
        return local.Reply(
            content if isinstance(content, str) else None, choice.get("finish_reason"), usage
        )
    except HostedError:
        raise
    except Exception:
        # Even a malformed status line or response header can contain source text.
        raise HostedError("Hosted transport or response protocol failure") from None


def run_hosted_decision(
    fixtures: Sequence[Path],
    *,
    endpoint: str,
    model: str,
    max_calls: int,
    reasoning: str = "none",
    live: bool = False,
    source_cleared: bool = False,
    output: Path | None = None,
    api_key_env: str | None = None,
    proxy: str | None = None,
    max_tokens: int | None = None,
) -> dict:
    """Plan the entire schedule before reserving output, reading a key or making a call."""
    allowed_models = ALLOWED_ENDPOINT_MODELS.get(endpoint)
    if allowed_models is None or model not in allowed_models:
        raise HostedError("Endpoint or model is outside the replication allowlist")
    if reasoning not in ("none", "low") or type(max_calls) is not int or max_calls <= 0:
        raise HostedError("Expected none/low reasoning and a positive integer call cap")
    if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
        raise HostedError("Expected a positive integer max_tokens override")
    if not fixtures or (live and (source_cleared is not True or output is None)):
        raise HostedError("Provide fixtures; live runs require source clearance and a new report")
    env_name = _resolve_api_key_env(endpoint, api_key_env)
    if proxy is not None:
        _parse_proxy(proxy)

    try:
        prepared = [local._prepare(path) for path in fixtures]
    except Exception:
        raise HostedError("Decision fixture preflight failed") from None
    if len({meta["fixture_sha256"] for _, meta in prepared}) != len(prepared):
        raise HostedError("Duplicate decision fixture")
    planned = sum(len(trials) for trials, _ in prepared)
    if not 0 < planned <= max_calls:
        raise HostedError(
            f"Planned calls ({planned}) exceed the authorized schedule (cap {max_calls})"
        )
    report = {
        "protocol": "decision-review-v1",
        "mode": "hosted_live" if live else "hosted_offline_preflight",
        "source_cleared": source_cleared,
        "config": {
            "endpoint": endpoint,
            "model": model,
            "reasoning_effort": reasoning,
            "provider": ROUTING if _is_openrouter_endpoint(endpoint) else None,
            "sampling": _sampling_settings(endpoint, max_tokens=max_tokens),
            "api_key_env": env_name,
            "proxy_configured": proxy is not None,
            "retries": 0,
            "max_calls": max_calls,
            "timeout_seconds": local.TIMEOUT,
            "max_message_content_bytes": local.INPUT_BYTES,
            "system_sha256": sha256_hex(local.SYSTEM),
            "implementation_sha256": sha256_hex(Path(local.__file__).read_bytes()),
            "adapter_sha256": sha256_hex(Path(__file__).read_bytes()),
        },
        "planned_calls": planned,
        "attempted_calls": 0,
        "model_calls": 0,
        "cases": [],
    }

    try:
        destination = output.open("x", encoding="utf-8") if output is not None else nullcontext()
    except OSError:
        raise HostedError("Report must be a new file in a writable directory") from None
    with destination as handle:
        try:
            if not live:
                key = None
            elif env_name == "OPENROUTER_API_KEY":
                key = _runtime_key()
            else:
                key = _runtime_key(env_name)

            def complete(messages: list[dict[str, str]]) -> local.Reply:
                if key is None or report["attempted_calls"] >= min(max_calls, planned):
                    raise HostedError("Attempt outside the authorized schedule")
                report["attempted_calls"] += 1  # Count before dispatch, including failed requests.
                reply = _post(
                    endpoint,
                    key,
                    _build_payload(endpoint, model, messages, reasoning, max_tokens=max_tokens),
                    proxy=proxy,
                )
                report["model_calls"] += 1
                return reply

            for trials, meta in prepared:
                case = local._execute(
                    trials,
                    {
                        "fixture_sha256": meta["fixture_sha256"],
                        "source_sha256": meta["source_sha256"],
                        "planned_calls": len(trials),
                        "model_calls": 0,
                    },
                    complete if live else None,
                )
                # Gold may have free-form annotations. Only labels are needed to interpret scores.
                for pair in case["pairs"]:
                    pair["gold"] = {"label": pair["gold"]["label"]}
                report["cases"].append(case)
            report["status"] = "completed" if live else "preflight"
        except Exception as exc:
            report["status"] = "failed"
            if isinstance(exc, HostedError):
                raise
            raise HostedError("Hosted execution failed") from None
        finally:
            if handle is not None:
                json.dump(report, handle, indent=2, allow_nan=False)
                handle.write("\n")
    return report


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse's errors normally echo user-supplied values verbatim.
        self.exit(2, "Invalid arguments; see --help.\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true")
    modes.add_argument("--run", action="store_true", help="Perform the approved hosted run.")
    parser.add_argument(
        "--fixture", type=Path, required=True, action="append", help="Repeat per case."
    )
    parser.add_argument("--endpoint", required=True, help="Full HTTPS chat completions endpoint.")
    parser.add_argument("--model", required=True, help="Exact replication model ID.")
    parser.add_argument("--reasoning", default="none", choices=("none", "low"))
    parser.add_argument("--max-calls", type=int, required=True)
    parser.add_argument(
        "--source-cleared", action="store_true", help="All inputs are cleared for this transfer."
    )
    parser.add_argument("--api-key-env", default=None, help="Environment variable for API key.")
    parser.add_argument("--proxy", default=None, help="Explicit HTTP/HTTPS CONNECT proxy URL.")
    parser.add_argument(
        "--max-tokens", type=int, default=None, help="Optional max_tokens override."
    )
    parser.add_argument("--json", type=Path, help="New report file (required with --run).")
    args = parser.parse_args(argv)
    try:
        report = run_hosted_decision(
            args.fixture,
            endpoint=args.endpoint,
            model=args.model,
            max_calls=args.max_calls,
            reasoning=args.reasoning,
            live=args.run,
            source_cleared=args.source_cleared,
            output=args.json,
            api_key_env=args.api_key_env,
            proxy=args.proxy,
            max_tokens=args.max_tokens,
        )
    except HostedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Unable to complete replication or persist report", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {k: report[k] for k in ("status", "planned_calls", "attempted_calls", "model_calls")}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
