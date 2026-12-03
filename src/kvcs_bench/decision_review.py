# SPDX-License-Identifier: Apache-2.0
"""Paired correction decisions on identical evidence cards with two context ablations."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from kvcs_core import KvcsRepository, sha256_hex

from kvcs_bench.correction_replay import _kvcs_view, _paths, _plain_view
from kvcs_bench.paper_corrections import Record, _build_graph, _evidence

LABELS = ("needs_review", "unaffected", "insufficient_evidence")
ARMS = {
    "text": (False, False),
    "paths": (True, False),
    "history": (False, True),
    "both": (True, True),
}
OPAQUE = re.compile(r"e[0-9a-f]{6}\Z")
INPUT_BYTES = 8192  # UTF-8 message content before the server's chat template.
TIMEOUT = 120
MAX_RESPONSE_BYTES = 131072
SETTINGS = {
    "temperature": 0,
    "top_p": 1,
    "seed": 17,
    "max_tokens": 256,
    "stream": False,
    "n": 1,
    "response_format": {"type": "json_object"},
}
SYSTEM = (
    "Review one downstream entry for the specified correction at the stated horizon. "
    "Judge the current version of the entry identified by target_card. needs_review means "
    "it still relies directly or transitively on the corrected premise. unaffected requires "
    "positive evidence that the current entry has an independent basis for this correction. "
    "insufficient_evidence means the supplied material does not establish either. A shared "
    "value or missing path alone proves neither. Paths document historical dependence, not "
    "necessarily current use. A history transition records replacement by the cited card at "
    "its ordinal. Card order has no temporal meaning. Use only supplied evidence. Return "
    'exactly one JSON object with keys "label" (one of the three labels) and "evidence_ids" '
    "(a nonempty list of distinct card IDs). Cite the target and the minimal cards establishing "
    "your judgment, including intermediate premises and the correction for a dependency. "
    "For insufficient evidence cite the card showing the gap. No explanation."
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True)
class Trial:
    horizon: int
    target: str
    arm: str
    messages: list[dict[str, str]]
    visible: frozenset[str]
    gold: dict[str, Any]  # Scorer only; transport accepts messages, never Trial.
    allowed: frozenset[str]


def _from_paper(data: dict, path: Path) -> dict:
    raw = path.read_bytes()
    if sha256_hex(raw) != data["source_sha256"]:
        raise ValueError("Frozen paper source digest mismatch")
    source = json.loads(raw)
    aliases = data["aliases"]
    if aliases.keys() != {r["id"] for r in source["records"]} or len(set(aliases.values())) != len(
        aliases
    ):
        raise ValueError("Paper aliases must map one-to-one onto every card")
    task = source["review_task"]
    gold = data["gold"][str(task["horizon"])]
    pool = {aliases[r["id"]] for r in source["records"] if "field" not in r}
    if (
        data["premise"] != aliases[task["root"]]
        or data["horizons"] != [task["horizon"]]
        or pool != set(data["candidates"])
        or gold.keys() != pool
    ):
        raise ValueError("Paper review task or whole candidate pool changed")
    positive = {aliases[k] for k in task["expected"]}
    if any(gold[k]["label"] != ("needs_review" if k in positive else "unaffected") for k in pool):
        raise ValueError("Paper labels differ from frozen review marks")
    return {
        **data,
        "records": [{**r, "id": aliases[r["id"]]} for r in source["records"]],
        "edges": [[aliases[a], aliases[b]] for a, b in source["edge_variants"]["clean"]],
        "replacements": {aliases[a]: aliases[b] for a, b in source["replacements"].items()},
    }


def _load(path: Path) -> tuple[dict, dict[str, Record], str]:
    raw = path.read_bytes()
    data = json.loads(raw)
    if "source" in data:
        data = _from_paper(data, path.with_name(data["source"]))
    records = {r.id: r for r in (Record(**row) for row in data["records"])}
    if len(records) != len(data["records"]) or not all(OPAQUE.fullmatch(k) for k in records):
        raise ValueError("Expected unique opaque card IDs")
    edges, replacements = data["edges"], data["replacements"]
    if any(
        a not in records or b not in records or records[a].ordinal >= records[b].ordinal
        for a, b in edges
    ):
        raise ValueError("Invalid dated dependency")
    if (
        set(replacements) != {k for k, r in records.items() if r.retired_at is not None}
        or any(
            b not in records or records[a].retired_at != records[b].ordinal
            for a, b in replacements.items()
        )
        or replacements.get(data["premise"]) != data["notice"]
    ):
        raise ValueError("Invalid correction history")
    candidates, horizons = data["candidates"], data["horizons"]
    if (
        not candidates
        or len(set(candidates)) != len(candidates)
        or set(candidates) - records.keys()
        or not horizons
        or horizons != sorted(set(horizons))
        or set(map(str, horizons)) != data["gold"].keys()
    ):
        raise ValueError("Invalid candidate or horizon schedule")
    return data, records, sha256_hex(raw)


def _prepare(path: Path) -> tuple[list[Trial], dict]:
    data, records, digest = _load(path)
    root, notice = data["premise"], data["notice"]
    candidates = data["candidates"]
    trials, views = [], []
    with (
        TemporaryDirectory() as directory,
        KvcsRepository.init(
            Path(directory) / "ledger.sqlite", work_id="decision-review", edition_key="pilot"
        ) as repo,
    ):
        _build_graph(repo, records, data["edges"], data["replacements"])
        for horizon in data["horizons"]:
            view = _kvcs_view(repo, horizon)
            if view != _plain_view(records, data["edges"], data["replacements"], horizon):
                raise ValueError("KVCS and same-input version-table/BFS projections disagree")
            cards = view["cards"]
            visible = frozenset(k for k, row in records.items() if row.ordinal <= horizon)
            if cards.keys() != visible or any(
                cards[k]["evidence"] != _evidence(records[k]) for k in visible
            ):
                raise ValueError("Projected evidence anchors do not match horizon-visible cards")
            if not {root, notice, *candidates} <= visible or root not in view["reviews"]:
                raise ValueError("Target or correction not yet disclosed")
            # Historical paths include retired targets; never expose the computed review queue.
            edges = {tuple(edge) for edge in view["reviews"][root]["edges"]}
            paths = list(_paths(root, edges).values())
            history = {
                "versions": [
                    {"card": k, "ordinal": cards[k]["ordinal"], "status": cards[k]["status"]}
                    for k in sorted(visible)
                ],
                "transitions": [
                    {"prior": k, "replacement": t["evidence"]["block_id"], "ordinal": t["ordinal"]}
                    for k, t in sorted(view["transitions"].items())
                ],
            }
            views.append(
                {
                    "horizon": horizon,
                    "table_bfs_matches_kvcs": True,
                    "paths": paths,
                    "history": history,
                    "anchors": {k: cards[k]["evidence"] for k in sorted(visible)},
                }
            )
            golds = data["gold"][str(horizon)]
            if set(golds) != set(candidates) or any(
                g["label"] not in LABELS for g in golds.values()
            ):
                raise ValueError("Expected a gold label for every candidate")
            for target in candidates:
                gold = golds[target]
                required = set(gold["required"])
                allowed = required | set(gold.get("optional", ())) | {root, notice}
                if target not in required or not allowed <= visible:
                    raise ValueError("Gold citations must include target and resolve at horizon")
                arms = list(ARMS)
                shift = (len(trials) // len(arms)) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    with_paths, with_history = ARMS[arm]
                    packet = {
                        "horizon": horizon,
                        "target_card": target,
                        "corrected_premise": root,
                        "correction_notice": notice,
                        "cards": [{"id": k, "text": records[k].text} for k in sorted(visible)],
                        "paths": paths if with_paths else None,
                        "history": history if with_history else None,
                    }
                    messages = [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": _json(packet)},
                    ]
                    if _size(messages) > INPUT_BYTES:
                        raise ValueError("Input budget exceeded; no silent truncation")
                    trials.append(
                        Trial(horizon, target, arm, messages, visible, gold, frozenset(allowed))
                    )
    return trials, {
        "fixture": str(path),
        "fixture_sha256": digest,
        "case": data["case"],
        "source": data.get("source", path.name),
        "source_sha256": data.get("source_sha256", digest),
        "aliases": data.get("aliases", {}),
        "horizons": data["horizons"],
        "candidates": candidates,
        "projections": views,
    }


def _size(messages: list[dict[str, str]]) -> int:
    return sum(len(m["content"].encode()) for m in messages)


@dataclass(frozen=True)
class Reply:
    content: str | None
    finish: str | None
    usage: dict[str, int]


@dataclass(frozen=True)
class LocalChat:
    host: str
    port: int | None
    model: str

    @classmethod
    def configured(cls, base: str, model: str) -> LocalChat:
        u = urlsplit(base)
        host = u.hostname or ""
        if host == "localhost":
            host = "127.0.0.1"
        if (
            u.scheme != "http"
            or u.username is not None
            or u.password is not None
            or u.query
            or u.fragment
            or u.path.rstrip("/") not in ("", "/v1")
            or not model.strip()
        ):
            raise ValueError(
                "Set KVCS_DECISION_BASE_URL to a loopback HTTP /v1 URL "
                "and KVCS_DECISION_MODEL to its alias"
            )
        if not ipaddress.ip_address(host).is_loopback:
            raise ValueError("Only loopback addresses are permitted")
        return cls(host, u.port, model)

    def complete(self, messages: list[dict[str, str]]) -> Reply:
        # Direct HTTP connections never consult proxy settings or follow redirects.
        conn = http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT)
        try:
            conn.request(
                "POST",
                "/v1/chat/completions",
                body=_json({**SETTINGS, "model": self.model, "messages": messages}).encode(),
                headers={"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Local chat HTTP {response.status}; stopped without retry")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        finally:
            conn.close()
        if len(raw) > MAX_RESPONSE_BYTES:
            raise RuntimeError("Local chat response exceeds size limit")
        try:
            data = json.loads(raw)
            if data["model"] != self.model:
                raise RuntimeError("Returned model differs from requested alias")
            (choice,) = data["choices"]
            content = choice["message"].get("content")
            usage = {
                k: v
                for k, v in (data.get("usage") or {}).items()
                if k in ("prompt_tokens", "completion_tokens", "total_tokens") and type(v) is int
            }
            return Reply(
                content if isinstance(content, str) else None, choice.get("finish_reason"), usage
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError("Malformed local chat protocol response") from exc


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _score(trial: Trial, reply: Reply) -> dict:
    gold = trial.gold
    result = {
        "label": None,
        "evidence_ids": [],
        "valid": False,
        "correct": False,
        "references_resolve": False,
        "citation_set_matches": False,
        "supported_correct": False,
        "response_sha256": sha256_hex(reply.content) if reply.content is not None else None,
        "usage": reply.usage,
        "invalid_reason": None,
    }
    if reply.finish != "stop":
        result["invalid_reason"] = "truncated" if reply.finish == "length" else "incomplete"
        return result
    try:
        obj = json.loads(reply.content or "", object_pairs_hook=_unique)
    except ValueError, RecursionError:
        obj = None
    if (
        not isinstance(obj, dict)
        or obj.keys() != {"label", "evidence_ids"}
        or obj["label"] not in LABELS
        or not isinstance(obj["evidence_ids"], list)
        or not obj["evidence_ids"]
        or not all(isinstance(k, str) for k in obj["evidence_ids"])
    ):
        result["invalid_reason"] = "schema"
        return result
    refs = set(obj["evidence_ids"])
    if len(refs) != len(obj["evidence_ids"]) or not refs <= trial.visible:
        result["invalid_reason"] = "duplicate_or_nonvisible_reference"
        return result
    correct = obj["label"] == gold["label"]
    cites = set(gold["required"]) <= refs <= trial.allowed
    paths, history = ARMS[trial.arm]
    context = (paths or not gold.get("requires_paths")) and (
        history or not gold.get("requires_history")
    )
    return {
        **result,
        "label": obj["label"],
        "evidence_ids": sorted(refs),
        "valid": True,
        "correct": correct,
        "references_resolve": True,
        "citation_set_matches": cites,
        "supported_correct": bool(correct and cites and context),
    }


def _summarize(rows: list[dict]) -> dict:
    summary = {}
    for arm in ARMS:
        outcomes = [(r["gold"]["label"], r["outcomes"][arm]) for r in rows]
        classes = {}
        for label in LABELS:
            n = sum(g == label for g, _ in outcomes)
            predicted = sum(o["label"] == label for _, o in outcomes)
            tp = sum(g == label and o["correct"] for g, o in outcomes)
            classes[label] = {
                "n": n,
                "predicted": predicted,
                "correct": tp,
                "recall": tp / n if n else None,
                "precision": tp / predicted if predicted else None,
                "f1": 2 * tp / (n + predicted) if n + predicted else None,
                "invalid": sum(g == label and not o["valid"] for g, o in outcomes),
            }
        observed = [x["f1"] for x in classes.values() if x["n"]]
        summary[arm] = {
            "n": len(outcomes),
            "classes": classes,
            "macro_f1_present_classes": sum(observed) / len(observed),
            "invalid": sum(not o["valid"] for _, o in outcomes),
            **{
                k: sum(o[k] for _, o in outcomes)
                for k in (
                    "correct",
                    "references_resolve",
                    "citation_set_matches",
                    "supported_correct",
                )
            },
        }
    comparisons = {}
    for a, b in combinations(ARMS, 2):
        counts = Counter((r["outcomes"][a]["correct"], r["outcomes"][b]["correct"]) for r in rows)
        comparisons[f"{a}_vs_{b}"] = {
            "both_correct": counts[True, True],
            "first_only": counts[True, False],
            "second_only": counts[False, True],
            "neither": counts[False, False],
        }
    return {"by_arm": summary, "paired_correctness": comparisons}


def run_decision_review(path: Path, *, live: bool = False) -> dict:
    """Validate every contrast offline; only explicit live mode opens a local connection."""
    trials, report = _prepare(path)
    base = os.environ.get("KVCS_DECISION_BASE_URL", "")
    model = os.environ.get("KVCS_DECISION_MODEL", "")
    transport = LocalChat.configured(base, model) if live else None
    report.update(
        {
            "protocol": "decision-review-v1",
            "mode": "live" if live else "offline_preflight",
            "config": {
                "model": model if live else None,
                "base_url": base if live else None,
                "sampling": SETTINGS,
                "timeout_seconds": TIMEOUT,
                "max_message_content_bytes": INPUT_BYTES,
                "retries": 0,
                "arm_order": "cyclic rotation per horizon/candidate in fixture order",
                "system_sha256": sha256_hex(SYSTEM),
                "implementation_sha256": sha256_hex(Path(__file__).read_bytes()),
            },
            "planned_calls": len(trials),
            "model_calls": 0,
        }
    )
    return _execute(trials, report, transport.complete if transport else None)


def _execute(
    trials: list[Trial], report: dict, complete: Callable[[list[dict[str, str]]], Reply] | None
) -> dict:
    pairs = {}
    for t in trials:
        pair = pairs.setdefault(
            (t.horizon, t.target),
            {
                "horizon": t.horizon,
                "target": t.target,
                "gold": t.gold,
                "schedule": [],
                "outcomes": {},
            },
        )
        pair["schedule"].append(
            {
                "arm": t.arm,
                "messages_sha256": sha256_hex(_json(t.messages)),
                "message_content_bytes": _size(t.messages),
            }
        )
        if complete is not None:
            pair["outcomes"][t.arm] = _score(t, complete(t.messages))
            report["model_calls"] += 1
    rows = list(pairs.values())
    return {**report, "pairs": rows, "scores": _summarize(rows) if complete is not None else None}
