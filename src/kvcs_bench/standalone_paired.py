# SPDX-License-Identifier: LicenseRef-Proprietary
"""Offline structured-query experiment on the frozen Round 2 development corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import kvcs_core
from kvcs_core import (
    GraphOp,
    JustificationRef,
    KvcsRepository,
    OpKind,
    PremiseKind,
    compute_tms_impact_set,
    project_state,
    run_doctor,
)

ROUND = Path("fixtures/synthetic/round2-rag")
HERE = Path("fixtures/synthetic/standalone-paired")
PRED = Path("reports/standalone-paired-predictions.json")
ARMS = ("kvcs", "table", "no_dependencies")
MODES = ("curated", "text_rules")
type Row = dict[str, Any]


def read(path: Path) -> Any:
    return json.loads(path.read_bytes())


def encoded(data: Any) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def norm(text: str) -> str:
    return " " + " ".join(re.findall(r"[a-z0-9/]+", text.casefold())) + " "


def labels(text: str, aliases: dict[str, list[str]]) -> list[str]:
    words = norm(text)
    return sorted(k for k, phrases in aliases.items() if any(norm(p) in words for p in phrases))


def sole(items: list[str], field: str) -> str:
    if len(items) != 1:
        raise ValueError(f"Expected one {field}, found {len(items)}")
    return items[0]


@dataclass(frozen=True)
class Key:
    site: str
    subject: str
    measurement: str
    unit: str
    conditions: tuple[str, ...]

    def matches(self, other: Key) -> bool:
        return (
            self.site == other.site
            and self.subject == other.subject
            and self.measurement == other.measurement
            and self.unit == other.unit
            and set(self.conditions) <= set(other.conditions)
        )


def plan(text: str, vocab: Row) -> Key:
    """Compile referents only. No task ID, horizon, cards, relations, or labels are inputs."""
    words = norm(text)
    sites = [s for s in vocab["sites"] if norm(s) in words]
    names = [(s, n) for s, names in vocab["sites"].items() for n in names if norm(n) in words]
    if len(names) != 1 or (sites and sites != [names[0][0]]):
        raise ValueError("Ambiguous query site or subject")
    site, subject = names[0]
    metric = sole(labels(text, vocab["measurement_aliases"]), "measurement")
    unit = sole([u for u in vocab["units"] if norm(u) in words], "unit")
    return Key(site, subject, metric, unit, tuple(labels(text, vocab["condition_aliases"])))


@dataclass(frozen=True)
class Fact:
    key: Key
    value: str
    release: int
    cite: str
    start: int
    end: int
    quote_sha256: str

    def anchor(self) -> Row:
        return {
            "doc_id": "round2-notebook",
            "block_id": self.cite,
            "char_start": self.start,
            "char_end": self.end,
            "quote_sha256": self.quote_sha256,
        }


def fact(card: Row, key: Key, value: str) -> Fact:
    literal = f"{value} {key.unit}"
    matches = list(re.finditer(r"(?<![\w.+-])" + re.escape(literal) + r"\b", card["text"]))
    if len(matches) != 1 or norm(key.subject) not in norm(card["text"]):
        raise ValueError("Unanchored source measurement or subject")
    return Fact(key, value, card["ordinal"], card["id"], *matches[0].span(), sha(literal.encode()))


def curate(cards: list[Row], vocab: Row, rows: list[list]) -> list[Fact]:
    by_id = {c["id"]: c for c in cards}
    if len(by_id) != len(rows) or {r[0] for r in rows} != set(by_id):
        raise ValueError("Curated import must cover the corpus exactly once")
    facts = []
    for cite, subject, metric, cond, value, unit in rows:
        card = by_id[cite]
        site = sole([s for s in vocab["sites"] if norm(s) in norm(card["text"])], "site")
        if (
            subject not in vocab["sites"][site]
            or metric not in vocab["measurement_aliases"]
            or unit not in vocab["units"]
            or set(cond) - vocab["condition_aliases"].keys()
        ):
            raise ValueError("Curated measurement outside supplied schema")
        facts.append(fact(card, Key(site, subject, metric, unit, tuple(sorted(cond))), value))
    return facts


def extract(cards: list[Row], vocab: Row) -> tuple[list[Fact], Row, list[Row]]:
    """Read literal values, bind names by local mention, infer edges from lexical cues."""
    units = "|".join(map(re.escape, vocab["units"]))
    pattern = re.compile(rf"(?<![\w.])([+-]?\d+(?:\.\d+)?) ({units})\b")
    facts: list[Fact] = []
    ann = {"depends": [], "supersedes": []}
    rejected = []
    for card in sorted(cards, key=lambda c: c["ordinal"]):
        text = card["text"]
        try:
            matches = list(pattern.finditer(text))
            if len(matches) != 1:
                raise ValueError("nonunique numeric measurement")
            m = matches[0]
            site = sole([s for s in vocab["sites"] if norm(s) in norm(text)], "site")
            before = text[: m.start()]
            sentence = re.split(r"[.!?;]\s+", before)[-1]
            names = [n for n in vocab["sites"][site] if norm(n) in norm(text)]
            local = [n for n in names if norm(n) in norm(sentence)]
            if not names:
                raise ValueError("no recognized specimen")
            subject = (
                max(local, key=lambda n: norm(sentence).rindex(norm(n)))
                if local
                else min(names, key=lambda n: norm(text).index(norm(n)))
            )
            metrics = labels(sentence, vocab["measurement_aliases"]) or labels(
                text, vocab["measurement_aliases"]
            )
            key = Key(
                site,
                subject,
                sole(metrics, "measurement"),
                m[2],
                tuple(labels(text, vocab["condition_aliases"])),
            )
            row = fact(card, key, m[1])
        except ValueError as exc:
            rejected.append({"source": card["id"], "reason": str(exc)})
            continue
        # Only earlier releases can be premises; tied latest mentions are ambiguous.
        prior = [f for f in facts if f.release < row.release and f.key.site == site]
        replacement = any(norm(p) in norm(text) for p in vocab["replacement_cues"])
        independent = any(norm(p) in norm(text) for p in vocab["independence_cues"])
        dependency = any(norm(p) in norm(text) for p in vocab["dependency_cues"])
        if replacement:
            candidates = [
                f
                for f in prior
                if f.key.subject == subject
                and f.key.measurement == key.measurement
                and f.key.unit == key.unit
            ]
            edge_kind = "supersedes"
        elif dependency and not independent:
            candidates = [f for f in prior if f.key.subject in names and f.key.subject != subject]
            edge_kind = "depends"
        else:
            candidates = []
            edge_kind = "depends"
        if candidates:
            latest = max(f.release for f in candidates)
            best = [f for f in candidates if f.release == latest]
            if len(best) == 1:
                ann[edge_kind].append([best[0].cite, row.cite])
            else:
                rejected.append({"source": row.cite, "reason": f"ambiguous {edge_kind} edge"})
        facts.append(row)
    return facts, ann, rejected


def build(repo: KvcsRepository, facts: list[Fact], ann: Row, cards: list[Row]) -> None:
    blocks = {c["id"]: c["text"] for c in cards}
    by_id = {f.cite: f for f in facts}
    ops: dict[int, list[GraphOp]] = defaultdict(list)
    scope = "scope:main"
    doc = "round2-notebook"
    ops[min(f.release for f in facts)].append(
        GraphOp(OpKind.REGISTER_DOCUMENT, scope, doc, {"doc_id": doc, "version": "1"})
    )
    seen = set()
    premises: dict[str, list[JustificationRef]] = defaultdict(list)
    for a, b in ann["depends"] + ann["supersedes"]:
        if by_id[a].release >= by_id[b].release:
            raise ValueError("An edge requires a strictly earlier premise")
    for a, b in ann["depends"]:
        premises[b].append(JustificationRef(PremiseKind.ASSERTION, a))
    for f in sorted(facts, key=lambda f: f.release):
        k = f.key
        batch = ops[f.release]
        context = {
            **f.anchor(),
            "char_start": 0,
            "char_end": len(blocks[f.cite]),
            "quote_sha256": sha(blocks[f.cite].encode()),
        }
        subject_id = f"{k.site}:{k.subject}"
        if subject_id not in seen:
            batch.append(
                GraphOp(OpKind.ADD_ENTITY, scope, subject_id, {"entity_type": "CONCEPT"}, context)
            )
            seen.add(subject_id)
        payload = {
            "subject_id": subject_id,
            "predicate": k.measurement,
            "object_ref": f.value,
            "epistemic_status": "CLAIMED",
            "qualifier": {
                "unit": k.unit,
                "conditions": k.conditions,
                "measurement_span": f.anchor(),
            },
        }
        batch.append(
            GraphOp(
                OpKind.ADD_ASSERTION,
                scope,
                f.cite,
                payload,
                context,
                premise_refs=tuple(premises[f.cite]),
            )
        )
    for old, new in ann["supersedes"]:
        corrected = by_id[new]
        anchor = {
            **corrected.anchor(),
            "char_start": 0,
            "char_end": len(blocks[new]),
            "quote_sha256": sha(blocks[new].encode()),
        }
        ops[corrected.release].append(
            GraphOp(
                OpKind.TRANSITION_ASSERTION,
                scope,
                old,
                {"assertion_id": old, "to_status": "SUPERSEDED", "reason": "Source correction"},
                anchor,
            )
        )
    for release, batch in sorted(ops.items()):
        staged = repo.stage_ops(batch)
        if not staged.ok:
            raise RuntimeError(f"KVCS rejected release {release}: {staged.rejections}")
        repo.commit(message=f"Release {release}", reveal_ordinal=release)
    result = run_doctor(repo, block_texts=blocks)
    if not result.ok:
        raise RuntimeError(f"KVCS doctor failed: {result}")


def project(repo: KvcsRepository, horizon: int) -> list[Fact]:
    state = project_state(repo, max_reveal_ordinal=horizon)
    retired = {i for i, a in state.assertions.items() if a["epistemic_status"] == "SUPERSEDED"}
    excluded = retired.copy()
    for i in retired:
        impact = compute_tms_impact_set(
            repo, premise_kind="assertion", premise_id=i, max_reveal_ordinal=horizon
        )
        excluded.update(impact["affected_assertion_ids"])
    rows = []
    for i, a in state.assertions.items():
        if i in excluded:
            continue
        q = a["qualifier"]
        ev = q["measurement_span"]
        if ev["block_id"] != a["evidence"]["block_id"]:
            raise ValueError("Projected value and assertion cite different blocks")
        site, name = a["subject_id"].split(":", 1)
        k = Key(site, name, a["predicate"], q["unit"], tuple(q["conditions"]))
        rows.append(
            Fact(
                k,
                a["object_ref"],
                a["reveal_ordinal"],
                ev["block_id"],
                ev["char_start"],
                ev["char_end"],
                ev["quote_sha256"],
            )
        )
    return rows


def table(facts: list[Fact], ann: Row, h: int, dependencies: bool) -> list[Fact]:
    visible = {f.cite: f for f in facts if f.release <= h}
    queue = deque(old for old, new in ann["supersedes"] if new in visible)
    children = defaultdict(list)
    if dependencies:
        for a, b in ann["depends"]:
            if b in visible:
                children[a].append(b)
    removed = set()
    while queue:
        node = queue.popleft()
        if node not in removed:
            removed.add(node)
            queue.extend(children[node])
    return [f for i, f in visible.items() if i not in removed]


def answer(key: Key, rows: Iterable[Fact]) -> Row:
    matches = [f for f in rows if key.matches(f.key)]
    if len(matches) != 1:
        return {"value": "ABSTAIN", "cite": None, "reason": "ambiguous" if matches else "absent"}
    row = matches[0]
    return {"value": row.value, "cite": row.cite, "span": row.anchor()}


def manifest() -> Row:
    original = read(ROUND / "freeze.json")["manifest"]["input_sha256"]
    pins = {}
    for name in ("questions", "corpus", "annotations", "protocol"):
        pins[name] = sha((ROUND / f"{name}.json").read_bytes())
        if original[name] != pins[name]:
            raise ValueError(f"Round 2 input differs from its freeze: {name}")
    core = Path(kvcs_core.__file__).resolve().parent
    revision = subprocess.check_output(
        ["git", "-C", str(core), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != read(ROUND / "protocol.json")["core_revision"] or subprocess.check_output(
        ["git", "-C", str(core), "status", "--porcelain", "--", "."]
    ):
        raise ValueError("Expected unmodified pinned KVCS core checkout")
    inputs = {name: sha((HERE / name).read_bytes()) for name in ("vocabulary.json", "curated.json")}
    vocab = read(HERE / "vocabulary.json")
    plans = [
        {"task": task, "horizon": h, "key": asdict(plan(text, vocab))}
        for task, h, text in read(ROUND / "questions.json")
    ]
    return {
        "original": pins,
        "core_revision": revision,
        "inputs": inputs,
        "plans": plans,
        "implementation": sha(Path(__file__).read_bytes()),
    }


def freeze() -> None:
    # Exclusive creation: subsequent executions verify, never refresh, the experiment lock.
    data = encoded(manifest())
    with (HERE / "freeze.json").open("xb") as out:
        out.write(data)


def predict() -> Row:
    lock = HERE / "freeze.json"
    if encoded(manifest()) != lock.read_bytes():
        raise ValueError("Standalone freeze mismatch")
    cards = read(ROUND / "corpus.json")
    vocab = read(HERE / "vocabulary.json")
    plans = read(lock)["plans"]
    rows = []
    imports = {}
    for mode in MODES:
        if mode == "curated":
            facts = curate(cards, vocab, read(HERE / "curated.json"))
            ann, rejected = read(ROUND / "annotations.json"), []
        else:
            facts, ann, rejected = extract(cards, vocab)
        imports[mode] = {
            "facts": len(facts),
            "edges": ann,
            "rejected": rejected,
            "measurements": [asdict(f) for f in facts],
        }
        with (
            TemporaryDirectory() as tmp,
            KvcsRepository.init(
                Path(tmp) / "ledger.sqlite", work_id="round2", edition_key="paired"
            ) as repo,
        ):
            build(repo, facts, ann, cards)
            for h in sorted({p["horizon"] for p in plans}):
                views = (project(repo, h), table(facts, ann, h, True), table(facts, ann, h, False))
                for p in plans:
                    if p["horizon"] == h:
                        key = Key(**p["key"])
                        rows.append(
                            {
                                "task": p["task"],
                                "horizon": h,
                                "mode": mode,
                                "outputs": {
                                    a: answer(key, v) for a, v in zip(ARMS, views, strict=True)
                                },
                            }
                        )
    return {"freeze_sha256": sha(lock.read_bytes()), "imports": imports, "rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["freeze", "predict"])
    args = parser.parse_args()
    if args.action == "freeze":
        freeze()
    else:
        PRED.write_bytes(encoded(predict()))


if __name__ == "__main__":
    main()
