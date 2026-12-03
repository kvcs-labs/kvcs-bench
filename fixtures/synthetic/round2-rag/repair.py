# SPDX-License-Identifier: LicenseRef-Proprietary
"""Pre-frozen schema-only replicate using the exact original retrieval traces."""

import argparse
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from kvcs_bench import round2_rag as rag

HERE = Path(__file__).resolve().parent
LOCK = HERE / "repair-freeze.json"
OUTPUT = Path("reports/round2-rag-repair.json")


def constrain(req, ids):
    """Only observable IDs restrict citations. Numeric space does not use the gold."""
    numeric = {"type": "string", "pattern": "^-?[0-9]+(\\.[0-9]+)?$"}

    def form(answer, cite):
        return {
            "type": "object",
            "properties": {"answer": answer, "cite": cite},
            "required": ["answer", "cite"],
            "additionalProperties": False,
        }

    schema = {
        "oneOf": [
            form(numeric, {"type": "string", "enum": list(ids)}),
            form({"const": "ABSTAIN"}, {"type": "null"}),
        ]
    }
    return {
        **req,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "measurement", "strict": True, "schema": schema},
        },
    }


def wire():
    first = rag.read(rag.REPORT)
    data = rag.inputs()
    p = data["protocol"]
    cards = {r["id"]: rag.Record(**r) for r in data["corpus"]}
    queries = {q: (h, text) for q, h, text in data["questions"]}
    requests = []
    for row in first["decisions"]:
        h, text = queries[row["task"]]
        ids = row["context"]
        req = rag.request(first["answer_alias"], p, h, text, ids, cards)
        if rag.sha(rag.canonical(req)) != row["request_sha256"] or h != row["horizon"]:
            raise ValueError("Original request reconstruction differs")
        requests.append(constrain(req, ids))
    return first, data, cards, requests


def pin():
    rag.frozen()
    first, _, _, requests = wire()
    keys = [
        [r["task"], r["arm"], rag.sha(rag.canonical(req))]
        for r, req in zip(first["decisions"], requests, strict=True)
    ]
    return {
        "original_report_sha256": rag.digest(rag.REPORT),
        "original_freeze_sha256": rag.digest(rag.FREEZE),
        "repair_source_sha256": rag.digest(Path(__file__)),
        "audit_source_sha256": rag.digest(HERE / "audit.py"),
        "wrapper_sha256": rag.digest(Path("harness/local-decision-server.sh")),
        "original_embedding_provenance": first["embedding"],
        "answer_runtime": first["answer_runtime"],
        "change": (
            "Only response_format changes; same ordered contexts, messages, alias and sampler. "
            "No options drawn from gold. One live call per unique repair request; "
            "no retries or cross-run replay."
        ),
        "request_manifest_sha256": rag.sha(rag.canonical(keys)),
        "requests": keys,
    }


def verify():
    lock = rag.read(LOCK)
    if lock["manifest"] != pin():
        raise ValueError("Repair freeze mismatch")
    return lock


def run():
    lock = verify()
    first, data, cards, requests = wire()
    if (
        os.environ["KVCS_DECISION_MODEL"] != first["answer_alias"]
        or rag.digest(Path(os.environ["MODEL"])) != data["protocol"]["answer_model_sha256"]
    ):
        raise ValueError("Generator identity differs")
    runtime = subprocess.run(
        [os.environ.get("LLAMA_SERVER", "llama-server"), "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    if (runtime.stderr or runtime.stdout).strip() != first["answer_runtime"]:
        raise ValueError("llama.cpp build differs")
    endpoint = rag.local_endpoint(os.environ["KVCS_DECISION_BASE_URL"])
    rows = []
    cache = {}
    started = datetime.now(UTC).isoformat()
    for base, req in zip(first["decisions"], requests, strict=True):
        body = rag.canonical(req)
        if body not in cache:
            raw, meta = rag.generate(endpoint, body)
            cache[body] = (raw, meta, base["arm"])
            mode = "live"
        else:
            raw, meta, _ = cache[body]
            mode = "identical-replay"
        rows.append(
            {
                **{k: base[k] for k in ("task", "arm", "horizon", "context")},
                "request_sha256": rag.sha(body),
                "response_sha256": rag.sha(raw.encode()),
                "original_request_sha256": base["request_sha256"],
                "mode": mode,
                "origin_arm": cache[body][2],
                **meta,
                **rag.evaluate(
                    raw, base["context"], base["task"], base["horizon"], cards, data["gold"]
                ),
            }
        )
    return {
        "replicate": "schema-only",
        "freeze": first["freeze"],
        "repair_freeze_sha256": rag.digest(LOCK),
        "repair_frozen_utc": lock["frozen_utc"],
        "started_utc": started,
        "finished_utc": datetime.now(UTC).isoformat(),
        "answer_model": first["answer_model"],
        "answer_alias": first["answer_alias"],
        "answer_runtime": first["answer_runtime"],
        "paired_tasks": len(data["questions"]),
        "model_calls": len(cache),
        "identical_replays": len(rows) - len(cache),
        "embedding_calls": 0,
        "retrieval": "Ordered contexts pinned by original_report_sha256 in repair-freeze.json",
        "summary": rag.summaries(rows),
        "decisions": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "check-freeze", "run"))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.command == "freeze":
        if LOCK.exists():
            raise FileExistsError("Repair already frozen")
        rag.write(LOCK, {"frozen_utc": datetime.now(UTC).isoformat(), "manifest": pin()})
    if args.command == "run":
        if args.output.exists():
            raise FileExistsError("Use a new output path for replication")
        report = run()
        rag.write(args.output, report)
        print({k: report[k] for k in ("paired_tasks", "model_calls", "identical_replays")})
    else:
        print(verify()["manifest"]["request_manifest_sha256"])
