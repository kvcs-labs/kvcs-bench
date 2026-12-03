# SPDX-License-Identifier: Apache-2.0
"""Configurable interactive Web visualization demo for KVCS construction & projection."""

from __future__ import annotations

import argparse
import json
import os
import threading
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import parse_qs, urlparse

from kvcs_core import (
    AuthorKind,
    GraphOp,
    JustificationRef,
    JustificationRelation,
    KvcsRepository,
    OpKind,
    PremiseKind,
    SourceSpan,
    compute_tms_impact_set,
    export_state,
    project_state,
    run_doctor,
    sha256_hex,
)
from kvcs_core.exporters.graphpack import export_graphpack_v1
from kvcs_core.models import EpistemicStatus

_STATIC_DIR = Path(__file__).resolve().parent / "demo_static"


@dataclass(slots=True)
class DemoConfig:
    """Runtime configuration for the KVCS Web demo (no hardcoded endpoints or ports)."""

    host: str = "127.0.0.1"
    port: int = 8765
    db_path: str = ""
    fixture: str = "ablation"
    api_base: str = ""
    model: str = ""


def load_demo_config(argv: Sequence[str] | None = None) -> DemoConfig:
    """Resolve demo configuration from optional JSON config, environment variables, and CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=None, help="Optional JSON config file.")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--db", default=None, help="Optional existing KVCS SQLite database.")
    parser.add_argument(
        "--fixture",
        default=None,
        help="Built-in seed ('ablation', 'round2-rag', 'narrative-stress') or JSON path.",
    )
    parser.add_argument("--api-base", default=None)
    parser.add_argument("--model", default=None)
    args = parser.parse_args(argv)

    raw_file: dict[str, Any] = {}
    if args.config is not None:
        raw_file = json.loads(args.config.read_text(encoding="utf-8"))

    def pick(key: str, env_name: str, cli_val: Any, default: Any) -> Any:
        if cli_val is not None:
            return cli_val
        if env_val := os.environ.get(env_name):
            return int(env_val) if isinstance(default, int) else env_val
        if key in raw_file and raw_file[key] is not None:
            return raw_file[key]
        return default

    return DemoConfig(
        host=str(pick("host", "KVCS_DEMO_HOST", args.host, "127.0.0.1")),
        port=int(pick("port", "KVCS_DEMO_PORT", args.port, 8765)),
        db_path=str(pick("db_path", "KVCS_DEMO_DB", args.db, "")),
        fixture=str(pick("fixture", "KVCS_DEMO_FIXTURE", args.fixture, "ablation")),
        api_base=str(
            pick(
                "api_base",
                "KVCS_DEMO_API_BASE",
                args.api_base,
                os.environ.get("OPENROUTER_API_BASE", ""),
            )
        ),
        model=str(
            pick(
                "model", "KVCS_DEMO_MODEL", args.model, os.environ.get("KVCS_OPENROUTER_MODEL", "")
            )
        ),
    )


def _span(doc_id: str, start: int, text: str) -> dict[str, Any]:
    return {
        "doc_id": doc_id,
        "block_id": "all",
        "char_start": start,
        "char_end": start + len(text),
        "quote_sha256": sha256_hex(text),
        "quote": text,
    }


def _seed_ablation_repo(repo: KvcsRepository) -> str:
    doc_id = "demo:casebook"
    chunks = [
        "Initial sensor baseline reading 10.0 ms recorded on Jan 01.",
        "Derived report D1 imports baseline 10.0 ms into gate timing.",
        "Derived report D2 propagates D1 gate timing to beacon track.",
        "Theory note: alternate calibration Hypothesis H-alpha = 99.9 ms.",
        "Suspect witness entry: Alias left dock at 21:00.",
        "Twin entry: Alias boarded ferry at 21:05.",
        "Chapter 4 early clue: brass key found beside pier.",
        "Chapter 4 late reveal: hidden compartment in trunk.",
        "Post-audit correction replaces baseline reading with 14.5 ms on Feb 01.",
    ]
    pos = 0
    spans: list[dict[str, Any]] = []
    for txt in chunks:
        spans.append(_span(doc_id, pos, txt))
        pos += len(txt) + 1
    full_text = "\n".join(chunks)

    from kvcs_core import GENERIC_PROFILE

    m1_id = GENERIC_PROFILE.mention_id(SourceSpan(**spans[4]), default_doc_id=doc_id)
    m2_id = GENERIC_PROFILE.mention_id(SourceSpan(**spans[5]), default_doc_id=doc_id)
    batches: list[tuple[int, int, str, str, list[GraphOp]]] = [
        (
            1,
            spans[0]["char_end"],
            "scope:main",
            "c1: initial observation",
            [
                GraphOp(
                    OpKind.REGISTER_DOCUMENT,
                    "scope:main",
                    doc_id,
                    {
                        "doc_id": doc_id,
                        "version": "v1",
                        "effective_from": "2025-01-01",
                        "content_sha256": sha256_hex(full_text),
                    },
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:sensor",
                    {"entity_id": "ent:sensor", "entity_type": "OBJECT"},
                ),
                GraphOp(
                    OpKind.ADD_ENTITY,
                    "scope:main",
                    "ent:alias",
                    {"entity_id": "ent:alias", "entity_type": "PERSON"},
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:base_v1",
                    {
                        "assertion_id": "ast:base_v1",
                        "subject_id": "ent:sensor",
                        "predicate": "MEASURED",
                        "object_ref": "10.0 ms",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                        "effective_from": "2025-01-01",
                    },
                    evidence=spans[0],
                ),
            ],
        ),
        (
            2,
            spans[3]["char_end"],
            "scope:main",
            "c2: derived chain, theory scope, and mentions",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:d1",
                    {
                        "assertion_id": "ast:d1",
                        "subject_id": "ent:sensor",
                        "predicate": "DERIVED_1",
                        "object_ref": "10.0 ms gate",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=spans[1],
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:base_v1", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:d2",
                    {
                        "assertion_id": "ast:d2",
                        "subject_id": "ent:sensor",
                        "predicate": "DERIVED_2",
                        "object_ref": "10.0 ms track",
                        "epistemic_status": EpistemicStatus.INFERRED,
                    },
                    evidence=spans[2],
                    premise_refs=(
                        JustificationRef(
                            PremiseKind.ASSERTION, "ast:d1", JustificationRelation.DEPENDS_ON
                        ),
                    ),
                ),
                GraphOp(
                    OpKind.OPEN_SCOPE,
                    "scope:theory",
                    "scope:theory",
                    {
                        "scope_kind": "hypothesis",
                        "parent_scope_id": "scope:main",
                        "title": "Theory",
                    },
                    evidence=spans[3],
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:theory",
                    "ast:hyp_only",
                    {
                        "assertion_id": "ast:hyp_only",
                        "subject_id": "ent:sensor",
                        "predicate": "HYPOTHESIS",
                        "object_ref": "99.9 ms",
                        "epistemic_status": EpistemicStatus.CLAIMED,
                    },
                    evidence=spans[3],
                ),
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m1_id,
                    {
                        "mention_id": m1_id,
                        "surface": "Alias",
                        "mention_kind": "alias",
                        "source_span": spans[4],
                        "entity_id": "ent:alias",
                    },
                ),
                GraphOp(
                    OpKind.ADD_MENTION,
                    "scope:main",
                    m2_id,
                    {
                        "mention_id": m2_id,
                        "surface": "Alias",
                        "mention_kind": "alias",
                        "source_span": spans[5],
                        "entity_id": "ent:alias",
                    },
                ),
            ],
        ),
        (
            3,
            spans[5]["char_end"],
            "scope:main",
            "c3: non-destructive SPLIT_ENTITY",
            [
                GraphOp(
                    OpKind.SPLIT_ENTITY,
                    "scope:main",
                    "ent:alias",
                    {
                        "source_entity_id": "ent:alias",
                        "new_entity_id": "ent:twin",
                        "new_entity_type": "PERSON",
                        "reassigned_mention_ids": [m2_id],
                    },
                    evidence=spans[5],
                )
            ],
        ),
        (
            4,
            spans[6]["char_end"],
            "scope:main",
            "c4a: chapter 4 early clue",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch4_early",
                    {
                        "assertion_id": "ast:ch4_early",
                        "subject_id": "ent:sensor",
                        "predicate": "CLUE",
                        "object_ref": "brass key",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=spans[6],
                )
            ],
        ),
        (
            4,
            spans[7]["char_end"],
            "scope:main",
            "c4b: chapter 4 late reveal",
            [
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:ch4_late",
                    {
                        "assertion_id": "ast:ch4_late",
                        "subject_id": "ent:sensor",
                        "predicate": "SECRET",
                        "object_ref": "hidden compartment",
                        "epistemic_status": EpistemicStatus.OBSERVED,
                    },
                    evidence=spans[7],
                )
            ],
        ),
        (
            5,
            spans[8]["char_end"],
            "scope:main",
            "c5: supersession correction",
            [
                GraphOp(
                    OpKind.TRANSITION_ASSERTION,
                    "scope:main",
                    "ast:base_v1",
                    {"to_status": EpistemicStatus.SUPERSEDED, "reason": "post-audit replacement"},
                    evidence=spans[8],
                ),
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    "ast:base_v2",
                    {
                        "assertion_id": "ast:base_v2",
                        "subject_id": "ent:sensor",
                        "predicate": "MEASURED",
                        "object_ref": "14.5 ms",
                        "epistemic_status": EpistemicStatus.CORROBORATED,
                        "effective_from": "2025-02-01",
                    },
                    evidence=spans[8],
                ),
            ],
        ),
    ]
    for idx, (ord_val, char_end, scope, msg, ops) in enumerate(batches, 1):
        slot = f"seed-{idx}"
        stage = repo.stage_ops(ops, slot=slot)
        if stage.status != "valid":
            raise RuntimeError(f"Demo seed staging error: {stage.rejections}")
        repo.commit(
            message=msg,
            reveal_ordinal=ord_val,
            reveal_char_end=char_end,
            author_kind=AuthorKind.HUMAN,
            author_id="demo-seed",
            primary_scope_id=scope,
            slot=slot,
        )
    return full_text


def _seed_corpus_json_repo(repo: KvcsRepository, path: Path) -> str:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "corpus" in raw:
        items = raw["corpus"]
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValueError("Unsupported JSON fixture structure; expected list or {'corpus': [...]}")

    doc_id = f"demo:{path.stem}"
    ordered = sorted(items, key=lambda r: (int(r.get("ordinal", 1)), str(r.get("id", ""))))
    chunks: list[str] = []
    spans: dict[str, dict[str, Any]] = {}
    pos = 0
    for r in ordered:
        txt = str(r["text"])
        rid = str(r["id"])
        spans[rid] = _span(doc_id, pos, txt)
        chunks.append(txt)
        pos += len(txt) + 1
    full_text = "\n".join(chunks)
    by_ord: dict[int, list[dict[str, Any]]] = {}
    for r in ordered:
        by_ord.setdefault(int(r.get("ordinal", 1)), []).append(r)

    first = True
    for ord_val in sorted(by_ord):
        ops: list[GraphOp] = []
        if first:
            ops.extend(
                [
                    GraphOp(
                        OpKind.REGISTER_DOCUMENT,
                        "scope:main",
                        doc_id,
                        {
                            "doc_id": doc_id,
                            "version": "v1",
                            "content_sha256": sha256_hex(full_text),
                        },
                    ),
                    GraphOp(
                        OpKind.ADD_ENTITY,
                        "scope:main",
                        "ent:corpus",
                        {"entity_id": "ent:corpus", "entity_type": "CONCEPT"},
                    ),
                ]
            )
            first = False
        for r in by_ord[ord_val]:
            rid = str(r["id"])
            ops.append(
                GraphOp(
                    OpKind.ADD_ASSERTION,
                    "scope:main",
                    rid,
                    {
                        "assertion_id": rid,
                        "subject_id": "ent:corpus",
                        "predicate": "RECORDS",
                        "object_ref": rid,
                        "epistemic_status": "CLAIMED",
                    },
                    evidence=spans[rid],
                )
            )
        slot = f"ord-{ord_val}"
        st = repo.stage_ops(ops, slot=slot)
        if st.status != "valid":
            raise RuntimeError(f"Custom corpus seed failed: {st.rejections}")
        max_end = max(spans[str(r["id"])]["char_end"] for r in by_ord[ord_val])
        repo.commit(
            message=f"ordinal {ord_val}",
            reveal_ordinal=ord_val,
            reveal_char_end=max_end,
            author_kind=AuthorKind.HUMAN,
            author_id="demo-seed",
            slot=slot,
        )
    return full_text


class DemoWorkspace:
    """Thread-safe holder over a configurable KVCS SQLite ledger and optional source text."""

    def __init__(self, config: DemoConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._tmp_dir: TemporaryDirectory[str] | None = None
        self._sqlite_path: Path | None = None
        self.source_text: str = ""
        self.load(db_path=config.db_path or None, fixture=config.fixture)

    def close(self) -> None:
        if self._tmp_dir is not None:
            self._tmp_dir.cleanup()
            self._tmp_dir = None
        self._sqlite_path = None

    def _open_repo(self) -> KvcsRepository:
        if self._sqlite_path is None:
            raise RuntimeError("No KVCS database loaded")
        return KvcsRepository.open(self._sqlite_path)

    def load(self, *, db_path: str | None = None, fixture: str = "ablation") -> dict[str, Any]:
        """Load an existing SQLite DB or seed a temporary workspace from a fixture."""
        with self._lock:
            self.close()
            self.source_text = ""
            if db_path:
                p = Path(db_path)
                with KvcsRepository.open(p):
                    pass
                self._sqlite_path = p
                self.config.db_path = str(db_path)
                self.config.fixture = "sqlite-db"
            else:
                self._tmp_dir = TemporaryDirectory()
                sqlite_path = Path(self._tmp_dir.name) / "demo.sqlite"
                with KvcsRepository.init(
                    sqlite_path, work_id="kvcs-demo", edition_key="v1"
                ) as repo:
                    if fixture == "ablation":
                        self.source_text = _seed_ablation_repo(repo)
                    elif fixture == "round2-rag":
                        self.source_text = _seed_corpus_json_repo(
                            repo, Path("fixtures/synthetic/round2-rag/corpus.json")
                        )
                    elif fixture == "narrative-stress":
                        self.source_text = _seed_corpus_json_repo(
                            repo, Path("fixtures/synthetic/narrative-stress/corpus.json")
                        )
                    else:
                        p = Path(fixture)
                        if not p.exists():
                            raise FileNotFoundError(f"Fixture not found: {fixture}")
                        self.source_text = _seed_corpus_json_repo(repo, p)
                self._sqlite_path = sqlite_path
                self.config.db_path = ""
                self.config.fixture = fixture
        return self.metadata()

    def metadata(self) -> dict[str, Any]:
        """Return repository timeline, scope, and configuration metadata (never secrets)."""
        with self._lock, self._open_repo() as repo:
            commits = repo.list_commits()
            scopes = repo.list_scopes()
        ordinals = [c.reveal_ordinal for c in commits]
        char_ends = [c.reveal_char_end for c in commits if c.reveal_char_end is not None]
        cfg = asdict(self.config)
        return {
            "config": cfg,
            "commits": [
                {
                    "commit_id": c.commit_id,
                    "reveal_ordinal": c.reveal_ordinal,
                    "reveal_char_end": c.reveal_char_end,
                    "scope_id": c.primary_scope_id,
                    "message": c.message,
                }
                for c in commits
            ],
            "scopes": scopes,
            "min_ordinal": min(ordinals, default=1),
            "max_ordinal": max(ordinals, default=1),
            "max_char_end": max(char_ends, default=0),
            "has_source_text": bool(self.source_text),
        }

    def state_view(
        self,
        *,
        max_reveal_ordinal: int | None = None,
        max_char_end: int | None = None,
        as_of: str | None = None,
        included_scopes: set[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._open_repo() as repo:
            rev = repo.head_commit().commit_id
            state = project_state(
                repo,
                rev=rev,
                max_reveal_ordinal=max_reveal_ordinal,
                max_char_end=max_char_end,
                as_of=as_of or None,
            )
            assertions_out: list[dict[str, Any]] = []
            for aid, a in sorted(state.assertions.items()):
                if included_scopes is not None and a.get("scope_id") not in included_scopes:
                    continue
                ev = dict(a.get("evidence") or {})
                snippet = ""
                if self.source_text and "char_start" in ev and "char_end" in ev:
                    cs, ce = int(ev["char_start"]), int(ev["char_end"])
                    snippet = self.source_text[cs:ce]
                assertions_out.append({**a, "assertion_id": aid, "snippet": snippet})
            justs = getattr(state, "justifications", {})
            just_list = (
                [j for lst in justs.values() for j in lst]
                if isinstance(justs, dict)
                else list(justs)
            )
            return {
                "rev": state.rev,
                "max_reveal_ordinal": state.max_reveal_ordinal,
                "max_char_end": max_char_end,
                "as_of": state.as_of,
                "state_hash": state.state_hash(),
                "entities": state.entities,
                "mentions": state.mentions,
                "assertions": assertions_out,
                "justifications": just_list,
                "scopes": state.scopes,
                "documents": state.documents,
            }

    def impact_view(
        self,
        *,
        premise_id: str,
        max_reveal_ordinal: int | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._open_repo() as repo:
            return compute_tms_impact_set(
                repo,
                premise_kind="assertion",
                premise_id=premise_id,
                max_reveal_ordinal=max_reveal_ordinal,
            )

    def doctor_view(self) -> dict[str, Any]:
        with self._lock, self._open_repo() as repo:
            return run_doctor(repo).to_dict()

    def export_view(
        self,
        *,
        fmt: str = "state",
        max_reveal_ordinal: int | None = None,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._open_repo() as repo:
            if fmt == "graphpack":
                return export_graphpack_v1(
                    repo,
                    publication=True,
                    max_reveal_ordinal=max_reveal_ordinal,
                    as_of=as_of or None,
                )
            return export_state(
                repo,
                publication=True,
                max_reveal_ordinal=max_reveal_ordinal,
                as_of=as_of or None,
            )


def create_server(workspace: DemoWorkspace) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to *workspace.config*."""

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send_json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
            data = (json.dumps(payload, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)

            def q_int(name: str) -> int | None:
                v = qs.get(name, [""])[0].strip()
                return int(v) if v else None

            def q_str(name: str) -> str | None:
                v = qs.get(name, [""])[0].strip()
                return v or None

            try:
                if parsed.path in {"/", "/index.html"}:
                    html = (_STATIC_DIR / "index.html").read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                elif parsed.path == "/api/config":
                    self._send_json(workspace.metadata())
                elif parsed.path == "/api/state":
                    scopes_raw = q_str("scopes")
                    scopes = set(scopes_raw.split(",")) if scopes_raw else None
                    self._send_json(
                        workspace.state_view(
                            max_reveal_ordinal=q_int("max_reveal_ordinal"),
                            max_char_end=q_int("max_reveal_char"),
                            as_of=q_str("as_of"),
                            included_scopes=scopes,
                        )
                    )
                elif parsed.path == "/api/impact":
                    pid = q_str("premise_id")
                    if not pid:
                        self._send_json({"error": "premise_id required"}, HTTPStatus.BAD_REQUEST)
                        return
                    self._send_json(
                        workspace.impact_view(
                            premise_id=pid,
                            max_reveal_ordinal=q_int("max_reveal_ordinal"),
                        )
                    )
                elif parsed.path == "/api/doctor":
                    self._send_json(workspace.doctor_view())
                elif parsed.path == "/api/export":
                    self._send_json(
                        workspace.export_view(
                            fmt=q_str("format") or "state",
                            max_reveal_ordinal=q_int("max_reveal_ordinal"),
                            as_of=q_str("as_of"),
                        )
                    )
                else:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/load":
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                meta = workspace.load(
                    db_path=body.get("db_path") or None,
                    fixture=str(body.get("fixture") or "ablation"),
                )
                self._send_json(meta)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    return ThreadingHTTPServer((workspace.config.host, workspace.config.port), _Handler)


def main(argv: Sequence[str] | None = None) -> int:
    """Start the configurable KVCS Web visualization server."""
    cfg = load_demo_config(argv)
    ws = DemoWorkspace(cfg)
    srv = create_server(ws)
    host, port = srv.server_address[:2]
    print(f"KVCS demo listening on http://{host}:{port} (fixture={cfg.fixture})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        ws.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
