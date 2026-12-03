"""Replay a bounded, IRI-only subset of the local BEAR-B Daily RDF archive."""

import argparse
import gzip
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import time
import zipfile
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

import kvcs_core
from kvcs_core import GraphOp, KvcsRepository, OpKind, project_state
from kvcs_core.models import AuthorKind, CheckpointConfig, EpistemicStatus

KVCS_REVISION = "1f0f4a9691f43a0aa6c115a8c80d992ca39119ec"
# Complete official queries, selected for IRI-to-IRI bindings, not a row sample.
PATTERN_IDS = {"p": (2, 13, 14, 32, 33, 36, 37, 38, 40, 42, 43, 44, 48), "po": tuple(range(1, 14))}
DAILY_SNAPSHOTS = 89
JUMPS = (*range(5, 86, 5), 89)
IRI = r"<[^<>\x00-\x20]+>"
IRI_TRIPLE = re.compile(rf"({IRI})[ \t]+({IRI})[ \t]+({IRI})[ \t]+\.")
OFFICIAL_ROW = re.compile(r"\[(Solution in version|ADD in jump|DEL in jump) (\d+)\](.*)")

type Triple = tuple[str, str, str]
type Binding = tuple[str, ...]
type Views = tuple[frozenset[Binding], ...]
type Delta = tuple[frozenset[Binding], frozenset[Binding]]


@dataclass(frozen=True)
class Pattern:
    family: str
    number: int
    predicate: str
    object: str | None

    @property
    def label(self) -> str:
        return f"{self.family}:{self.number}"

    def answer(self, triples: frozenset[Triple]) -> frozenset[Binding]:
        if self.object is None:
            return frozenset((s, o) for s, p, o in triples if p == self.predicate)
        return frozenset((s,) for s, p, o in triples if p == self.predicate and o == self.object)


@dataclass(frozen=True)
class Span:
    block_id: str
    char_end: int
    quote_sha256: str

    def evidence(self, doc: str) -> dict:
        return {
            "doc_id": doc,
            "block_id": self.block_id,
            "char_start": 0,
            "char_end": self.char_end,
            "quote_sha256": self.quote_sha256,
        }


@dataclass(frozen=True)
class Snapshot:
    name: str
    coverage: Span
    triples: frozenset[Triple]
    lines: dict[Triple, Span]
    records: int
    duplicate_selected_records: int


def load_patterns(root: Path) -> tuple[Pattern, ...]:
    patterns = []
    for family, ids in PATTERN_IDS.items():
        lines = (root / f"{family}.txt").read_text(encoding="utf-8").splitlines()
        obj_pattern = r"\?o" if family == "p" else IRI
        for number in ids:
            match = re.fullmatch(rf"\?s\s+({IRI})\s+({obj_pattern})\s+\.", lines[number - 1])
            if not match:
                raise ValueError(f"Invalid query pattern: {family}:{number}")
            predicate, obj = match.groups()
            patterns.append(Pattern(family, number, predicate, None if family == "p" else obj))
    return tuple(patterns)


def read_snapshots(
    path: Path, patterns: Sequence[Pattern], *, expected_count: int = DAILY_SNAPSHOTS
) -> Iterator[Snapshot]:
    predicates: dict[str, set[str | None]] = defaultdict(set)
    for pattern in patterns:
        predicates[pattern.predicate].add(pattern.object)
    # Match the predicate lexically before parsing objects. Unselected RDF is not interpreted.
    predicates_by_bytes = {predicate.encode(): objects for predicate, objects in predicates.items()}
    with tarfile.open(path, "r|gz") as archive:
        count = 0
        for count, member in enumerate(archive, 1):
            if not member.isfile() or member.name != f"{count:06d}.nt.gz":
                raise ValueError(f"Unexpected snapshot member at index {count}")
            compressed = archive.extractfile(member)
            if compressed is None:
                raise ValueError(f"Missing snapshot at index {count}")
            with compressed, gzip.GzipFile(fileobj=compressed) as stream:
                raw = stream.read()
            lines: dict[Triple, Span] = {}
            records = duplicates = 0
            for number, line in enumerate(BytesIO(raw), 1):
                if not line.strip() or line.lstrip().startswith(b"#"):
                    continue
                records += 1
                parts = line.split(None, 2)
                if len(parts) != 3:
                    raise ValueError(f"Invalid snapshot row: {count}:{number}")
                objects = predicates_by_bytes.get(parts[1])
                if objects is None:
                    continue
                text = line.rstrip(b"\r\n").decode("utf-8")
                match = IRI_TRIPLE.fullmatch(text.strip())
                if not match:
                    if None not in objects and parts[2].startswith(b'"'):
                        continue  # Literals cannot match an object constrained to an IRI.
                    raise ValueError(f"Selected RDF row is not IRI-only: {count}:{number}")
                subject, predicate, obj = match.groups()
                if None not in objects and obj not in objects:
                    continue
                triple = (subject, predicate, obj)
                if triple in lines:
                    duplicates += 1
                    continue
                lines[triple] = Span(
                    f"line:{number}", len(text), hashlib.sha256(text.encode()).hexdigest()
                )
            coverage = Span("snapshot", len(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest())
            yield Snapshot(member.name, coverage, frozenset(lines), lines, records, duplicates)
        if count != expected_count:
            raise ValueError(f"Expected {expected_count} snapshots; found {count}")


def load_official(root: Path, pattern: Pattern, operation: str) -> dict:
    if operation not in {"mat", "ver", "diff"}:
        raise ValueError(f"Unknown BEAR operation: {operation}")
    stem = f"{operation}-{pattern.family}-queries"
    with zipfile.ZipFile(root / pattern.family / f"{stem}.zip") as archive:
        text = archive.read(f"{stem}/{stem}-{pattern.number}.txt").decode("utf-8")
    rows = defaultdict(set)
    for number, line in enumerate(text.splitlines(), 1):
        match = OFFICIAL_ROW.fullmatch(line)
        if not match:
            raise ValueError(f"Invalid {operation} answer: {pattern.label}:{number}")
        kind, ordinal, value = match.groups()
        ordinal = int(ordinal)
        valid_label = (
            kind in {"ADD in jump", "DEL in jump"} and ordinal in JUMPS
            if operation == "diff"
            else kind == "Solution in version" and 0 <= ordinal <= DAILY_SNAPSHOTS
        )
        binding = tuple(value.split())
        arity = 2 if pattern.family == "p" else 1
        if (
            not valid_label
            or len(binding) != arity
            or not all(re.fullmatch(IRI, x) for x in binding)
        ):
            raise ValueError(f"Unsupported {operation} answer: {pattern.label}:{number}")
        rows[kind, ordinal].add(binding)
    return {key: frozenset(value) for key, value in rows.items()}


def ingest(repo: KvcsRepository, snapshots: Sequence[Snapshot]) -> tuple[tuple[str, ...], dict]:
    previous: frozenset[Triple] = frozenset()
    revisions = []
    added = removed = reappeared = 0
    seen: set[Triple] = set()
    for horizon, snapshot in enumerate(snapshots, 1):
        doc = f"bear-b-daily:{snapshot.name}:{snapshot.coverage.quote_sha256}"
        additions = snapshot.triples - previous
        removals = previous - snapshot.triples
        ops = []
        for triple in sorted(additions | removals):
            assertion_id = "rdf:" + hashlib.sha256(" ".join(triple).encode()).hexdigest()
            if triple in additions:
                subject, predicate, obj = triple
                ops.append(
                    GraphOp(
                        OpKind.ADD_ASSERTION,
                        "scope:main",
                        assertion_id,
                        {
                            "subject_id": subject,
                            "predicate": predicate,
                            "object_ref": obj,
                            "epistemic_status": EpistemicStatus.OBSERVED,
                        },
                        snapshot.lines[triple].evidence(doc),
                    )
                )
            else:
                ops.append(
                    GraphOp(
                        OpKind.TRANSITION_ASSERTION,
                        "scope:main",
                        assertion_id,
                        {"to_status": EpistemicStatus.RETRACTED, "reason": "Absent in snapshot"},
                        snapshot.coverage.evidence(doc),
                    )
                )
        staged = repo.stage_ops(ops)
        if not staged.ok:
            raise ValueError(
                f"Rejected horizon {horizon}: {[r['reason_code'] for r in staged.rejections]}"
            )
        commit = repo.commit(
            message=f"Daily snapshot {horizon}",
            reveal_ordinal=horizon,
            author_kind=AuthorKind.DETERMINISTIC,
            author_id="bear-replay",
            checkpoint_config=CheckpointConfig(enabled=False),
        )
        revisions.append(commit.commit_id)
        added += len(additions)
        removed += len(removals)
        reappeared += len(seen & additions)
        seen.update(additions)
        previous = snapshot.triples
    return tuple(revisions), {
        "add_ops": added,
        "remove_ops": removed,
        "reappearance_add_ops": reappeared,
        "unique_triples": len(seen),
    }


def active_triples(repo: KvcsRepository, horizon: int, *, rev: str = "HEAD") -> frozenset[Triple]:
    state = project_state(repo, rev=rev, max_reveal_ordinal=horizon, use_checkpoints=False)
    return frozenset(
        (row["subject_id"], row["predicate"], row["object_ref"])
        for row in state.assertions.values()
        if row["epistemic_status"] == EpistemicStatus.OBSERVED
    )


def materialize(
    snapshots: Sequence[frozenset[Triple]], patterns: Sequence[Pattern]
) -> dict[Pattern, Views]:
    return {p: tuple(p.answer(triples) for triples in snapshots) for p in patterns}


def version_sets(views: Views) -> dict[Binding, tuple[int, ...]]:
    versions = defaultdict(list)
    for version, bindings in enumerate(views):
        for binding in bindings:
            versions[binding].append(version)
    return {binding: tuple(found) for binding, found in versions.items()}


def delta(first: frozenset[Binding], last: frozenset[Binding]) -> Delta:
    return last - first, first - last


def derived_answers(views: dict[Pattern, Views]) -> tuple[dict, dict, dict]:
    adjacent = {p: tuple(delta(a, b) for a, b in pairwise(v)) for p, v in views.items()}
    jumps = {p: {j: delta(v[0], v[j]) for j in JUMPS if j < len(v)} for p, v in views.items()}
    versions = {p: version_sets(v) for p, v in views.items()}
    return adjacent, jumps, versions


def compare_answers(root: Path, baseline: dict[Pattern, Views], kvcs: dict[Pattern, Views]) -> dict:
    baseline_adjacent, baseline_jumps, baseline_versions = derived_answers(baseline)
    kvcs_adjacent, kvcs_jumps, kvcs_versions = derived_answers(kvcs)
    scores = {}

    def check(p: Pattern, metric: str, case: int, actual: object, expected: object) -> None:
        score = scores.setdefault(p.family, {}).setdefault(
            metric, {"exact": 0, "total": 0, "mismatches": []}
        )
        score["total"] += 1
        if actual == expected:
            score["exact"] += 1
        else:
            score["mismatches"].append([p.number, case])

    for p, views in baseline.items():
        mat = load_official(root, p, "mat")
        ver = load_official(root, p, "ver")
        diff = load_official(root, p, "diff")
        empty = frozenset()
        mat_views = tuple(mat.get(("Solution in version", v), empty) for v in range(len(views)))
        ver_views = tuple(ver.get(("Solution in version", v), empty) for v in range(len(views)))
        for v, (base_row, kvcs_row, official_row) in enumerate(
            zip(views, kvcs[p], mat_views, strict=True)
        ):
            check(p, "materialization_kvcs_vs_snapshot", v, kvcs_row, base_row)
            check(p, "materialization_kvcs_vs_official", v, kvcs_row, official_row)
            check(p, "materialization_snapshot_vs_official", v, base_row, official_row)
            check(
                p,
                "alignment_control_snapshot_vs_official_plus_one",
                v,
                base_row,
                mat.get(("Solution in version", v + 1), empty),
            )
        for v, (base_delta, kvcs_delta) in enumerate(
            zip(baseline_adjacent[p], kvcs_adjacent[p], strict=True), 1
        ):
            check(p, "adjacent_delta_kvcs_vs_snapshot", v, kvcs_delta, base_delta)
        for j, kvcs_jump in kvcs_jumps[p].items():
            official_jump = (
                diff.get(("ADD in jump", j), empty),
                diff.get(("DEL in jump", j), empty),
            )
            check(p, "jump_delta_kvcs_vs_snapshot", j, kvcs_jump, baseline_jumps[p][j])
            check(p, "jump_delta_kvcs_vs_official", j, kvcs_jump, official_jump)
            check(p, "jump_delta_snapshot_vs_official", j, baseline_jumps[p][j], official_jump)
        for j in JUMPS:
            if j <= len(views):  # Version 89 can be verified within the releases, not against KVCS.
                official_jump = (
                    diff.get(("ADD in jump", j), empty),
                    diff.get(("DEL in jump", j), empty),
                )
                check(
                    p,
                    "official_jump_delta_vs_official_materialization",
                    j,
                    official_jump,
                    delta(mat_views[0], mat.get(("Solution in version", j), empty)),
                )
        check(p, "version_map_kvcs_vs_snapshot", 0, kvcs_versions[p], baseline_versions[p])
        check(p, "version_map_kvcs_vs_official", 0, kvcs_versions[p], version_sets(ver_views))
        check(
            p, "version_map_snapshot_vs_official", 0, baseline_versions[p], version_sets(ver_views)
        )
        full_mat = tuple(
            mat.get(("Solution in version", v), empty) for v in range(DAILY_SNAPSHOTS + 1)
        )
        full_ver = tuple(
            ver.get(("Solution in version", v), empty) for v in range(DAILY_SNAPSHOTS + 1)
        )
        check(p, "official_materialization_vs_official_version", 0, full_mat, full_ver)
    return scores


def verify_kvcs_revision() -> str:
    checkout = Path(kvcs_core.__file__).resolve().parent

    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

    revision = git("rev-parse", "HEAD")
    if revision != KVCS_REVISION or git("status", "--porcelain"):
        raise RuntimeError(f"BEAR replay requires a clean KVCS checkout at {KVCS_REVISION}")
    return revision


def run_bear_replay(root: Path) -> dict:
    revision = verify_kvcs_revision()
    start = time.perf_counter()
    patterns = load_patterns(root)
    snapshots = tuple(read_snapshots(root / "snapshots.nt.tar.gz", patterns))
    input_seconds = time.perf_counter() - start

    start = time.perf_counter()
    independent = tuple(snapshot.triples for snapshot in snapshots)
    baseline_ingest_seconds = time.perf_counter() - start
    start = time.perf_counter()
    baseline = materialize(independent, patterns)
    baseline_query_seconds = time.perf_counter() - start

    with TemporaryDirectory(prefix="bear-replay-") as temp:
        start = time.perf_counter()
        with KvcsRepository.init(
            Path(temp) / "bear.sqlite", work_id="bear-b-daily", edition_key="daily"
        ) as repo:
            revisions, op_counts = ingest(repo, snapshots)
            kvcs_ingest_seconds = time.perf_counter() - start
            start = time.perf_counter()
            projected = tuple(active_triples(repo, h) for h in range(1, len(revisions) + 1))
            kvcs = materialize(projected, patterns)
            kvcs_query_seconds = time.perf_counter() - start
            audit_mismatches = [
                i
                for i, rs in enumerate(zip(projected, independent, strict=True), 1)
                if rs[0] != rs[1]
            ]
            revision_mismatches = [
                i
                for i, rev in enumerate(revisions, 1)
                if active_triples(repo, len(revisions), rev=rev) != independent[i - 1]
            ]
            genesis_empty = not active_triples(repo, 0)
    start = time.perf_counter()
    derived_answers(baseline)
    baseline_derived_seconds = time.perf_counter() - start
    start = time.perf_counter()
    derived_answers(kvcs)
    kvcs_derived_seconds = time.perf_counter() - start

    return {
        "kvcs_revision": revision,
        "python": sys.version.split()[0],
        "kvcs_checkpoints": False,
        "pattern_ids": PATTERN_IDS,
        "snapshot_count": len(snapshots),
        "official_versions_replayed": [0, len(snapshots) - 1],
        "official_version_without_snapshot": len(snapshots),
        "jump_start_version": 0,
        "jump_end_versions_replayed": [j for j in JUMPS if j < len(snapshots)],
        "snapshot_rows_scanned": sum(s.records for s in snapshots),
        "selected_triple_version_rows": sum(len(s.triples) for s in snapshots),
        "duplicate_selected_rows": sum(s.duplicate_selected_records for s in snapshots),
        "kvcs_operation_counts": op_counts,
        "horizon_audit": {
            "genesis_empty_from_head": genesis_empty,
            "head_with_cutoff_total": len(revisions),
            "head_with_cutoff_mismatches": audit_mismatches,
            "historical_revision_with_late_cutoff_total": len(revisions),
            "historical_revision_with_late_cutoff_mismatches": revision_mismatches,
        },
        "scores": compare_answers(root, baseline, kvcs),
        "seconds": {
            "shared_input_scan": input_seconds,
            "snapshot_table_ingest": baseline_ingest_seconds,
            "kvcs_ingest": kvcs_ingest_seconds,
            "snapshot_materialization_batch": baseline_query_seconds,
            "kvcs_projection_and_materialization_batch": kvcs_query_seconds,
            "snapshot_delta_and_version_batch_from_materializations": baseline_derived_seconds,
            "kvcs_delta_and_version_batch_from_materializations": kvcs_derived_seconds,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path, required=True, help="Local BEAR-B Daily mirror directory"
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Local aggregate JSON output path"
    )
    args = parser.parse_args()
    payload = run_bear_replay(args.data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
