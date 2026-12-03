# SPDX-License-Identifier: Apache-2.0
"""Frozen standalone KVCS query-boundary pilot: no retrieval or generation."""

import argparse
import hashlib
import json
import re
import statistics
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import kvcs_core
from kvcs_core import GraphOp, KvcsRepository, OpKind, project_state, run_doctor

FIXTURE = Path("fixtures/synthetic/standalone-boundaries")
PIN = "60a5a94c15b3d4a683a6bec527ef20cc77444bfb"
SCOPE = "scope:main"
METRICS = {
    "displacement": "offset_um",
    "offset": "offset_um",
    "period": "cycle_ms",
    "cycle time": "cycle_ms",
}
METRIC = r"(?P<metric>displacement|offset|period|cycle time)"
STATION = r"(?P<station>[a-z0-9 -]+?)"
DAY = r"(?P<day>\d{4}-\d{2}-\d{2})"
REV = r"(?P<rev>R\d+)"
NOTICE = r"(?P<notice>\d+)"
CITE = r"(?: Please cite (?P<cite>B\d+)\.)?"
FRAMES = [
    re.compile(x + CITE, re.IGNORECASE | re.ASCII)
    for x in (
        rf"In release {REV} through notice {NOTICE}, what was the {METRIC} at {STATION} on {DAY}\?",
        rf"As of notice {NOTICE} in release {REV}, give me the {METRIC} for {STATION} on {DAY}\.",
    )
]


@dataclass(frozen=True)
class Key:
    rev: str
    through: int
    on: str
    station: str
    metric: str
    cite: str | None = None


def route(text, stations, revisions):
    """Full-match a public frame; ground a referent only through public inventory fields."""
    for frame in FRAMES:
        if match := frame.fullmatch(text.strip()):
            break
    else:
        return None, "unsupported_language"
    fields = match.groupdict()
    referent = fields["station"].casefold()
    field, name = "name", referent
    if landmark := re.fullmatch(r"the (?:gauge|dial) (?:by|beside) the (.+)", referent):
        field, name = "landmark", landmark[1]
    elif site := re.fullmatch(r"the (?:gauge|dial) in (.+)", referent):
        field, name = "site", site[1]
    matches = [s["key"] for s in stations if s[field].casefold() == name]
    if not matches:
        return None, "unknown_reference"
    if len(matches) > 1:
        return None, "ambiguous_reference"
    rev = fields["rev"].upper()
    if rev not in revisions:
        return None, "unknown_release"
    try:
        day = date.fromisoformat(fields["day"]).isoformat()
    except ValueError:
        return None, "invalid_date"
    return Key(
        rev,
        int(fields["notice"]),
        day,
        matches[0],
        METRICS[fields["metric"].lower()],
        fields["cite"].upper() if fields["cite"] else None,
    ), "resolved"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def anchor(doc, note):
    return {
        "doc_id": doc,
        "block_id": note["id"],
        "char_start": 0,
        "char_end": len(note["text"]),
        "quote_sha256": sha(note["text"].encode()),
    }


def outcome(status, value=None, evidence=()):
    return {
        "status": status,
        "value": value,
        "evidence": sorted(evidence, key=lambda e: e["block_id"]),
    }


def decide(key, candidates, stations):
    """One explicit presentation policy on both sets of active observations."""
    if key.station not in stations:
        return outcome("unknown_reference")
    if not candidates:
        return outcome("no_observation")
    values = {v for v, _ in candidates}
    refs = {e["block_id"]: e for _, e in candidates}
    if len(values) > 1:
        return outcome("conflict", evidence=refs.values())
    if key.cite and key.cite not in refs:
        return outcome("unsupported_citation")
    return outcome("answer", values.pop(), [refs[key.cite]] if key.cite else refs.values())


def plain_query(events, key):
    """Replay the original event list directly; no KVCS objects or projection output."""
    active = {}
    for release in events["releases"]:
        if release["notice"] <= key.through:
            for note in release["notes"]:
                for retired in note.get("retire", []):
                    del active[retired]
                for aid, station, metric, value, start, end in note["observations"]:
                    active[aid] = station, metric, value, start, end, note
        if release["rev"] == key.rev:
            break
    else:
        raise ValueError(f"Unknown revision: {key.rev}")
    visible = [
        (value, anchor(events["document"], note))
        for station, metric, value, start, end, note in active.values()
        if station == key.station
        and metric == key.metric
        and start <= key.on
        and (end is None or key.on < end)
    ]
    return decide(key, visible, {s["key"] for s in events["stations"]})


def ingest(repo, events):
    doc = events["document"]

    def seal(ops, ordinal):
        staged = repo.stage_ops(ops)
        if not staged.ok:
            raise ValueError(f"Invalid synthetic operation batch: {staged}")
        return repo.commit(
            message="Append instrument register",
            reveal_ordinal=ordinal,
            author_kind="deterministic",
        ).commit_id

    setup = [GraphOp(OpKind.REGISTER_DOCUMENT, SCOPE, doc, {"doc_id": doc, "version": "v1"})]
    setup.extend(
        GraphOp(OpKind.ADD_ENTITY, SCOPE, s["key"], {"entity_type": "CONCEPT"})
        for s in events["stations"]
    )
    seal(setup, 0)
    revisions, blocks = {}, {}
    for release in events["releases"]:
        ops = []
        for note in release["notes"]:
            blocks[note["id"]] = note["text"]
            evidence = anchor(doc, note)
            for retired in note.get("retire", []):
                ops.append(
                    GraphOp(
                        OpKind.TRANSITION_ASSERTION,
                        SCOPE,
                        retired,
                        {
                            "assertion_id": retired,
                            "to_status": "SUPERSEDED",
                            "reason": "Recalibration",
                        },
                        evidence=evidence,
                    )
                )
            for aid, station, metric, value, start, end in note["observations"]:
                ops.append(
                    GraphOp(
                        OpKind.ADD_ASSERTION,
                        SCOPE,
                        aid,
                        {
                            "subject_id": station,
                            "predicate": "RECORDS",
                            "object_ref": metric,
                            "qualifier": {"value": value},
                            "epistemic_status": "CLAIMED",
                            "effective_from": start,
                            "effective_to": end,
                        },
                        evidence=evidence,
                    )
                )
        revisions[release["rev"]] = seal(ops, release["notice"])
    doctor = run_doctor(repo, block_texts=blocks)
    if not doctor.ok:
        raise ValueError(f"Invalid KVCS register: {doctor.violations}")
    return revisions, doctor.to_dict()


def native_query(repo, revisions, key):
    state = project_state(
        repo, rev=revisions[key.rev], max_reveal_ordinal=key.through, as_of=key.on
    )
    visible = [
        (a["qualifier"]["value"], a["evidence"])
        for a in state.assertions.values()
        if a["subject_id"] == key.station
        and a["predicate"] == "RECORDS"
        and a["object_ref"] == key.metric
        and a["epistemic_status"] == "CLAIMED"
    ]
    return decide(key, visible, state.entities)


def verify_freeze(root):
    manifest = json.loads((root / "freeze.json").read_bytes())
    files = {"events.json", "requests.json", "typed.json", "gold.json", "PROVENANCE.md"}
    if set(manifest["sha256"]) != files:
        raise ValueError("Incomplete input freeze")
    for name, expected in manifest["sha256"].items():
        if sha((root / name).read_bytes()) != expected:
            raise ValueError(f"Freeze mismatch: {name}")
    return manifest


def kernel_pin():
    source = Path(kvcs_core.__file__).resolve()
    root = source.parents[2]
    git = ["git", "-C", str(root)]
    rev = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output([*git, "status", "--porcelain", "--untracked-files=all"])
    is_descendant = (
        rev == PIN
        or subprocess.run(
            [*git, "merge-base", "--is-ancestor", PIN, rev],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    if source != root / "src/kvcs_core/__init__.py" or not is_descendant or dirty:
        raise RuntimeError(
            f"Require clean local kvcs-core checkout at or descending from {PIN}; got {rev}"
        )
    return rev


def score(result, expected, doc, texts):
    """Require the intended block AND the full resolvable immutable span for every citation."""
    _, status, value, blocks = expected
    evidence = result["evidence"]
    ids = [e["block_id"] for e in evidence]
    bad_refs = 0
    for e in evidence:
        text = texts.get(e["block_id"])
        if (
            e["block_id"] not in blocks
            or text is None
            or e["doc_id"] != doc
            or (e["char_start"], e["char_end"]) != (0, len(text))
            or e["quote_sha256"] != hashlib.sha256(text.encode()).hexdigest()
        ):
            bad_refs += 1
    exact = (result["status"], result["value"], ids) == (status, value, sorted(blocks))
    return {
        "answer_exact": exact and bad_refs == 0,
        "unsupported_refs": bad_refs,
        "unsupported_scalar": result["value"] is not None
        and (status != "answer" or result["value"] != value or not evidence or bad_refs > 0),
    }


def summarize(rows):
    routed = [r for r in rows if r["routed"]]
    intents = [r for r in rows if r["has_key_intent"]]
    categories = {}
    for r in rows:
        c = categories.setdefault(r["category"], Counter())
        c.update(total=1, routed=int(r["routed"]), correct=int(r["correct"]))
    return {
        "requests": len(rows),
        "routed": len(routed),
        "key_intents": len(intents),
        "exact_keys_on_intents": sum(r["key_exact"] for r in intents),
        "correct_on_routed": sum(r["correct"] for r in routed),
        "end_to_end_correct": sum(r["correct"] for r in rows),
        "unrouted_key_intents": sum(not r["routed"] for r in intents),
        "route_refusals": dict(Counter(r["routing"] for r in rows if not r["routed"])),
        "routed_outcomes": dict(Counter(r["result"]["status"] for r in routed)),
        "unsupported_refs": sum(r["unsupported_refs"] for r in rows),
        "unsupported_scalars": sum(r["unsupported_scalar"] for r in rows),
        "median_query_us_on_routed": statistics.median(r["query_us"] for r in routed)
        if routed
        else None,
        "by_category": categories,
    }


def run(root=FIXTURE):
    manifest = verify_freeze(root)
    revision = kernel_pin()

    def load(stem):
        return json.loads((root / f"{stem}.json").read_bytes())

    events, typed, requests = load("events"), load("typed"), load("requests")
    # The resolver receives only descriptors, revision labels and the prose itself.
    keys = {i: Key(**v) for i, v in typed.items()}
    revision_labels = {r["rev"] for r in events["releases"]}
    routes = {}
    for i, text in requests.items():
        start = perf_counter_ns()
        key, reason = route(text, events["stations"], revision_labels)
        routes[i] = (key, reason, (perf_counter_ns() - start) / 1000)
    with (
        TemporaryDirectory() as tmp,
        KvcsRepository.init(Path(tmp) / "register.db", work_id="dial", edition_key="v1") as repo,
    ):
        revs, doctor = ingest(repo, events)
        rows = []
        for mode, inputs in (
            ("typed", {i: (k, "typed", None) for i, k in keys.items()}),
            ("natural", routes),
        ):
            for i, (key, reason, route_us) in inputs.items():
                for store in ("kvcs", "plain"):
                    if key is None:
                        result, query_us = outcome(reason), None
                    else:
                        start = perf_counter_ns()
                        result = (
                            native_query(repo, revs, key)
                            if store == "kvcs"
                            else plain_query(events, key)
                        )
                        query_us = (perf_counter_ns() - start) / 1000
                    rows.append(
                        {
                            "id": i,
                            "store": store,
                            "mode": mode,
                            "routing": reason,
                            "routed": key is not None,
                            "key": asdict(key) if key else None,
                            "result": result,
                            "route_us": route_us,
                            "query_us": query_us,
                        }
                    )

    # Score only after all predictions exist. No gold input goes to either answer path.
    gold = load("gold")
    if gold["typed"].keys() != keys.keys() or gold["natural"].keys() != requests.keys():
        raise ValueError("Case IDs differ between gold and inputs")
    texts = {n["id"]: n["text"] for r in events["releases"] for n in r["notes"]}
    for row in rows:
        i = row["id"]
        if row["mode"] == "natural":
            category, intent, refusal = gold["natural"][i]
        else:
            category, intent, refusal = gold["typed"][i][0], i, None
        expected = gold["typed"][intent] if intent else [category, refusal, None, []]
        key_exact = row["key"] == (asdict(keys[intent]) if intent else None)
        row.update(score(row["result"], expected, events["document"], texts))
        row.update(
            category=category,
            intended_key_id=intent,
            has_key_intent=intent is not None,
            key_exact=key_exact,
            correct=key_exact and row["answer_exact"],
        )
    summary = {
        s: {
            m: summarize([r for r in rows if (r["store"], r["mode"]) == (s, m)])
            for m in ("typed", "natural")
        }
        for s in ("kvcs", "plain")
    }
    return {
        "freeze": manifest,
        "kvcs_core_commit": revision,
        "doctor": doctor,
        "revisions_in_this_run": revs,
        "summary": summary,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.fixture)
    args.json.write_text(json.dumps(report, indent=2) + "\n")
    for store, modes in report["summary"].items():
        for mode, stats in modes.items():
            print(
                f"{store} {mode}: {stats['routed']}/{stats['requests']} routed; "
                f"{stats['correct_on_routed']}/{stats['routed']} correct on routed"
            )


if __name__ == "__main__":
    main()
