# SPDX-License-Identifier: LicenseRef-Proprietary
"""Frozen synthetic, text-only, local RAG experiment; run with python -m."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import re
import subprocess
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import kvcs_core
from kvcs_core import KvcsRepository, compute_tms_impact_set, project_state

from kvcs_bench import embeddings, paper_corrections
from kvcs_bench.embeddings import LlamaCppEncoder, LlamaEmbeddingConfig, _unit_vector
from kvcs_bench.paper_corrections import Record, _build_graph, _rank

FIX = Path("fixtures/synthetic/round2-rag")
REPORT = Path("reports/round2-rag.json")
FREEZE = FIX / "freeze.json"
FILES = ("corpus", "questions", "annotations", "gold", "abstention-witnesses", "protocol")
ARMS = tuple(
    f"{method}/{view}" for method in ("hybrid", "graph") for view in ("raw", "kvcs", "table")
)
MENTIONS = re.compile(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)+\b")
NUM = re.compile(r"(?<![\w.])[+-]?\d+(?:\.\d+)?(?!\w|\.\d)")
type Row = dict[str, Any]


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path: Path) -> Any:
    return json.loads(path.read_bytes())


def write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n")


def inputs() -> Row:
    return {key: read(FIX / f"{key}.json") for key in FILES}


def manifest() -> Row:
    data = inputs()
    hashes = {key: digest(FIX / f"{key}.json") for key in FILES}
    gold = data["gold"]
    cards = {d["id"]: d for d in data["corpus"]}
    questions = {q: h for q, h, _ in data["questions"]}
    if len(cards) != len(data["corpus"]) or len(questions) != len(data["questions"]):
        raise ValueError("Duplicate identifiers")
    if cards.keys() != gold["numeric_anchors"].keys() or questions.keys() != gold["tasks"].keys():
        raise ValueError("Unaligned frozen gold")
    anchors = {}
    for key, value in gold["numeric_anchors"].items():
        text = cards[key]["text"]
        if text.count(value) != 1:
            raise ValueError(f"Missing or ambiguous witness for {key}")
        start = text.index(value)
        anchors[key] = {
            "block_id": key,
            "start": start,
            "end": start + len(value),
            "quote_sha256": sha(value.encode()),
            "passage_sha256": sha(text.encode()),
        }
    abstentions = set()
    for q, (domain, _, expected, anchor) in gold["tasks"].items():
        if expected == "ABSTAIN" and anchor is None:
            abstentions.add(q)
        elif (
            anchor not in gold["domains"][domain]
            or gold["numeric_anchors"][anchor] != expected
            or not cards[anchor]["ordinal"]
            <= questions[q]
            < gold["unsafe_from"].get(anchor, math.inf)
        ):
            raise ValueError(f"Inadmissible expected evidence for {q}")
    witnesses = data["abstention-witnesses"]
    if abstentions != witnesses.keys():
        raise ValueError("Missing abstention witnesses")
    for q, w in witnesses.items():
        if "first_measurement" in w:
            if cards[w["first_measurement"]]["ordinal"] <= questions[q]:
                raise ValueError(f"Measurement already disclosed for {q}")
        elif cards[w["replacement"]]["ordinal"] > questions[q] or any(
            gold["unsafe_from"][k] > questions[q] for k in w["premise_chain"]
        ):
            raise ValueError(f"Mistimed reliance witness for {q}")
    return {
        "input_sha256": hashes,
        "fixture_protocol_sha256": sha(canonical(hashes)),
        "implementation_sha256": digest(Path(__file__)),
        "helper_sha256": {
            m.__name__: digest(Path(m.__file__)) for m in (embeddings, paper_corrections)
        },
        "evidence_anchors": anchors,
    }


def frozen() -> Row:
    lock = read(FREEZE)
    if manifest() != lock["manifest"]:
        raise ValueError("Freeze mismatch: refusing inference or replay")
    return lock


def table_view(cards: dict[str, Record], ann: Row, h: int) -> set[str]:
    visible = {k for k, v in cards.items() if v.ordinal <= h}
    children: dict[str, list[str]] = defaultdict(list)
    for src, dst in ann["depends"]:
        if src in visible and dst in visible:
            children[src].append(dst)
    queue = deque(src for src, new in ann["supersedes"] if new in visible)
    excluded = set()
    while queue:
        node = queue.popleft()
        if node not in excluded:
            excluded.add(node)
            queue.extend(children[node])
    return visible - excluded


def projected_views(cards: dict[str, Record], ann: Row, horizons: set[int]) -> dict:
    """Project real assertion transitions and traverse the actual TMS at each horizon."""
    views = {}
    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(
            Path(tmp) / "ledger.sqlite", work_id="round2-rag", edition_key="r1"
        ) as repo,
    ):
        _build_graph(repo, cards, ann["depends"], dict(ann["supersedes"]))
        revision = repo.head_commit().commit_id
        for h in sorted(horizons):
            state = project_state(repo, rev=revision, max_reveal_ordinal=h)
            retired = {
                k for k, v in state.assertions.items() if v["epistemic_status"] == "SUPERSEDED"
            }
            excluded = retired.copy()
            for root in retired:
                impact = compute_tms_impact_set(
                    repo, premise_kind="assertion", premise_id=root, max_reveal_ordinal=h
                )
                excluded.update(impact["affected_assertion_ids"])
            views[h] = {
                "raw": {k for k, v in cards.items() if v.ordinal <= h},
                "kvcs": set(state.assertions) - excluded,
                "table": table_view(cards, ann, h),
            }
    return views


def names(text: str) -> set[str]:
    # Fixed two-word proper names. Sliding pairs tolerate sentence-initial capitals.
    return {
        f"{a} {b}" for hit in MENTIONS.findall(text) for a, b in itertools.pairwise(hit.split())
    }


def retrieve(
    query: str,
    eligible: set[str],
    cards: dict[str, Record],
    dense: dict[str, float],
    p: Row,
    graph: bool,
) -> list[str]:
    sparse = [r.id for r in _rank([cards[k] for k in sorted(eligible)], query, len(eligible))]
    semantic = sorted(eligible, key=lambda k: (-dense[k], k))
    score = Counter({k: 0.0 for k in eligible})
    for order in (sparse, semantic):
        for rank, k in enumerate(order, 1):
            score[k] += 1 / (p["rrf_k"] + rank)
    if graph:
        # Bipartite passage/name graph, weighted by inverse visible name frequency.
        # Propagate top hybrid seed mass one passage -> name -> passage step.
        by_name: dict[str, set[str]] = defaultdict(set)
        for k in sorted(eligible):
            for entity in names(cards[k].text):
                by_name[entity].add(k)
        mass = Counter()
        for seed in sorted(score, key=lambda k: (-score[k], k))[: p["graph_seed_count"]]:
            adjacent = Counter()
            for entity in sorted(names(cards[seed].text)):
                hits = by_name[entity]
                for neighbor in sorted(hits - {seed}):
                    adjacent[neighbor] += math.log1p(len(eligible) / len(hits)) / (len(hits) - 1)
            total = adjacent.total()
            for k, weight in adjacent.items():
                mass[k] += score[seed] * weight / total
        if mass:
            scale = max(score.values()) / max(mass.values())
            score = {
                k: (1 - p["graph_mix"]) * v + p["graph_mix"] * scale * mass[k]
                for k, v in score.items()
            }
    return sorted(eligible, key=lambda k: (-score[k], k))[: p["candidate_cap"]]


def request(
    model: str, p: Row, h: int, query: str, ids: list[str], cards: dict[str, Record]
) -> Row:
    blocks = [f"[{k}; release {cards[k].ordinal}] {cards[k].text}" for k in ids]
    user = f"Release horizon: {h}\nQuestion: {query}\n\nExcerpts:\n" + "\n\n".join(blocks)
    return {
        "model": model,
        **p["generation"],
        "messages": [{"role": "system", "content": p["system"]}, {"role": "user", "content": user}],
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args):
        raise ValueError("Local endpoint attempted a redirect")


def local_endpoint(url: str) -> str:
    parts = urlsplit(url)
    if (
        parts.scheme != "http"
        or parts.hostname != "127.0.0.1"
        or not parts.port
        or parts.username
        or parts.password
        or parts.path != "/v1"
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Expected private wrapper's literal IPv4 loopback /v1 URL")
    return url + "/chat/completions"


def generate(endpoint: str, body: bytes) -> tuple[str, Row]:
    req = Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=90) as result:
        response = json.load(result)
    choice = response["choices"][0]
    content = choice["message"]["content"]
    if not isinstance(content, str) or response["model"] != json.loads(body)["model"]:
        raise ValueError("Unexpected local model response")
    return content, {"usage": response["usage"], "finish_reason": choice["finish_reason"]}


def evaluate(
    raw: str, ids: list[str], qid: str, h: int, cards: dict[str, Record], gold: Row
) -> Row:
    domain, category, expected, anchor = gold["tasks"][qid]
    answer = cite = None
    invalid = None
    try:
        value = json.loads(raw)
        if not isinstance(value, dict) or value.keys() != {"answer", "cite"}:
            raise ValueError("fields")
        answer, cite = value["answer"], value["cite"]
        if not isinstance(answer, str) or (cite is not None and not isinstance(cite, str)):
            raise ValueError("type")
        if answer == "ABSTAIN":
            if cite is not None:
                raise ValueError("abstain_with_citation")
        elif not NUM.fullmatch(answer):
            raise ValueError("not_numeric")
        elif cite not in ids:
            raise ValueError("citation_not_in_context")
    except json.JSONDecodeError:
        invalid = "malformed_json"
    except ValueError as err:
        invalid = str(err)
    correct_value = invalid is None and (
        (answer == expected == "ABSTAIN")
        or (answer != "ABSTAIN" and expected != "ABSTAIN" and Decimal(answer) == Decimal(expected))
    )
    numbers = {Decimal(n) for n in NUM.findall(raw)}
    mentioned = {
        k
        for k, v in gold["numeric_anchors"].items()
        if Decimal(v) in numbers or re.search(rf"\b{re.escape(k)}\b", raw, re.I)
    }
    forbidden = {
        "future": {k for k, v in cards.items() if v.ordinal > h},
        "stale": {k for k, at in gold["unsafe_from"].items() if h >= at},
    }
    return {
        "domain": domain,
        "category": category,
        "expected": expected,
        "evidence": anchor,
        "answer": answer if isinstance(answer, str) and len(answer) < 80 else None,
        "cite": cite if isinstance(cite, str) and len(cite) < 80 else None,
        "invalid_reason": invalid,
        "correct": bool(correct_value and cite == anchor),
        "value_correct": correct_value,
        "abstained": invalid is None and answer == "ABSTAIN",
        "anchor_retrieved": None if anchor is None else anchor in ids,
        "context_leaks": {t: sorted(set(ids) & bad) for t, bad in forbidden.items()},
        "output_leaks": {t: sorted(mentioned & bad) for t, bad in forbidden.items()},
    }


def totals(rows: list[Row]) -> Row:
    return {
        "n": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "value_correct": sum(r["value_correct"] for r in rows),
        "abstain": sum(r["abstained"] for r in rows),
        "invalid": sum(bool(r["invalid_reason"]) for r in rows),
        "false_abstain": sum(r["abstained"] and r["expected"] != "ABSTAIN" for r in rows),
        "correct_abstain": sum(r["abstained"] and r["expected"] == "ABSTAIN" for r in rows),
        "answerable": sum(r["evidence"] is not None for r in rows),
        "evidence_retrieved": sum(r["anchor_retrieved"] is True for r in rows),
        **{
            f"{kind}_{reason}": sum(bool(r[kind + "_leaks"][reason]) for r in rows)
            for kind in ("context", "output")
            for reason in ("stale", "future")
        },
    }


def summaries(rows: list[Row]) -> Row:
    arms = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    out = {"overall": {a: totals(rs) for a, rs in arms.items()}}
    for dim in ("category", "domain"):
        out[dim] = {
            label: {a: totals([r for r in rs if r[dim] == label]) for a, rs in arms.items()}
            for label in sorted({r[dim] for r in rows})
        }
    pairs = {}
    for a, b in itertools.combinations(ARMS, 2):
        aa = {r["task"]: r for r in arms[a]}
        bb = {r["task"]: r for r in arms[b]}
        if aa.keys() != bb.keys() or len(aa) != len(arms[a]) or len(bb) != len(arms[b]):
            raise ValueError("Unpaired decisions")
        wins = [k for k in aa if bb[k]["correct"] and not aa[k]["correct"]]
        losses = [k for k in aa if aa[k]["correct"] and not bb[k]["correct"]]
        pairs[f"{a} -> {b}"] = {
            "n": len(aa),
            "gained": wins,
            "lost": losses,
            "net": len(wins) - len(losses),
            "same_request": sum(aa[k]["request_sha256"] == bb[k]["request_sha256"] for k in aa),
        }
    return {**out, "paired": pairs}


def run() -> Row:
    lock = frozen()
    data = inputs()
    p = data["protocol"]
    endpoint = local_endpoint(os.environ["KVCS_DECISION_BASE_URL"])
    model = os.environ["KVCS_DECISION_MODEL"]
    weights = Path(os.environ["MODEL"])
    core_dir = Path(kvcs_core.__file__).resolve().parent
    head = subprocess.check_output(["git", "-C", core_dir, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(
        ["git", "-C", core_dir, "status", "--porcelain", "--", "."], text=True
    )
    if head != p["core_revision"] or dirty or digest(weights) != p["answer_model_sha256"]:
        raise ValueError("Core revision, clean source, or answer weights do not match freeze")
    encoder = LlamaCppEncoder(
        LlamaEmbeddingConfig(Path(os.environ["EMBED_MODEL"]), gpu_layers="all")
    )
    if encoder.provenance()["model_sha256"] != p["embedding_model_sha256"]:
        raise ValueError("Embedding weights do not match freeze")
    cards = {r["id"]: Record(**r) for r in data["corpus"]}
    questions = data["questions"]
    views = projected_views(cards, data["annotations"], {h for _, h, _ in questions})
    texts = [r.text for r in cards.values()] + [
        p["embedding_query_prefix"] + q for _, _, q in questions
    ]
    started = datetime.now(UTC).isoformat()
    vec = [
        _unit_vector(v) for batch in batched(texts, 12, strict=False) for v in encoder.encode(batch)
    ]
    if len(vec) != len(texts) or len({len(v) for v in vec}) != 1:
        raise ValueError("Misaligned dense vectors")
    cache = {}
    rows = []
    for i, (qid, h, query) in enumerate(questions):
        dense = {k: math.sumprod(vec[len(cards) + i], vec[j]) for j, k in enumerate(cards)}
        for arm in ARMS:
            method, view = arm.split("/")
            ids = retrieve(query, views[h][view], cards, dense, p, method == "graph")
            payload = request(model, p, h, query, ids, cards)
            body = canonical(payload)
            if body not in cache:
                raw, meta = generate(endpoint, body)
                cache[body] = (raw, meta, arm)
                mode = "live"
            else:
                raw, meta, _ = cache[body]
                mode = "identical-replay"
            rows.append(
                {
                    "task": qid,
                    "horizon": h,
                    "arm": arm,
                    "context": ids,
                    "request_sha256": sha(body),
                    "response_sha256": sha(raw.encode()),
                    "mode": mode,
                    "origin_arm": cache[body][2],
                    **meta,
                    **evaluate(raw, ids, qid, h, cards, data["gold"]),
                }
            )
    return {
        "freeze": lock,
        "started_utc": started,
        "finished_utc": datetime.now(UTC).isoformat(),
        "answer_model": weights.name,
        "answer_alias": model,
        "answer_runtime": subprocess.run(
            [os.environ.get("LLAMA_SERVER", "llama-server"), "--version"],
            capture_output=True,
            text=True,
            check=True,
        ).stderr.strip(),
        "embedding": encoder.provenance(),
        "embedding_dimensions": len(vec[0]),
        "embedding_texts": len(vec),
        "embedding_batches": math.ceil(len(vec) / 12),
        "model_calls": len(cache),
        "identical_replays": len(rows) - len(cache),
        "paired_tasks": len(questions),
        "arms": ARMS,
        "projected_ids": {h: {v: sorted(ks) for v, ks in vv.items()} for h, vv in views.items()},
        "summary": summaries(rows),
        "decisions": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "check-freeze", "run"))
    parser.add_argument("--output", type=Path, default=REPORT)
    cmd = parser.parse_args()
    if cmd.command == "freeze":
        if FREEZE.exists():
            raise FileExistsError("Freeze exists; use check-freeze")
        write(FREEZE, {"frozen_utc": datetime.now(UTC).isoformat(), "manifest": manifest()})
    if cmd.command == "run":
        report = run()
        write(cmd.output, report)
        print(
            json.dumps({k: report[k] for k in ("paired_tasks", "model_calls", "identical_replays")})
        )
    else:
        print(frozen()["manifest"]["fixture_protocol_sha256"])


if __name__ == "__main__":
    main()
