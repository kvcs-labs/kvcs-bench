# SPDX-License-Identifier: Apache-2.0
"""Bitemporal vintage replay over ALFRED CSV snapshots (disclosure horizon x valid time)."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import statistics
import time
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from kvcs_core import (
    GENERIC_PROFILE,
    GraphOp,
    KvcsRepository,
    OpKind,
    document_version_key,
    project_state,
    run_doctor,
    sha256_hex,
)
from kvcs_core.models import AuthorKind, CheckpointConfig, EpistemicStatus

VINTAGE_FILE = re.compile(r"(\d{4}-\d{2}-\d{2})\.csv\Z")
COL_HEADER = re.compile(r"([A-Za-z0-9_]+)_(\d{8})\Z")


@dataclass(frozen=True, slots=True)
class ObservationRow:
    """One observation line in an ALFRED vintage CSV."""

    observation_date: str
    value: str
    block_id: str
    char_end: int
    quote_sha256: str


@dataclass(frozen=True, slots=True)
class VintageSnapshot:
    """One dated ALFRED CSV release."""

    series: str
    vintage_date: str
    reveal_ordinal: int
    content_sha256: str
    rows: tuple[ObservationRow, ...]


def load_vintages(data_dir: Path) -> tuple[VintageSnapshot, ...]:
    """Load sorted YYYY-MM-DD.csv vintage files from *data_dir*."""
    files = sorted(
        (p for p in data_dir.iterdir() if p.is_file() and VINTAGE_FILE.fullmatch(p.name)),
        key=lambda p: p.name,
    )
    if not files:
        raise ValueError(f"No YYYY-MM-DD.csv vintage files found in {data_dir}")
    series_name: str | None = None
    snapshots: list[VintageSnapshot] = []
    for path in files:
        vintage_date = path.stem
        vintage_ord = int(vintage_date.replace("-", ""))
        raw_bytes = path.read_bytes()
        text = raw_bytes.decode("utf-8")
        lines = text.splitlines()
        if len(lines) < 2:
            raise ValueError(f"Expected header and at least one row in {path.name}")
        parsed = list(csv.reader(lines))
        header = parsed[0]
        if len(header) != 2 or header[0] != "observation_date":
            raise ValueError(f"Unexpected CSV header in {path.name}: {header}")
        match = COL_HEADER.fullmatch(header[1])
        if not match or match.group(2) != str(vintage_ord):
            raise ValueError(f"Header vintage mismatch in {path.name}: {header[1]}")
        col_series = match.group(1)
        if series_name is None:
            series_name = col_series
        elif series_name != col_series:
            raise ValueError(f"Mixed series in {data_dir}: {series_name} vs {col_series}")
        obs_rows: list[ObservationRow] = []
        for idx, (raw_line, fields) in enumerate(zip(lines[1:], parsed[1:], strict=True), 2):
            if len(fields) != 2 or not fields[0] or not fields[1]:
                raise ValueError(f"Malformed CSV row {idx} in {path.name}")
            obs_date = date.fromisoformat(fields[0]).isoformat()
            obs_rows.append(
                ObservationRow(
                    observation_date=obs_date,
                    value=fields[1].strip(),
                    block_id=f"vintage:{vintage_date}:line:{idx}",
                    char_end=len(raw_line),
                    quote_sha256=sha256_hex(raw_line),
                )
            )
        snapshots.append(
            VintageSnapshot(
                series=series_name,
                vintage_date=vintage_date,
                reveal_ordinal=vintage_ord,
                content_sha256=sha256_hex(raw_bytes),
                rows=tuple(obs_rows),
            )
        )
    return tuple(snapshots)


def ingest_kvcs(repo: KvcsRepository, snapshots: Sequence[VintageSnapshot]) -> None:
    """Ingest a chronological sequence of ALFRED vintages into *repo*."""
    if not snapshots:
        return
    series = snapshots[0].series
    doc_id = f"alfred:{series}"
    subject_id = f"series:{series}"
    prior_assertions: dict[str, str] = {}
    prev_vintage: str | None = None

    for idx, snap in enumerate(snapshots):
        ops: list[GraphOp] = []
        min_obs = min(r.observation_date for r in snap.rows)
        ops.append(
            GraphOp(
                op_kind=OpKind.REGISTER_DOCUMENT,
                scope_id="scope:main",
                target_id=doc_id,
                payload={
                    "doc_id": doc_id,
                    "version": snap.vintage_date,
                    "authority": "published",
                    "effective_from": min_obs,
                    "content_sha256": snap.content_sha256,
                },
            )
        )
        if idx == 0:
            ops.append(
                GraphOp(
                    op_kind=OpKind.ADD_ENTITY,
                    scope_id="scope:main",
                    target_id=subject_id,
                    payload={"entity_id": subject_id, "entity_type": "CONCEPT"},
                )
            )
        if prev_vintage is not None:
            ops.append(
                GraphOp(
                    op_kind=OpKind.SUPERSEDE_DOCUMENT,
                    scope_id="scope:main",
                    target_id=document_version_key(doc_id, prev_vintage),
                    payload={
                        "doc_id": doc_id,
                        "from_version": prev_vintage,
                        "to_version": snap.vintage_date,
                        "reason": f"Vintage {snap.vintage_date} revision",
                        "effective_from": min_obs,
                    },
                )
            )
        for row in snap.rows:
            ev = {
                "doc_id": doc_id,
                "block_id": row.block_id,
                "char_start": 0,
                "char_end": row.char_end,
                "quote_sha256": row.quote_sha256,
            }
            old_aid = prior_assertions.get(row.observation_date)
            if old_aid is not None:
                ops.append(
                    GraphOp(
                        op_kind=OpKind.TRANSITION_ASSERTION,
                        scope_id="scope:main",
                        target_id=old_aid,
                        payload={
                            "to_status": EpistemicStatus.SUPERSEDED,
                            "reason": f"Superseded by vintage {snap.vintage_date}",
                        },
                        evidence=ev,
                    )
                )
            new_aid = f"alfred:{series}:{row.observation_date}:{snap.vintage_date}"
            ops.append(
                GraphOp(
                    op_kind=OpKind.ADD_ASSERTION,
                    scope_id="scope:main",
                    target_id=new_aid,
                    payload={
                        "assertion_id": new_aid,
                        "subject_id": subject_id,
                        "predicate": "OBSERVED_VALUE",
                        "object_ref": row.value,
                        "epistemic_status": EpistemicStatus.OBSERVED,
                        "effective_from": row.observation_date,
                    },
                    evidence=ev,
                )
            )
            prior_assertions[row.observation_date] = new_aid

        staged = repo.stage_ops(ops)
        if not staged.ok:
            raise ValueError(f"Staging failed for {snap.vintage_date}: {staged.rejections}")
        repo.commit(
            message=f"ALFRED vintage {snap.vintage_date}",
            reveal_ordinal=snap.reveal_ordinal,
            author_kind=AuthorKind.DETERMINISTIC,
            author_id="alfred-replay",
            checkpoint_config=CheckpointConfig(enabled=True, interval_commits=1),
        )
        prev_vintage = snap.vintage_date


def query_kvcs(
    repo: KvcsRepository,
    *,
    series: str,
    cutoff: int,
    as_of: str,
    obs_date: str,
    use_checkpoints: bool,
) -> tuple[str | None, str | None]:
    """Return (active_document_version, active_value) at (cutoff, as_of) for *obs_date*."""
    state = project_state(
        repo,
        max_reveal_ordinal=cutoff,
        as_of=as_of,
        use_checkpoints=use_checkpoints,
    )
    doc_id = f"alfred:{series}"
    doc = state.documents.get(doc_id)
    doc_version = str(doc["version"]) if doc is not None else None
    active_values = [
        str(row["object_ref"])
        for row in state.assertions.values()
        if row["epistemic_status"] == EpistemicStatus.OBSERVED
        and row.get("effective_from") == obs_date
    ]
    if len(active_values) > 1:
        raise AssertionError(f"Multiple active values at cutoff={cutoff}, as_of={as_of}")
    return doc_version, active_values[0] if active_values else None


def init_bitemporal_table(conn: sqlite3.Connection, snapshots: Sequence[VintageSnapshot]) -> None:
    """Populate an independent bitemporal SQLite control table."""
    conn.execute(
        """
        CREATE TABLE alfred_vintages (
            series TEXT NOT NULL,
            vintage_date TEXT NOT NULL,
            reveal_ordinal INTEGER NOT NULL,
            obs_date TEXT NOT NULL,
            value TEXT NOT NULL,
            quote_sha256 TEXT NOT NULL,
            PRIMARY KEY (series, obs_date, reveal_ordinal)
        )
        """
    )
    rows = [
        (
            snap.series,
            snap.vintage_date,
            snap.reveal_ordinal,
            r.observation_date,
            r.value,
            r.quote_sha256,
        )
        for snap in snapshots
        for r in snap.rows
    ]
    conn.executemany(
        "INSERT INTO alfred_vintages VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()


def query_bitemporal_table(
    conn: sqlite3.Connection,
    *,
    series: str,
    cutoff: int,
    as_of: str,
    obs_date: str,
) -> tuple[str | None, str | None]:
    """Query the independent bitemporal table for (vintage_date, value)."""
    row = conn.execute(
        """
        SELECT vintage_date, value
        FROM alfred_vintages
        WHERE series = ?
          AND obs_date = ?
          AND reveal_ordinal <= ?
          AND obs_date <= ?
        ORDER BY reveal_ordinal DESC
        LIMIT 1
        """,
        (series, obs_date, cutoff, as_of),
    ).fetchone()
    if row is None:
        return None, None
    return str(row[0]), str(row[1])


def run_alfred_replay(data_dir: Path, *, timing_rounds: int = 25) -> dict[str, Any]:
    """Replay ALFRED vintages and verify grid parity, prefix non-interference, and latency."""
    snapshots = load_vintages(data_dir)
    series = snapshots[0].series
    obs_dates = sorted({r.observation_date for s in snapshots for r in s.rows})
    first_obs = date.fromisoformat(obs_dates[0])
    last_obs = date.fromisoformat(obs_dates[-1])
    as_of_grid = [
        (first_obs - timedelta(days=1)).isoformat(),
        *obs_dates,
        (last_obs + timedelta(days=1)).isoformat(),
    ]
    ordinals = [s.reveal_ordinal for s in snapshots]
    cutoff_grid = [ordinals[0] - 1, *ordinals, ordinals[-1] + 1]

    with TemporaryDirectory(prefix="alfred-replay-") as tmp:
        tmp_path = Path(tmp)
        kvcs_db = tmp_path / "alfred_kvcs.sqlite"
        table_db = tmp_path / "alfred_table.sqlite"

        t0 = time.perf_counter()
        with KvcsRepository.init(
            kvcs_db, work_id="alfred-gdpc1", edition_key="vintages", profile=GENERIC_PROFILE
        ) as repo:
            ingest_kvcs(repo, snapshots)
            kvcs_ingest_ms = (time.perf_counter() - t0) * 1000.0
            doctor = run_doctor(repo)

            t1 = time.perf_counter()
            with closing(sqlite3.connect(table_db)) as tconn:
                init_bitemporal_table(tconn, snapshots)
                table_ingest_ms = (time.perf_counter() - t1) * 1000.0

                # Build physically truncated KVCS repos per cutoff for K-6 + K-12 verification.
                truncated_answers: dict[tuple[int, str, str], tuple[str | None, str | None]] = {}
                for cutoff in cutoff_grid:
                    prefix = [s for s in snapshots if s.reveal_ordinal <= cutoff]
                    trunc_db = tmp_path / f"trunc_{cutoff}.sqlite"
                    with KvcsRepository.init(
                        trunc_db,
                        work_id="alfred-gdpc1",
                        edition_key="vintages",
                        profile=GENERIC_PROFILE,
                    ) as trepo:
                        ingest_kvcs(trepo, prefix)
                        for as_of in as_of_grid:
                            for obs_date in obs_dates:
                                truncated_answers[(cutoff, as_of, obs_date)] = query_kvcs(
                                    trepo,
                                    series=series,
                                    cutoff=cutoff,
                                    as_of=as_of,
                                    obs_date=obs_date,
                                    use_checkpoints=False,
                                )

                cells: list[dict[str, Any]] = []
                parity_matches = 0
                prefix_matches = 0
                checkpoint_matches = 0
                future_leaks = 0
                total_cells = 0

                for cutoff in cutoff_grid:
                    for as_of in as_of_grid:
                        for obs_date in obs_dates:
                            total_cells += 1
                            ans_uncached = query_kvcs(
                                repo,
                                series=series,
                                cutoff=cutoff,
                                as_of=as_of,
                                obs_date=obs_date,
                                use_checkpoints=False,
                            )
                            ans_cached = query_kvcs(
                                repo,
                                series=series,
                                cutoff=cutoff,
                                as_of=as_of,
                                obs_date=obs_date,
                                use_checkpoints=True,
                            )
                            ans_trunc = truncated_answers[(cutoff, as_of, obs_date)]
                            ans_table = query_bitemporal_table(
                                tconn,
                                series=series,
                                cutoff=cutoff,
                                as_of=as_of,
                                obs_date=obs_date,
                            )
                            if ans_uncached == ans_table:
                                parity_matches += 1
                            if ans_uncached == ans_trunc:
                                prefix_matches += 1
                            if ans_uncached == ans_cached:
                                checkpoint_matches += 1
                            # Future-leak check: returned vintage cannot exceed cutoff.
                            if ans_uncached[0] is not None:
                                ret_ord = int(ans_uncached[0].replace("-", ""))
                                if ret_ord > cutoff:
                                    future_leaks += 1
                            cells.append(
                                {
                                    "cutoff": cutoff,
                                    "as_of": as_of,
                                    "obs_date": obs_date,
                                    "kvcs_version": ans_uncached[0],
                                    "kvcs_value": ans_uncached[1],
                                    "table_version": ans_table[0],
                                    "table_value": ans_table[1],
                                    "parity": ans_uncached == ans_table,
                                    "prefix_match": ans_uncached == ans_trunc,
                                    "checkpoint_match": ans_uncached == ans_cached,
                                }
                            )

                # Latency benchmark across all grid points.
                kvcs_lat_ms: list[float] = []
                table_lat_ms: list[float] = []
                for _ in range(max(1, timing_rounds)):
                    s0 = time.perf_counter()
                    for cutoff in cutoff_grid:
                        for as_of in as_of_grid:
                            for obs_date in obs_dates:
                                query_kvcs(
                                    repo,
                                    series=series,
                                    cutoff=cutoff,
                                    as_of=as_of,
                                    obs_date=obs_date,
                                    use_checkpoints=False,
                                )
                    kvcs_lat_ms.append((time.perf_counter() - s0) * 1000.0)

                    s1 = time.perf_counter()
                    for cutoff in cutoff_grid:
                        for as_of in as_of_grid:
                            for obs_date in obs_dates:
                                query_bitemporal_table(
                                    tconn,
                                    series=series,
                                    cutoff=cutoff,
                                    as_of=as_of,
                                    obs_date=obs_date,
                                )
                    table_lat_ms.append((time.perf_counter() - s1) * 1000.0)

        kvcs_bytes = kvcs_db.stat().st_size
        table_bytes = table_db.stat().st_size

    return {
        "series": series,
        "vintages": [
            {
                "vintage_date": s.vintage_date,
                "reveal_ordinal": s.reveal_ordinal,
                "content_sha256": s.content_sha256,
                "rows": [
                    {"observation_date": r.observation_date, "value": r.value} for r in s.rows
                ],
            }
            for s in snapshots
        ],
        "doctor_ok": doctor.ok,
        "doctor_violations": doctor.violations,
        "grid_counts": {
            "cutoffs": len(cutoff_grid),
            "as_of_dates": len(as_of_grid),
            "obs_dates": len(obs_dates),
            "total_cells": total_cells,
            "parity_matches": parity_matches,
            "prefix_matches": prefix_matches,
            "checkpoint_matches": checkpoint_matches,
            "future_leaks": future_leaks,
        },
        "latency_ms": {
            "kvcs_ingest": round(kvcs_ingest_ms, 3),
            "table_ingest": round(table_ingest_ms, 3),
            "kvcs_grid_batch_median": round(statistics.median(kvcs_lat_ms), 3),
            "table_grid_batch_median": round(statistics.median(table_lat_ms), 3),
            "timing_rounds": max(1, timing_rounds),
        },
        "storage_bytes": {"kvcs_sqlite": kvcs_bytes, "table_sqlite": table_bytes},
        "cells": cells,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for standalone execution."""
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_alfred_replay(args.data)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
