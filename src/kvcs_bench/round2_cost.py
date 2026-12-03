# SPDX-License-Identifier: Apache-2.0
"""CPU-only, paired SQLite cost benchmark for a linear assertion history."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import kvcs_core
from kvcs_core import KvcsRepository, compute_tms_impact_set, project_state

PIN = "60a5a94c15b3d4a683a6bec527ef20cc77444bfb"
ADD = "ADD_ASSERTION"
CHANGE = "TRANSITION_ASSERTION"
DOC = "round2-synthetic"
Row = dict[str, Any]
Batch = tuple[int, list[Row]]


def packed(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def operation(kind: str, target: str, payload: Row, block: str, parents: Iterable[str] = ()) -> Row:
    text = f"Synthetic evidence: {block}."
    return {
        "op_kind": kind,
        "scope_id": "scope:main",
        "target_id": target,
        "payload": payload,
        "evidence": {
            "doc_id": DOC,
            "block_id": block,
            "char_start": 0,
            "char_end": len(text),
            "quote_sha256": sha(text),
        },
        "premise_refs": [
            {"premise_kind": "assertion", "premise_id": parent, "relation": "depends_on"}
            for parent in parents
        ],
    }


@dataclass(frozen=True)
class Query:
    name: str
    root: str
    horizon: int
    direct: bool = False


@dataclass
class Corpus:
    load: list[Batch]
    updates: list[Batch]
    queries: list[Query]


def corpus(size: int, fanout: int, shape: str, batch_size: int, seed: int) -> Corpus:
    width = 1 + fanout + fanout**2
    if size < width + 1 or batch_size < 1 or fanout < 2 or shape not in {"tree", "diamond"}:
        raise ValueError("Need a full component plus isolated leaf, fanout >= 2, and valid shape")
    ids = [f"a{i:05d}" for i in range(size)]
    random.Random(seed).shuffle(ids)
    setup = [
        operation("REGISTER_DOCUMENT", DOC, {"doc_id": DOC, "version": "1"}, "document"),
        operation("ADD_ENTITY", "subject", {"entity_type": "CONCEPT"}, "subject"),
    ]

    def add(target: str, parents: list[str]) -> Row:
        return operation(
            ADD,
            target,
            {
                "subject_id": "subject",
                "predicate": "RECORDS",
                "object_ref": target,
                "epistemic_status": "CLAIMED",
            },
            f"create:{target}",
            parents,
        )

    def change(target: str, status: str, parents: Iterable[str] = ()) -> Row:
        return operation(
            CHANGE,
            target,
            {"assertion_id": target, "to_status": status, "reason": status.lower()},
            f"{status.lower()}:{target}",
            parents,
        )

    claims = []
    for i, target in enumerate(ids):
        base = i - i % width
        pos = i - base
        parents = []
        if i != size - 1 and pos:
            if pos <= fanout:
                parents = [ids[base]]
            else:
                parent = (pos - fanout - 1) // fanout
                parents = [ids[base + 1 + parent]]
                if shape == "diamond":
                    parents.append(ids[base + 1 + (parent + 1) % fanout])
        claims.append(add(target, parents))
    load = [(1 + i // batch_size, claims[i : i + batch_size]) for i in range(0, size, batch_size)]
    load[0][1][:0] = setup
    h = len(load)
    root, withdrawn, late = ids[0], ids[1], ids[-1]
    updates = [
        (h + 1, [add("replacement", []), change(root, "SUPERSEDED")]),
        (h + 2, [change(withdrawn, "RETRACTED")]),
        (h + 3, [change(late, "CORROBORATED", [root])]),
    ]
    queries = [
        Query("historical", root, h),
        Query("corrected", root, h + 1),
        Query("retracted", root, h + 2),
        Query("late_edge", root, h + 3),
        Query("direct", root, h + 3, True),
        Query("retracted_premise", withdrawn, h + 3),
        Query("unrelated", "replacement", h + 3),
    ]
    return Corpus(load, updates, queries)


# Answer rows are deliberately small tuples, with the complete immutable anchor embedded.
# Node: id, creation ordinal, creation anchor, current status, last change ordinal/anchor.
# Edge: premise, dependent, relation, disclosure ordinal, disclosure anchor.
def answer(nodes: list, edges: list) -> Row:
    return {"nodes": sorted(nodes, key=lambda x: x[0]), "edges": sorted(edges, key=lambda x: x[:4])}


def oracle(history: list[Batch], q: Query) -> Row:
    """Independent prefix replay + repeated set joins, no SQL or kernel projection."""
    nodes: dict[str, list] = {}
    edges = []
    for h, ops in history:
        if h > q.horizon:
            continue
        for op in ops:
            target, payload, anchor = op["target_id"], op["payload"], op["evidence"]
            if op["op_kind"] == ADD:
                if target in nodes:
                    raise ValueError(f"Duplicate assertion: {target}")
                nodes[target] = [target, h, anchor, payload["epistemic_status"], None, None]
            elif op["op_kind"] == CHANGE:
                nodes[target][3:] = [payload["to_status"], h, anchor]
            for ref in op["premise_refs"]:
                if ref["premise_id"] not in nodes or target not in nodes:
                    raise ValueError("Unknown dependency endpoint")
                edges.append([ref["premise_id"], target, ref["relation"], h, anchor])
    reached = {q.root}
    while True:
        selected = [edge for edge in edges if edge[0] in reached]
        expanded = reached.union(edge[1] for edge in selected)
        if q.direct or reached == expanded:
            return answer([nodes[key] for key in expanded], selected)
        reached = expanded


class Kernel:
    def __init__(self, path: Path, create: bool):
        self.repo = (
            KvcsRepository.init(path, work_id=DOC, edition_key="synthetic")
            if create
            else KvcsRepository.open(path)
        )
        self.conn = self.repo.conn

    def close(self) -> None:
        self.repo.close()

    def stage(self, ops: list[Row]) -> None:
        result = self.repo.stage_ops(ops)
        if not result.ok:
            raise RuntimeError(f"Kernel rejected staged input: {result.rejections}")

    def seal(self, h: int) -> None:
        self.repo.commit(message=f"batch-{h}", reveal_ordinal=h)

    def query(self, q: Query) -> Row:
        start = time.perf_counter_ns()
        view = project_state(self.repo, max_reveal_ordinal=q.horizon)
        self.project_ms = (time.perf_counter_ns() - start) / 1_000_000
        impact = compute_tms_impact_set(
            self.repo, premise_kind="assertion", premise_id=q.root, max_reveal_ordinal=q.horizon
        )
        changes = {row["assertion_id"]: row for row in view.assertion_transitions}
        by_op = {row["transition_id"]: row for row in view.assertion_transitions}
        details = {row["op_id"]: row for row in impact["impacted_ops"]}
        reached = {q.root} if q.direct else {q.root, *impact["affected_assertion_ids"]}
        edges = []
        for edge in impact["edges"]:
            src, dst, op = edge["from_id"], edge["target_id"], edge["to_op_id"]
            if q.direct and src != q.root:
                continue
            reached.add(dst)
            anchor = (by_op[op] if op in by_op else view.assertions[dst])["evidence"]
            edges.append([src, dst, edge["relation"], details[op]["reveal_ordinal"], anchor])
        nodes = []
        for key in reached:
            row, last = view.assertions[key], changes.get(key, {})
            nodes.append(
                [
                    key,
                    row["reveal_ordinal"],
                    row["evidence"],
                    row["epistemic_status"],
                    last.get("reveal_ordinal"),
                    last.get("evidence"),
                ]
            )
        return answer(nodes, edges)


_DDL = """
CREATE TABLE staged(batch TEXT NOT NULL);
CREATE TABLE versions(id TEXT, h INTEGER, kind TEXT, payload TEXT, anchor TEXT,
                      PRIMARY KEY(id,h,kind));
CREATE TABLE edges(src TEXT, dst TEXT, h INTEGER, relation TEXT, anchor TEXT,
                   PRIMARY KEY(src,h,dst));
"""


class Table:
    def __init__(self, path: Path, create: bool):
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        if create:
            self.conn.executescript(_DDL)

    def close(self) -> None:
        self.conn.close()

    def stage(self, ops: list[Row]) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO staged VALUES (?)", (packed(ops),))

    def seal(self, h: int) -> None:
        with self.conn:
            (raw,) = self.conn.execute("SELECT batch FROM staged").fetchone()
            for op in json.loads(raw):
                kind, target = op["op_kind"], op["target_id"]
                if kind not in {ADD, CHANGE, "REGISTER_DOCUMENT", "ADD_ENTITY"}:
                    raise ValueError(f"Unsupported table op: {kind}")
                anchor = packed(op["evidence"])
                self.conn.execute(
                    "INSERT INTO versions VALUES (?,?,?,?,?)",
                    (target, h, kind, packed(op["payload"]), anchor),
                )
                self.conn.executemany(
                    "INSERT INTO edges VALUES (?,?,?,?,?)",
                    [
                        (ref["premise_id"], target, h, ref["relation"], anchor)
                        for ref in op["premise_refs"]
                    ],
                )
            self.conn.execute("DELETE FROM staged")

    def query(self, q: Query) -> Row:
        select = "SELECT src,dst,relation,h,anchor FROM edges WHERE src = ? AND h <= ?"
        params: tuple = (q.root, q.horizon)
        if not q.direct:
            select = """
                WITH RECURSIVE reach(id) AS (VALUES (?) UNION
                  SELECT e.dst FROM reach JOIN edges e ON e.src=reach.id WHERE e.h<=?)
                SELECT src,dst,relation,h,anchor FROM reach JOIN edges ON src=id WHERE h<=?
            """
            params += (q.horizon,)
        edges = [[s, d, r, h, json.loads(a)] for s, d, r, h, a in self.conn.execute(select, params)]
        ids = {q.root, *(edge[1] for edge in edges)}
        rows = self.conn.execute(
            "SELECT id,h,kind,payload,anchor FROM versions WHERE id IN "
            "(SELECT value FROM json_each(?)) AND h<=? ORDER BY id,h",
            (packed(sorted(ids)), q.horizon),
        )
        nodes = {}
        for key, h, kind, payload, anchor in rows:
            data = json.loads(payload)
            if kind == ADD:
                nodes[key] = [key, h, json.loads(anchor), data["epistemic_status"], None, None]
            elif kind == CHANGE:
                nodes[key][3:] = [data["to_status"], h, json.loads(anchor)]
        if nodes.keys() != ids:
            raise ValueError("Table missing an assertion in the requested graph")
        return answer(list(nodes.values()), edges)


def kernel_identity() -> str:
    root = Path(kvcs_core.__file__).resolve().parents[2]
    git = ["git", "-C", str(root)]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=all"])
    if (
        revision != PIN
        or dirty
        or Path(kvcs_core.__file__).resolve().parent != root / "src/kvcs_core"
    ):
        raise RuntimeError(
            f"Require clean original kvcs-core source checkout at {PIN}, got {revision}"
        )
    return revision


def timed[T](fn: Callable[..., T], *args: Any) -> tuple[T, float]:
    start = time.perf_counter_ns()
    result = fn(*args)
    return result, (time.perf_counter_ns() - start) / 1_000_000


def stats(samples: list[float]) -> Row:
    ordered = sorted(samples)
    return {
        "n": len(samples),
        "median": statistics.median(ordered),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
    }


def files(path: Path) -> Row:
    sizes = {}
    for key, suffix in [("db", ""), ("wal", "-wal"), ("shm", "-shm")]:
        file = Path(str(path) + suffix)
        sizes[key] = file.stat().st_size if file.exists() else 0
    return {**sizes, "total": sum(sizes.values())}


def checked(actual: Row, expected: Row, q: Query) -> None:
    if actual != expected:
        raise ValueError(
            f"Gold mismatch: {q}; got {sha(packed(actual))}, want {sha(packed(expected))}"
        )


def pragmas(conn: sqlite3.Connection) -> Row:
    settings = {
        k: conn.execute(f"PRAGMA {k}").fetchone()[0]
        for k in (
            "journal_mode",
            "synchronous",
            "wal_autocheckpoint",
            "page_size",
            "foreign_keys",
            "cache_size",
        )
    }
    if settings["journal_mode"] != "wal" or settings["synchronous"] != 2:
        raise RuntimeError(f"Expected durable WAL with FULL synchronization: {settings}")
    return settings


def trial(
    cls: type[Table | Kernel], path: Path, c: Corpus, gold: dict, warm: int, order: list
) -> Row:
    store, init = timed(cls, path, True)
    result: Row = {"init_ms": init, "load_batches": [], "updates": {}, "queries": {}}
    with closing(store):
        result["pragmas"] = pragmas(store.conn)
        for h, ops in c.load:
            _, stage = timed(store.stage, ops)
            _, seal = timed(store.seal, h)
            result["load_batches"].append([h, stage, seal])
        result["load_ms"] = sum(stage + seal for _, stage, seal in result["load_batches"])
        result["loaded_bytes"] = files(path)
        q = c.queries[0]
        actual, first = timed(store.query, q)
        checked(actual, gold[q.name], q)
        result["load_first_query_ms"] = first
        if isinstance(store, Kernel):
            result["load_first_project_ms"] = store.project_ms
        result["init_to_load_answer_ms"] = init + result["load_ms"] + first
        for (h, ops), q in zip(c.updates, c.queries[1:4], strict=True):
            _, stage = timed(store.stage, ops)
            _, seal = timed(store.seal, h)
            actual, first = timed(store.query, q)
            checked(actual, gold[q.name], q)
            result["updates"][q.name] = {
                "stage_ms": stage,
                "seal_ms": seal,
                "first_query_ms": first,
                "append_ms": stage + seal,
                "to_answer_ms": stage + seal + first,
            }
            if isinstance(store, Kernel):
                result["updates"][q.name]["first_project_ms"] = store.project_ms
        result["kernel_checkpoints"] = (
            [
                r[0]
                for r in store.conn.execute(
                    "SELECT reveal_ordinal FROM materialized_checkpoints "
                    "JOIN commits USING(commit_id) ORDER BY reveal_ordinal"
                )
            ]
            if cls is Kernel
            else []
        )
        result["live_bytes"] = files(path)
        checkpoint, elapsed = timed(
            lambda: tuple(store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
        )
        if checkpoint != (0, 0, 0):
            raise RuntimeError(f"Incomplete SQLite checkpoint: {checkpoint}")
        result["wal_truncate_ms"] = elapsed
        result["checkpoint_bytes"] = files(path)
    result["closed_bytes"] = files(path)
    for q in order:
        reader, elapsed = timed(cls, path, False)
        with closing(reader):
            entry = {"open_ms": elapsed, "warm_ms": []}
            for index in range(1 + warm):
                actual, elapsed = timed(reader.query, q)
                checked(actual, gold[q.name], q)
                if index:
                    entry["warm_ms"].append(elapsed)
                else:
                    entry["cold_query_ms"] = elapsed
                if isinstance(reader, Kernel):
                    if index:
                        entry.setdefault("warm_project_ms", []).append(reader.project_ms)
                    else:
                        entry["cold_project_ms"] = reader.project_ms
            result["queries"][q.name] = entry
    return result


def summarize(trials: list[Row]) -> Row:
    groups = defaultdict(list)
    for t in trials:
        for key in (
            "init_ms",
            "load_ms",
            "load_first_query_ms",
            "init_to_load_answer_ms",
            "wal_truncate_ms",
        ):
            groups[key].append(t[key])
        if "load_first_project_ms" in t:
            groups["load_first_project_ms"].append(t["load_first_project_ms"])
        for key in ("loaded_bytes", "live_bytes", "checkpoint_bytes", "closed_bytes"):
            for field, value in t[key].items():
                groups[f"{key}.{field}"].append(value)
        for h, stage, seal in t["load_batches"]:
            groups["load.stage_ms"].append(stage)
            groups["load.seal_ms"].append(seal)
            flag = "checkpoint" if h in t["kernel_checkpoints"] else "ordinary"
            groups[f"load.{flag}_seal_ms"].append(seal)
        for name, data in t["updates"].items():
            for key, value in data.items():
                groups[f"update.{name}.{key}"].append(value)
        for name, data in t["queries"].items():
            for key, value in data.items():
                groups[f"query.{name}.{key}"].extend(value if isinstance(value, list) else [value])
    return {key: stats(values) for key, values in sorted(groups.items())}


def gold_index(gold: dict[str, Row], queries: list[Query]) -> Row:
    """Intern repeated rows/anchors; the exact expected answers reconstruct losslessly."""
    anchors: dict[str, Row] = {}
    catalog: dict[str, list] = {"nodes": [], "edges": []}
    indexes: dict[str, dict] = {"nodes": {}, "edges": {}}
    entries = {}
    for q in queries:
        value = gold[q.name]
        entry = {**asdict(q), "answer_sha256": sha(packed(value))}
        for kind in catalog:
            selected = []
            for row in value[kind]:
                ref = []
                for item in row:
                    if isinstance(item, dict):
                        key = item["block_id"]
                        if anchors.setdefault(key, item) != item:
                            raise ValueError(f"Conflicting source anchor: {key}")
                        item = key
                    ref.append(item)
                key = tuple(ref)
                if key not in indexes[kind]:
                    indexes[kind][key] = len(catalog[kind])
                    catalog[kind].append(ref)
                selected.append(indexes[kind][key])
            entry[kind] = selected
        entries[q.name] = entry
    return {"anchors": anchors, "catalog": catalog, "queries": entries}


def machine(directory: Path) -> Row:
    cpu = next(
        (
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        platform.machine(),
    )
    return {
        "platform": platform.platform(),
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "load_average_start": os.getloadavg(),
        "filesystem": subprocess.check_output(
            ["findmnt", "-T", str(directory), "-no", "FSTYPE,OPTIONS"], text=True
        ).strip(),
        "clock": str(time.get_clock_info("perf_counter")),
        "started_utc": datetime.now(UTC).isoformat(),
    }


def run(args: argparse.Namespace) -> Row:
    kernel = kernel_identity()
    if args.trials < 1 or args.warm < 1:
        raise ValueError("Positive trials and warm repetitions required")
    settings = {
        k: getattr(args, k)
        for k in ("sizes", "fanouts", "shapes", "batch", "seed", "trials", "warm")
    }
    with TemporaryDirectory(dir=args.scratch) as tmp:
        directory = Path(tmp)
        report = {
            "schema": 1,
            "kernel_commit": kernel,
            "settings": settings,
            "machine": machine(directory),
            "cases": {},
        }
        for size in args.sizes:
            for f in args.fanouts:
                for shape in args.shapes:
                    key = f"{shape}-n{size}-f{f}"
                    c = corpus(size, f, shape, args.batch, args.seed)
                    stream = c.load + c.updates
                    gold = {q.name: oracle(stream, q) for q in c.queries}
                    by_store: dict[str, list] = {"table": [], "kvcs": []}
                    ordering = []
                    for iteration in range(args.trials):
                        engines = [("table", Table), ("kvcs", Kernel)]
                        if (iteration + len(report["cases"])) % 2:
                            engines.reverse()
                        queries = c.queries.copy()
                        random.Random(args.seed + iteration).shuffle(queries)
                        ordering.append([name for name, _ in engines])
                        for name, cls in engines:
                            with TemporaryDirectory(dir=directory) as dbdir:
                                by_store[name].append(
                                    trial(
                                        cls, Path(dbdir) / "store.db", c, gold, args.warm, queries
                                    )
                                )
                    if any(
                        t["pragmas"] != by_store["table"][0]["pragmas"]
                        for ts in by_store.values()
                        for t in ts
                    ):
                        raise RuntimeError("SQLite settings differ between store runs")
                    report["cases"][key] = {
                        "input_sha256": sha(packed(stream)),
                        "load_claims": size,
                        "load_commits": len(c.load),
                        "total_edges": sum(
                            len(op["premise_refs"]) for _, ops in stream for op in ops
                        ),
                        "gold": gold_index(gold, c.queries),
                        "store_order": ordering,
                        "trials": by_store,
                        "summary": {n: summarize(ts) for n, ts in by_store.items()},
                    }
                    print(f"Verified {key}: {args.trials} paired builds", flush=True)
        report["machine"]["finished_utc"] = datetime.now(UTC).isoformat()
        report["machine"]["load_average_end"] = os.getloadavg()
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[256, 2048])
    parser.add_argument("--fanouts", nargs="+", type=int, default=[4, 12])
    parser.add_argument(
        "--shapes", nargs="+", choices=["tree", "diamond"], default=["tree", "diamond"]
    )
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--seed", type=int, default=42017)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--warm", type=int, default=5)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    report = run(args)
    args.json.write_text(packed(report) + "\n")


if __name__ == "__main__":
    main()
