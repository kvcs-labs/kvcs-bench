# SPDX-License-Identifier: Apache-2.0
"""Free typed Decisions experiment on the frozen synthetic correction-review trials."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import Sequence
from decimal import Decimal
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from kvcs_bench import decision_review as local
from kvcs_bench.hosted_decision import HostedError, _Parser, _runtime_key

# Admission policy. The caller must explicitly request this endpoint, free slug and budget.
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
MODEL = "perplexity/pplx-decider-v1.3:free"
_BASE = MODEL.removesuffix(":free")
_REVISION = _BASE + "-20261112"
RESPONSE_MODELS = (MODEL, _BASE, _REVISION + ":free", _REVISION)
FIXTURE_SHA256 = "4100e623a305c1083222220517a547ec8b844dc7e0876aa86819052c896a03db"
CALL_CAP = 32
DISPATCH_INTERVAL_NS = 3_200_000_000
CITATION_THRESHOLD = Decimal("0.5")
# Three probabilities rounded to hundredths can sum to 0.99 or 1.01.
MASS_TOLERANCE = Decimal("0.01")

JUDGMENT = (
    "Judge the current version of target_card for the specified correction at the stated "
    "horizon. Use only the supplied evidence. A shared value or a missing path alone proves "
    "neither dependence nor independence. Paths document historical dependence, not necessarily "
    "current use. A history transition records replacement by the cited card at its ordinal. "
    "Card order has no temporal meaning."
)
LABEL_CRITERIA = {
    "needs_review": "The current entry relies directly or transitively on the corrected premise.",
    "unaffected": "Positive evidence shows an independent basis with respect to this correction.",
    "insufficient_evidence": "The evidence establishes neither dependence nor independence.",
}
CITATION = (
    "Is card {card} part of the minimal direct citation support for your judgment of target_card "
    "at this horizon? Cite the target and only the cards establishing the judgment, including "
    "intermediate premises and the correction when establishing dependence. For insufficient "
    "evidence, cite the card showing the gap."
)
CITE_CRITERIA = {
    "true": "This card belongs in the minimal supporting citation set.",
    "false": "This card is not needed to support this judgment.",
}


def _hash(value: bytes | str) -> str:
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def _prepare(path: Path) -> tuple[list[local.Trial], dict]:
    # Authenticate the very bytes _prepare will parse, before its optional paper-source lookup.
    try:
        with path.open("rb") as src:
            raw = src.read(local.MAX_RESPONSE_BYTES + 1)
        if _hash(raw) != FIXTURE_SHA256:
            raise HostedError("Only the frozen original synthetic fixture is authorized")
        with TemporaryDirectory() as dirname:
            snapshot = Path(dirname) / "decision-synthetic.json"
            snapshot.write_bytes(raw)
            trials, meta = local._prepare(snapshot)
        if meta["source_sha256"] != FIXTURE_SHA256 or meta["fixture_sha256"] != FIXTURE_SHA256:
            raise HostedError("Prepared fixture identity mismatch")
        if not all(view["table_bfs_matches_kvcs"] for view in meta["projections"]):
            raise HostedError("Independent projection mismatch")
        return trials, meta
    except HostedError:
        raise
    except Exception:
        raise HostedError("Synthetic fixture preflight failed") from None


def _payload(state: str) -> dict:
    # No trial, scorer metadata or gold reaches this boundary.
    questions = {"label": {"type": "choice", "instructions": JUDGMENT, "criteria": LABEL_CRITERIA}}
    for card in json.loads(state)["cards"]:
        card_id = card["id"]
        questions[f"cite_{card_id}"] = {
            "type": "noul",
            "instructions": CITATION.format(card=card_id),
            "criteria": CITE_CRITERIA,
        }
    return {"model": MODEL, "state": state, "questions": questions}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_failure(code: int) -> HostedError:
    phrase = HTTPStatus(code).phrase if code in HTTPStatus else "Request rejected"
    return HostedError(f"Decisions HTTP {int(code)}: {phrase}")


def _post(body: bytes, key: str) -> bytes:
    try:
        request = Request(
            ENDPOINT, data=body, method="POST", headers={"Content-Type": "application/json"}
        )
        request.add_unredirected_header("Authorization", f"Bearer {key}")
        # Default HTTPS certificate verification and environment proxy discovery; no SDK or retry.
        with build_opener(_NoRedirect()).open(request, timeout=local.TIMEOUT) as response:
            if response.status != 200:
                raise _http_failure(response.status)
            raw = response.read(local.MAX_RESPONSE_BYTES + 1)
        if len(raw) > local.MAX_RESPONSE_BYTES:
            raise HostedError("Decisions response exceeds size limit")
        return raw
    except HTTPError as exc:
        exc.close()
        raise _http_failure(exc.code) from None
    except HostedError:
        raise
    except Exception:
        raise HostedError("Decisions HTTPS transport failed") from None


def _probability(value: object) -> Decimal:
    if type(value) not in (int, Decimal) or not 0 <= value <= 1:
        raise HostedError("Invalid decision probability")
    return Decimal(value)


def _score(trial: local.Trial, raw: bytes) -> dict:
    try:
        data = json.loads(raw, object_pairs_hook=local._unique, parse_float=Decimal)
        if "error" in data or data["model"] not in RESPONSE_MODELS:
            raise HostedError("Decisions error or unexpected response model")
        usage = data["usage"]
        if type(usage["cost"]) not in (int, Decimal) or usage["cost"] != 0:
            raise HostedError("Expected a verified zero-cost Decisions response")
        answers = data["answers"]
        if answers.keys() != {"label", *(f"cite_{card}" for card in trial.visible)}:
            raise HostedError("Missing or unexpected Decisions answer")
        choice = answers["label"]
        label = choice["choice"]
        if (
            choice["type"] != "choice"
            or label not in local.LABELS
            or choice["probabilities"].keys() != set(local.LABELS)
        ):
            raise HostedError("Invalid three-choice decision")
        probs = {k: _probability(v) for k, v in choice["probabilities"].items()}
        if abs(sum(probs.values()) - 1) > MASS_TOLERANCE or probs[label] != max(probs.values()):
            raise HostedError("Invalid choice probability mass or winner")
        confidence = float(_probability(choice["confidence"])) if "confidence" in choice else None
        citation_probs = {}
        for card in sorted(trial.visible):
            answer = answers[f"cite_{card}"]
            if answer["type"] != "noul":
                raise HostedError("Invalid citation answer type")
            citation_probs[card] = _probability(answer["noul"])
    except HostedError:
        raise
    except Exception:
        raise HostedError("Malformed Decisions response") from None

    refs = {k for k, p in citation_probs.items() if p >= CITATION_THRESHOLD}
    gold = trial.gold
    correct = label == gold["label"]
    matches = set(gold["required"]) <= refs <= trial.allowed
    paths, history = local.ARMS[trial.arm]
    context = (paths or not gold.get("requires_paths")) and (
        history or not gold.get("requires_history")
    )
    return {
        "valid": True,  # A well-formed categorical answer remains valid with zero selected cards.
        "label": label,
        "correct": correct,
        "evidence_ids": sorted(refs),
        "references_resolve": bool(refs),  # Every returned ID was checked against this horizon.
        "citation_set_matches": matches,
        "context_sufficient": context,
        "supported_correct": correct and matches and context,
        "choice_probabilities": {k: float(v) for k, v in probs.items()},
        "choice_confidence": confidence,
        "citation_probabilities": {k: float(v) for k, v in citation_probs.items()},
        "returned_model": data["model"],
        "usage": {
            "cost": 0,
            **{
                k: usage[k]
                for k in ("input_tokens", "output_tokens")
                if type(usage.get(k)) is int and usage[k] >= 0
            },
        },
        "response_sha256": _hash(raw),
    }


def _save(path: Path | None, report: dict, *, initial: bool = False) -> None:
    """Publish complete snapshots. Only an exclusively created report is ever updated."""
    if path is None:
        return
    try:
        with TemporaryDirectory(dir=path.parent) as staging:
            snapshot = Path(staging) / "report"
            with snapshot.open("x", encoding="utf-8") as tmp:
                os.fchmod(tmp.fileno(), 0o600)
                json.dump(report, tmp, indent=2, allow_nan=False)
                tmp.write("\n")
                tmp.flush()
                os.fsync(tmp.fileno())
            if initial:
                os.link(snapshot, path)  # Atomic no-clobber even if two runs start together.
            else:
                os.replace(snapshot, path)
    except FileExistsError:
        raise HostedError("Report must be a new file") from None
    except OSError:
        raise HostedError("Unable to persist Decisions report") from None


def _wait(previous: int | None) -> None:
    if previous is not None:
        while (remaining := previous + DISPATCH_INTERVAL_NS - monotonic_ns()) > 0:
            sleep(remaining / 1_000_000_000)


def run_decider(
    fixture: Path,
    *,
    endpoint: str,
    model: str,
    max_calls: int,
    live: bool = False,
    output: Path | None = None,
) -> dict:
    if endpoint != ENDPOINT or model != MODEL:
        raise HostedError("Only the exact free model and Decisions endpoint are authorized")
    if type(max_calls) is not int or max_calls != CALL_CAP:
        raise HostedError("This experiment requires an explicit cap of 32 calls")
    if live and output is None:
        raise HostedError("Live execution requires a new report file")
    trials, meta = _prepare(fixture)
    if len(trials) != max_calls:
        raise HostedError("Prepared schedule differs from the authorized 32 calls")
    pairs = {}
    jobs = []
    for trial in trials:
        pair = pairs.setdefault(
            (trial.horizon, trial.target),
            {
                "horizon": trial.horizon,
                "target": trial.target,
                "gold": {"label": trial.gold["label"]},
                "schedule": [],
                "outcomes": {},
            },
        )
        payload = _payload(trial.messages[1]["content"])
        body = local._json(payload).encode()
        pair["schedule"].append(
            {
                "arm": trial.arm,
                "messages_sha256": _hash(local._json(trial.messages)),
                "state_sha256": _hash(payload["state"]),
                "questions_sha256": _hash(local._json(payload["questions"])),
                "request_sha256": _hash(body),
                "question_count": len(payload["questions"]),
            }
        )
        jobs.append((trial, pair, body))
    report = {
        "protocol": "synthetic-typed-decider-v1",
        "status": "running" if live else "preflight",
        "mode": "live" if live else "offline_preflight",
        "fixture_sha256": FIXTURE_SHA256,
        "table_bfs_matches_kvcs": {
            str(v["horizon"]): v["table_bfs_matches_kvcs"] for v in meta["projections"]
        },
        "config": {
            "model": model,
            "endpoint": endpoint,
            "allowed_response_models": list(RESPONSE_MODELS),
            "required_cost": 0,
            "retries": 0,
            "max_calls": max_calls,
            "minimum_dispatch_interval_seconds": DISPATCH_INTERVAL_NS / 1_000_000_000,
            "timeout_seconds": local.TIMEOUT,
            "citation_threshold_inclusive": float(CITATION_THRESHOLD),
            "choice_mass_absolute_tolerance": float(MASS_TOLERANCE),
            "adapter_sha256": _hash(Path(__file__).read_bytes()),
            "trial_builder_sha256": _hash(Path(local.__file__).read_bytes()),
        },
        "planned_calls": len(jobs),
        "attempted_calls": 0,
        "model_calls": 0,
        "pairs": list(pairs.values()),
        "scores": None,
        "in_flight": None,
    }
    _save(output, report, initial=True)
    if not live:
        return report
    previous = None
    try:
        key = _runtime_key()
        for trial, pair, body in jobs:
            _wait(previous)
            if report["attempted_calls"] >= max_calls:
                raise HostedError("Dispatch would exceed the authorized budget")
            report["attempted_calls"] += 1
            report["in_flight"] = {
                "horizon": trial.horizon,
                "target": trial.target,
                "arm": trial.arm,
            }
            _save(output, report)
            previous = monotonic_ns()
            pair["outcomes"][trial.arm] = _score(trial, _post(body, key))
            report["model_calls"] += 1
            report["in_flight"] = None
            _save(output, report)
        scores = local._summarize(report["pairs"])
        for arm, summary in scores["by_arm"].items():
            for label, counts in summary["classes"].items():
                outcomes = [
                    p["outcomes"][arm] for p in report["pairs"] if p["gold"]["label"] == label
                ]
                for metric in ("references_resolve", "citation_set_matches", "supported_correct"):
                    counts[metric] = sum(o[metric] for o in outcomes)
        report.update(status="completed", scores=scores)
    except (Exception, KeyboardInterrupt) as exc:
        error = (
            str(exc)
            if isinstance(exc, HostedError)
            else "Decisions execution interrupted or failed"
        )
        report.update(status="failed", error=error)
        _save(output, report)
        raise HostedError(error) from None
    _save(output, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--preflight", action="store_true", help="Prepare all trials without a key or network."
    )
    mode.add_argument(
        "--run", action="store_true", help="Dispatch the frozen synthetic trials once."
    )
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-calls", type=int, required=True)
    parser.add_argument("--json", type=Path, help="New report path (required with --run).")
    args = parser.parse_args(argv)
    try:
        report = run_decider(
            args.fixture,
            endpoint=args.endpoint,
            model=args.model,
            max_calls=args.max_calls,
            live=args.run,
            output=args.json,
        )
    except HostedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Unable to complete Decisions experiment", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {k: report[k] for k in ("status", "planned_calls", "attempted_calls", "model_calls")}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
