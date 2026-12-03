"""Offline, frozen cross-paper synthesis experiment. Run as a module from the repo root."""

import argparse
import csv
import hashlib
import http.client
import json
import math
import os
import platform
import re
import shutil
import socket
import subprocess
import time
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path("fixtures/synthetic/round2-global")
EVIDENCE_K = 6
EVIDENCE_TOKEN_CAP = 384
STOP = set(
    re.findall(
        r"\w+",
        """a an the of and as at on by to in was were are which with when
                while did than from between it its this that across each their same had after both
                for these name distinct repeatedly actual precisely trials program""",
    )
)
SYSTEM = (
    "Synthesize recurring findings across independent research briefs. Only use passages from "
    "papers published on or before the stated cutoff. A finding must be supported by TWO "
    "different papers reporting the same specific result. List each distinct recurring finding "
    "once, in your own short words. Cite the two exact passage IDs for each finding. Do not "
    "combine different mechanisms, cite unrelated passages, or include single-paper findings. "
    'Return a JSON object with an "items" array; each item has a short "finding" string and an '
    '"anchors" array of two passage ID strings. An empty array is valid.'
)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["finding", "anchors"],
                "properties": {
                    "finding": {"type": "string"},
                    "anchors": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 2,
                        "items": {"type": "string"},
                    },
                },
            },
        }
    },
}
SETTINGS = {
    "temperature": 0,
    "seed": 71,
    "max_tokens": 240,
    "response_format": {"type": "json_schema", "json_schema": {"name": "items", "schema": SCHEMA}},
}


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def filehash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_inputs(root):
    with (root / "briefs.csv").open(newline="") as stream:
        briefs = list(csv.DictReader(stream))
    return (
        briefs,
        json.loads((root / "questions.json").read_text()),
        json.loads((root / "gold.json").read_text()),
    )


def terms(text):
    words = re.findall(r"[a-z]+", text.lower())
    return Counter(w.removesuffix("s") if len(w) > 4 else w for w in words if w not in STOP)


def select(pool, question, method):
    """BM25 on text; alternative greedily covers disjoint cross-paper similarity edges."""
    if len(pool) < EVIDENCE_K:
        raise ValueError("Insufficient candidates for equal passage budgets")
    counts = [terms(r["text"]) for r in pool]
    lengths = [c.total() for c in counts]
    avg = sum(lengths) / len(pool)
    df = Counter(t for c in counts for t in c)
    idf = {t: math.log1p((len(pool) - n + 0.5) / (n + 0.5)) for t, n in df.items()}
    q = terms(question)
    bm = [
        sum(idf[t] * c[t] * 2.2 / (c[t] + 1.2 * (0.25 + 0.75 * n / avg)) for t in q & c)
        for c, n in zip(counts, lengths, strict=True)
    ]
    if method == "lexical":
        ranked = sorted(range(len(pool)), key=lambda i: (-bm[i], pool[i]["anchor"]))
        return [pool[i] for i in ranked[:EVIDENCE_K]]
    if method != "paired":
        raise ValueError(method)

    vectors = [{t: (1 + math.log(n)) * idf[t] for t, n in c.items()} for c in counts]
    norms = [math.sqrt(sum(w * w for w in v.values())) for v in vectors]
    similarity = {
        (i, j): sum(v[t] * u[t] for t in sorted(v.keys() & u.keys())) / (norms[i] * norms[j])
        for i, v in enumerate(vectors)
        for j, u in enumerate(vectors)
    }
    edges = [
        (i, j) for i in range(len(pool)) for j in range(i) if pool[i]["paper"] != pool[j]["paper"]
    ]
    chosen = []
    top = max(bm) or 1
    while len(chosen) < EVIDENCE_K:

        def priority(pair):
            i, j = pair
            overlap = max((similarity[x, y] for x in pair for y in chosen), default=0)
            merit = similarity[i, j] + 0.25 * (bm[i] + bm[j]) / (2 * top) - 0.4 * overlap
            return (-merit, *sorted(pool[x]["anchor"] for x in pair))

        possible = [edge for edge in edges if all(x not in chosen for x in edge)]
        chosen.extend(min(possible, key=priority))
    return [pool[i] for i in chosen]


def trials(briefs, questions):
    # Gold, tags and scoring patterns are deliberately not arguments to this stage.
    for domain, question in questions["questions"].items():
        for category, cutoff in questions["horizons"].items():
            for method in ("lexical", "paired"):
                for visibility in ("blind", "dated"):
                    pool = [
                        r
                        for r in briefs
                        if r["program"] == domain
                        and (visibility == "blind" or r["published"] <= cutoff)
                    ]
                    picks = sorted(select(pool, question, method), key=lambda r: r["anchor"])
                    evidence = "\n".join(
                        f"[{r['anchor']}] {r['title']} ({r['published']}): {r['text']}"
                        for r in picks
                    )
                    messages = [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": f"Cutoff: {cutoff}\n{question}\n\n{evidence}"},
                    ]
                    yield {
                        "key": f"{domain}/{category}/{method}/{visibility}",
                        "program": domain,
                        "category": category,
                        "cutoff": cutoff,
                        "method": method,
                        "visibility": visibility,
                        "anchors": [r["anchor"] for r in picks],
                        "prompt_sha256": digest(messages),
                        "messages": messages,
                        "evidence": evidence,
                    }


def frozen(root, briefs, rows):
    return {
        "sha256": {f: filehash(root / f) for f in ("briefs.csv", "questions.json", "gold.json")},
        "runner_sha256": filehash(Path(__file__)),
        "settings": SETTINGS,
        "evidence_passages": EVIDENCE_K,
        "evidence_tokens_max": EVIDENCE_TOKEN_CAP,
        "prompts": {row["key"]: row["prompt_sha256"] for row in rows},
        "quote_sha256": {
            r["anchor"]: hashlib.sha256(r["text"].encode()).hexdigest() for r in briefs
        },
    }


def score(row, answer, briefs, gold):
    domain = gold[row["program"]]
    expected = set(domain[row["category"]])
    themes = domain["themes"]
    shown = set(row["anchors"])
    future = {b["anchor"] for b in briefs if b["published"] > row["cutoff"]}
    available = sorted(t for t in expected if set(themes[t]["anchors"]) <= shown)
    result = {
        "queries": 1,
        "gold_items": len(expected),
        "available": len(available),
        "covered": 0,
        "items": 0,
        "unsupported": 0,
        "invalid": 0,
        "duplicates": 0,
        "future_shown": len(shown & future),
        "future_exposure_queries": int(bool(shown & future)),
        "future_cited_items": 0,
        "future_citation_queries": 0,
        "future_theme_items": 0,
        "exact_sets": 0,
    }
    details = {"available": available, "covered": [], "judgments": []}
    try:
        payload = json.loads(answer["content"])
        if (
            answer["finish_reason"] != "stop"
            or not isinstance(payload, dict)
            or set(payload) != {"items"}
            or not isinstance(payload["items"], list)
            or any(
                not isinstance(i, dict)
                or set(i) != {"finding", "anchors"}
                or not isinstance(i["finding"], str)
                or not i["finding"].strip()
                or not isinstance(i["anchors"], list)
                or len(i["anchors"]) != 2
                or not all(isinstance(a, str) for a in i["anchors"])
                for i in payload["items"]
            )
        ):
            raise ValueError("invalid response")
    except ValueError, TypeError:
        result["invalid"] = 1
        return result, details
    covered = set()
    for item in payload["items"]:
        anchors = set(item["anchors"])
        matches = [
            t
            for t, spec in themes.items()
            if all(re.search(p, item["finding"], re.I) for p in spec["all"])
        ]
        tag = matches[0] if len(matches) == 1 else None
        supported = tag in expected and anchors == set(themes[tag]["anchors"]) and anchors <= shown
        result["items"] += 1
        result["future_cited_items"] += int(bool(anchors & future))
        result["future_theme_items"] += int(bool(set(matches) - expected))
        if supported:
            result["duplicates"] += int(tag in covered)
            covered.add(tag)
        else:
            result["unsupported"] += 1
        details["judgments"].append({"tag_matches": matches, "supported": supported})
    result["covered"] = len(covered)
    result["exact_sets"] = int(
        covered == expected and not result["unsupported"] and not result["duplicates"]
    )
    result["future_citation_queries"] = int(result["future_cited_items"] > 0)
    details["covered"] = sorted(covered)
    return result, details


def summarize(rows):
    buckets = {}
    for row in rows:
        arm = f"{row['method']}/{row['visibility']}"
        for group in ("all", "horizon:" + row["category"], "program:" + row["program"]):
            buckets.setdefault(arm, {}).setdefault(group, Counter()).update(row["counts"])
    return buckets


def request(port, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        conn.request(
            "GET" if body is None else "POST",
            path,
            body=None if body is None else dump(body),
            headers={"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Local server: {path} HTTP {response.status}")
        return json.loads(response.read())
    finally:
        conn.close()


@contextmanager
def cpu_server(model, threads):
    if os.environ.get("DECISION_GPU_LAYERS") != "0":
        raise ValueError("Set DECISION_GPU_LAYERS=0 for this CPU-only experiment")
    binary = shutil.which(os.environ.get("LLAMA_SERVER", "llama-server"))
    if not binary or not model.is_file() or threads < 1:
        raise ValueError("Readable GGUF, local llama-server and positive thread count required")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = [
        "--offline",
        "--device",
        "none",
        "--gpu-layers",
        "0",
        "--no-kv-offload",
        "--no-op-offload",
        "--reasoning",
        "off",
        "--ctx-size",
        "1536",
        "--parallel",
        "1",
        "--threads",
        str(threads),
        "--threads-batch",
        str(threads),
    ]
    version = subprocess.check_output([binary, "--version"], stderr=subprocess.STDOUT, text=True)
    config = {
        "model": model.name,
        "model_sha256": filehash(model),
        "server": version.strip(),
        "server_flags": settings,
        "machine": platform.machine(),
        "decoding": SETTINGS,
    }
    cmd = [
        binary,
        *settings,
        "--model",
        str(model),
        "--alias",
        model.stem,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-disable",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            deadline = time.monotonic() + 90
            while True:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("CPU-only server failed to start")
                try:
                    if any(x["id"] == model.stem for x in request(port, "/v1/models")["data"]):
                        break
                except OSError, RuntimeError:
                    pass
                time.sleep(0.15)
            yield port, config
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def run(root, model, threads, output):
    briefs, questions, gold = load_inputs(root)
    rows = list(trials(briefs, questions))
    protocol = json.loads((root / "freeze.json").read_text())
    if frozen(root, briefs, rows) != protocol["manifest"]:
        raise ValueError("Frozen gold, sources, prompts, code or configuration drifted; aborting")
    now = datetime.now(UTC).isoformat()
    cache, observed = {}, []
    with cpu_server(model, threads) as (port, config):
        for row in rows:
            messages, evidence = row.pop("messages"), row.pop("evidence")
            h = row["prompt_sha256"]
            if h not in cache:
                n = len(
                    request(port, "/tokenize", {"content": evidence, "add_special": False})[
                        "tokens"
                    ]
                )
                if n > EVIDENCE_TOKEN_CAP:
                    raise ValueError("Evidence exceeds frozen token limit")
                data = request(
                    port,
                    "/v1/chat/completions",
                    {**SETTINGS, "model": model.stem, "messages": messages},
                )
                if data.get("model") != model.stem:
                    raise RuntimeError("Local server returned the wrong model")
                (choice,) = data["choices"]
                cache[h] = {
                    "content": choice["message"]["content"],
                    "finish_reason": choice["finish_reason"],
                    "usage": data["usage"],
                    "evidence_tokens": n,
                    "first_generated_for": row["key"],
                }
            reply = cache[h]
            counts, details = score(row, reply, briefs, gold)
            observed.append({**row, "reply": reply, "counts": counts, "details": details})
    report = {
        "freeze_sha256": filehash(root / "freeze.json"),
        "started_utc": now,
        "completed_utc": datetime.now(UTC).isoformat(),
        "model_config": config,
        "unique_generations": len(cache),
        "summary": summarize(observed),
        "rows": observed,
    }
    output.write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify", "run"))
    parser.add_argument("--fixture", type=Path, default=ROOT)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--output", type=Path, default=Path("reports/round2-global.json"))
    args = parser.parse_args()
    if args.action == "run":
        if args.model is None:
            parser.error("run requires --model")
        run(args.fixture, args.model, args.threads, args.output)
        return
    briefs, questions, _ = load_inputs(args.fixture)
    manifest = frozen(args.fixture, briefs, trials(briefs, questions))
    path = args.fixture / "freeze.json"
    if args.action == "freeze":
        with path.open("x") as stream:
            json.dump(
                {"frozen_utc": datetime.now(UTC).isoformat(), "manifest": manifest},
                stream,
                indent=2,
            )
            stream.write("\n")
    elif json.loads(path.read_text())["manifest"] != manifest:
        raise ValueError("Freeze mismatch")
    print(f"freeze_sha256={filehash(path)}")


if __name__ == "__main__":
    main()
