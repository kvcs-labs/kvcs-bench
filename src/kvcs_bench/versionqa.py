# SPDX-License-Identifier: Apache-2.0
"""Offline VersionQA snapshot routing, not end-to-end question answering."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

PROTOCOL = "versionqa-explicit-routing-v1"
QUESTION_TYPE = "Change Retrieval (e)"
KS = (1, 5, 10)
PINS = {
    "software": {
        "chunks.parquet": "55bbd0bf6b7718188535b1b95c3cd59f50db9d5c38141e779442b9dc4daba0b8",
        "evaluation_set.csv": "cf7b4907681d22abbfb7e6807e7d72e6d118ee1a55ccc21974284617218c0841",
    },
    "legal": {
        "chunks.parquet": "b058fa60dfac991c7c7ee9056f841f6f85ee6d1e4e8717856cef7e4544fc2a92",
        "evaluation_set.csv": "b485657f396b5082eaf892018daa3b55011a120ca18a70c591c420453d7fea15",
    },
}
PROJECTS = {"numpy": "numpy", "pandas": "pandas_whatsnew", "scipy": "scipy"}
ACTS = {
    "data_protection_act_2018": r"data protection act 2018",
    "equality_act_2010": r"equality act 2010",
    "finance_act_2003": r"finance act 2003",
    "income_tax_earnings_pensions_act_2003": r"income tax \(earnings and pensions\) act 2003",
    "localism_act_2011": r"localism act 2011",
}
TOKEN = re.compile(r"[a-z0-9]+")
SEMVER = re.compile(r"(?<![\w.])v?(\d+\.\d+\.\d+)(?!\w|\.\d|-[a-z\d])", re.I)
ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
PART = re.compile(r"\bpart\s+(\d+[a-z]*)\b")
SCHEDULE = re.compile(r"\bschedule\s+(\d+[a-z]*)\b")
SECURITY = re.compile(
    r"\b(?:cve|security|exploit\w*|vulnerab\w*|bypass\w*|injection|overflow)\b", re.I
)
PARQUET_READER = """
import json
import sys
import pyarrow.parquet as pq

columns = ['chunk_id', 'doc_type', 'category', 'document', 'version_raw',
           'chunk_index', 'text', 'file_path']
for batch in pq.ParquetFile(sys.argv[1]).iter_batches(batch_size=512, columns=columns):
    for row in batch.to_pylist():
        print(json.dumps(row))
"""
type SnapshotKey = tuple[str, str]  # document lineage, normalized release or snapshot date


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    version_raw: str
    index: int
    text: str
    path: str


@dataclass(frozen=True)
class Snapshot:
    key: SnapshotKey
    chunk_ids: tuple[str, ...]
    content_sha256: str
    anchor_chars: int
    anchor_sha256: str
    start: str | None = None
    end: str | None = None


@dataclass(frozen=True)
class Question:
    row: int
    kind: str
    text: str


@dataclass(frozen=True)
class Route:
    doc_id: str
    labels: tuple[str, ...]
    group: str


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canonical(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def doc_id(kind: str, category: str, document: str) -> str:
    return f"{kind}/{category}/{document}"


def read_chunks(python: Path, path: Path) -> Iterator[Chunk]:
    """Use the already provisioned reader without installing PyArrow in the bench env."""
    with subprocess.Popen(
        (str(python), "-I", "-B", "-c", PARQUET_READER, str(path)),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    ) as reader:
        assert reader.stdout is not None
        with reader.stdout:
            for line in reader.stdout:
                row = json.loads(line)
                yield Chunk(
                    row["chunk_id"],
                    doc_id(row["doc_type"], row["category"], row["document"]),
                    row["version_raw"],
                    row["chunk_index"],
                    row["text"],
                    row["file_path"],
                )
        if reader.wait() != 0:
            raise RuntimeError("local Parquet reader failed; check the interpreter and PyArrow")


def read_questions(path: Path) -> list[Question]:
    """Read question/type only; never use the official answer column."""
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        names = {name.lower(): name for name in reader.fieldnames or ()}
        return [
            Question(i, row[names["type"]], row[names["question"]])
            for i, row in enumerate(reader, 1)
        ]


def catalog(subset: str, chunks: list[Chunk]) -> dict[SnapshotKey, Snapshot]:
    """Collapse Parquet chunks to snapshots and materialize legal half-open intervals."""
    grouped: dict[SnapshotKey, list[Chunk]] = defaultdict(list)
    seen_chunks: set[str] = set()
    for chunk in chunks:
        if chunk.chunk_id in seen_chunks:
            raise ValueError("duplicate chunk ID")
        seen_chunks.add(chunk.chunk_id)
        grouped[chunk.doc_id, chunk.version_raw].append(chunk)

    discovered: dict[str, dict[str, list[Chunk]]] = defaultdict(dict)
    software_lineages = {doc_id("changelog", c, doc) for c, doc in PROJECTS.items()}
    for (lineage, raw), rows in grouped.items():
        rows.sort(key=lambda c: c.index)
        if (
            rows[0].index != 0
            or len({c.index for c in rows}) != len(rows)
            or len({c.path for c in rows}) != 1
        ):
            raise ValueError("ambiguous snapshot provenance")
        version = raw
        if subset == "legal":
            if date.fromisoformat(raw).isoformat() != raw:
                raise ValueError("noncanonical ISO snapshot label")
        elif lineage in software_lineages:
            matches = {
                label
                for label in SEMVER.findall(rows[0].text[:250])
                if label == raw or label.replace(".", "") == raw
            }
            if len(matches) != 1:
                raise ValueError("ambiguous changelog release label")
            version = matches.pop()
        if version in discovered[lineage]:
            raise ValueError("duplicate normalized snapshot label")
        discovered[lineage][version] = rows

    result = {}
    for lineage, versions in sorted(discovered.items()):
        labels = sorted(versions)
        for i, label in enumerate(labels):
            rows = versions[label]
            chunk_hashes = [[chunk.chunk_id, sha(chunk.text.encode())] for chunk in rows]
            key = (lineage, label)
            result[key] = Snapshot(
                key,
                tuple(c.chunk_id for c in rows),
                sha(canonical(chunk_hashes)),
                len(rows[0].text),
                chunk_hashes[0][1],
                label if subset == "legal" else None,
                labels[i + 1] if subset == "legal" and i + 1 < len(labels) else None,
            )
    return result


def route_request(subset: str, question: Question) -> tuple[Route | None, str]:
    """Parse explicit request fields, not target chunk IDs or upstream answers."""
    if question.kind != QUESTION_TYPE:
        return None, "other_official_category"
    text = question.text.lower()
    if subset == "software":
        groups = [group for group in PROJECTS if re.search(rf"\b{group}\b", text)]
        if len(groups) != 1:
            return None, "outside_software_scope"
        if SECURITY.search(text):
            return None, "security_topic_excluded"
        versions = tuple(SEMVER.findall(text))
        if len(versions) != 1:
            return None, "not_one_release"
        group = groups[0]
        return Route(doc_id("changelog", group, PROJECTS[group]), versions, group), ""

    groups = [act for act, pattern in ACTS.items() if re.search(rf"\b{pattern}\b", text)]
    if len(groups) != 1:
        return None, "not_one_named_act"
    parts = set(PART.findall(text))
    schedules = set(SCHEDULE.findall(text))
    if len(parts) != 1 or len(schedules) > 1:
        return None, "not_one_explicit_part"
    dates = tuple(ISO.findall(text))
    if len(dates) != 2 or dates[0] == dates[1]:
        return None, "not_two_distinct_dates"
    act = groups[0]
    part = f"part_{parts.pop().upper()}"
    if schedules:
        part = f"schedule_{schedules.pop().upper()}_{part}"
    document = f"{act}__{part}"
    return Route(doc_id("legal", act, document), dates, act), ""


def curate(
    subset: str, questions: list[Question], snapshots: dict[SnapshotKey, Snapshot]
) -> tuple[dict[str, Any], list[tuple[Question, Route, frozenset[SnapshotKey]]]]:
    """Freeze independently addressable snapshot labels before any ranking or projection."""
    audit = []
    tasks = []
    counts: Counter[str] = Counter()
    seen: set[str] = set()
    for question in questions:
        route, disposition = route_request(subset, question)
        digest = sha(question.text.encode())
        expected = (
            frozenset((route.doc_id, label) for label in route.labels) if route else frozenset()
        )
        if route:
            if not expected <= snapshots.keys():
                disposition = "missing_exact_snapshot"
            elif digest in seen:
                disposition = "duplicate_question"
            else:
                seen.add(digest)
                tasks.append((question, route, expected))
                disposition = "included"
        counts[disposition] += 1
        if question.kind == QUESTION_TYPE:
            audit.append(
                {
                    "row": question.row,
                    "question_sha256": digest,
                    "disposition": disposition,
                    "candidate_snapshots": sorted(expected),
                }
            )

    return {
        "protocol": PROTOCOL,
        "subset": subset,
        "source_sha256": PINS[subset],
        "official_categories": dict(Counter(question.kind for question in questions)),
        "dispositions": dict(counts),
        "snapshot_count": len(snapshots),
        "lineage_count": len({s.key[0] for s in snapshots.values()}),
        "chunk_count": sum(len(s.chunk_ids) for s in snapshots.values()),
        "rows": audit,
    }, tasks


def table_select(
    subset: str, snapshots: Iterable[Snapshot], route: Route
) -> frozenset[SnapshotKey]:
    """Independent table filter over the same archive metadata supplied to KVCS."""
    selected = set()
    for snapshot in snapshots:
        lineage, label = snapshot.key
        if lineage != route.doc_id:
            continue
        if subset == "software":
            if label in route.labels:
                selected.add(snapshot.key)
        else:
            assert snapshot.start is not None
            if any(
                snapshot.start <= value and (snapshot.end is None or value < snapshot.end)
                for value in route.labels
            ):
                selected.add(snapshot.key)
    return frozenset(selected)


def kvcs_select(
    subset: str, snapshots: Iterable[Snapshot], routes: Iterable[Route]
) -> dict[Route, frozenset[SnapshotKey]]:
    """Read native KVCS archive projections; never infer or repair matches from gold."""
    from kvcs_core import GraphOp, KvcsRepository, OpKind, document_version_key, project_state

    with (
        TemporaryDirectory(prefix="versionqa-") as temp,
        KvcsRepository.init(
            Path(temp) / "archive.sqlite", work_id=f"versionqa-{subset}", edition_key=PROTOCOL
        ) as repo,
    ):
        ops = []
        for snapshot in sorted(snapshots, key=lambda s: s.key):
            lineage, label = snapshot.key
            ops.append(
                GraphOp(
                    op_kind=OpKind.REGISTER_DOCUMENT,
                    scope_id="scope:main",
                    target_id=lineage,
                    payload={
                        "doc_id": lineage,
                        "version": label,
                        "effective_from": snapshot.start,
                        "effective_to": snapshot.end,
                        "content_sha256": snapshot.content_sha256,
                    },
                    evidence={
                        "doc_id": lineage,
                        "block_id": snapshot.chunk_ids[0],
                        "char_start": 0,
                        "char_end": snapshot.anchor_chars,
                        "quote_sha256": snapshot.anchor_sha256,
                    },
                )
            )
        if not repo.stage_ops(ops).ok:
            raise RuntimeError("KVCS rejected snapshot metadata")
        revision = repo.commit(message="Register pinned VersionQA archive", reveal_ordinal=1)
        routes = list(dict.fromkeys(routes))

        def state(as_of: str | None = None):
            return project_state(repo, rev=revision.commit_id, max_reveal_ordinal=1, as_of=as_of)

        if subset == "software":
            index = state().document_version_index
            return {
                route: frozenset(
                    (record["doc_id"], record["version"])
                    for label in route.labels
                    if (record := index.get(document_version_key(route.doc_id, label))) is not None
                )
                for route in routes
            }
        dated = {
            value: state(value).documents
            for value in sorted({label for route in routes for label in route.labels})
        }
        return {
            route: frozenset(
                (record["doc_id"], record["version"])
                for label in route.labels
                if (record := dated[label].get(route.doc_id)) is not None
            )
            for route in routes
        }


class BM25:
    """Single set of corpus-wide statistics, with masks applied after scoring."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self.postings: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
        total = 0
        for chunk in chunks:
            terms = TOKEN.findall(chunk.text.lower())
            total += len(terms)
            for term, freq in Counter(terms).items():
                self.postings[term].append((chunk.chunk_id, freq, len(terms)))
        if not total:
            raise ValueError("cannot build BM25 on an empty corpus")
        self.n = len(chunks)
        self.avg_length = total / self.n

    def rank(self, question: str) -> list[str]:
        scores: Counter[str] = Counter()
        for term in sorted(set(TOKEN.findall(question.lower()))):
            postings = self.postings.get(term, ())
            idf = math.log1p((self.n - len(postings) + 0.5) / (len(postings) + 0.5))
            for chunk, freq, length in postings:
                scores[chunk] += (
                    idf * freq * 2.2 / (freq + 1.2 * (0.25 + 0.75 * length / self.avg_length))
                )
        return sorted(scores, key=lambda chunk: (-scores[chunk], chunk))


def score(
    ranked: list[SnapshotKey], expected: frozenset[SnapshotKey], k: int
) -> tuple[int, int, int]:
    """Count complete cases, covered endpoints, and cases with an off-route chunk."""
    found = set(ranked[:k])
    return int(expected <= found), len(expected & found), int(bool(found - expected))


def evaluate(
    subset: str,
    chunks: list[Chunk],
    snapshots: dict[SnapshotKey, Snapshot],
    tasks: list[tuple[Question, Route, frozenset[SnapshotKey]]],
    freeze: dict[str, Any],
) -> dict[str, Any]:
    bm25 = BM25(chunks)
    routes = list(dict.fromkeys(route for _, route, _ in tasks))
    kernel = kvcs_select(subset, snapshots.values(), routes)
    table = {route: table_select(subset, snapshots.values(), route) for route in routes}
    by_chunk = {chunk: key for key, snapshot in snapshots.items() for chunk in snapshot.chunk_ids}
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    rows = []
    for question, route, expected in tasks:
        global_rank = bm25.rank(question.text)
        ids = {
            "bm25": global_rank[: max(KS)],
            "scope_bm25": [c for c in global_rank if by_chunk[c][0] == route.doc_id][: max(KS)],
            "table_bm25": [c for c in global_rank if by_chunk[c] in table[route]][: max(KS)],
            "kvcs_bm25": [c for c in global_rank if by_chunk[c] in kernel[route]][: max(KS)],
        }
        rows.append(
            {
                "row": question.row,
                "group": route.group,
                "expected": sorted(expected),
                "table_selected": sorted(table[route]),
                "kvcs_selected": sorted(kernel[route]),
                "ranked_chunk_ids": ids,
            }
        )
        for group in ("all", route.group):
            count = totals[group]
            count.update(
                {
                    "cases": 1,
                    "endpoints": len(expected),
                    "selection_disagreements": int(kernel[route] != table[route]),
                    "ranking_disagreements": int(ids["kvcs_bm25"] != ids["table_bm25"]),
                    "kvcs_exact": int(kernel[route] == expected),
                    "table_exact": int(table[route] == expected),
                }
            )
            for arm, ranked in ids.items():
                labels = [by_chunk[chunk] for chunk in ranked]
                for k in KS:
                    complete, covered, off_route = score(labels, expected, k)
                    count.update(
                        {
                            f"{arm}_complete@{k}": complete,
                            f"{arm}_endpoints@{k}": covered,
                            f"{arm}_off_route@{k}": off_route,
                        }
                    )
    return {
        "protocol": PROTOCOL,
        "subset": subset,
        "selection_sha256": sha(canonical(freeze)),
        "k": KS,
        "totals": totals,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "evaluate"))
    parser.add_argument("--subset", required=True, choices=tuple(PINS))
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--parquet-python", required=True, type=Path)
    parser.add_argument("--freeze", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.stage == "evaluate" and (
        args.out is None or args.out.resolve() == args.freeze.resolve()
    ):
        parser.error("evaluate requires --out distinct from --freeze")
    for name, digest in PINS[args.subset].items():
        if sha((args.source / name).read_bytes()) != digest:
            raise ValueError(f"{args.subset} {name} differs from pinned input")
    chunks = list(read_chunks(args.parquet_python, args.source / "chunks.parquet"))
    snapshots = catalog(args.subset, chunks)
    questions = read_questions(args.source / "evaluation_set.csv")
    freeze, tasks = curate(args.subset, questions, snapshots)
    if not tasks:
        raise ValueError("no scorable questions")
    if args.stage == "freeze":
        with args.freeze.open("xb") as out:
            out.write(canonical(freeze))
        print(json.dumps(freeze["dispositions"], sort_keys=True))
    else:
        if args.freeze.read_bytes() != canonical(freeze):
            raise ValueError("candidate selection differs from the frozen manifest")
        result = evaluate(args.subset, chunks, snapshots, tasks, freeze)
        with args.out.open("xb") as out:
            out.write(canonical(result))
        print(json.dumps(result["totals"]["all"], sort_keys=True))


if __name__ == "__main__":
    main()
