# SPDX-License-Identifier: LicenseRef-Proprietary
"""Score previously written predictions. No dependency on the inference module or KVCS."""

import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROUND = Path("fixtures/synthetic/round2-rag")
HERE = Path("fixtures/synthetic/standalone-paired")
PRED = Path("reports/standalone-paired-predictions.json")
OUT = Path("reports/standalone-paired.json")
ARMS = ("kvcs", "table", "no_dependencies")
MODES = ("curated", "text_rules")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def counts(rows):
    cols = (
        "correct",
        "numeric_with_citation",
        "value_only_correct",
        "correct_abstention",
        "false_abstention",
        "false_answer",
        "wrong_answer_on_numeric",
        "stale",
        "future",
    )
    return {"n": len(rows), **{c: sum(r[c] for r in rows) for c in cols}}


def check_span(result, unit, cards):
    value, cite = result["value"], result["cite"]
    if value == "ABSTAIN":
        return cite is None and "span" not in result
    if cite not in cards:
        return False
    ev = result["span"]
    text = cards[cite]["text"]
    start, end = ev["char_start"], ev["char_end"]
    literal = text[start:end]
    return (
        ev["doc_id"] == "round2-notebook"
        and ev["block_id"] == cite
        and 0 <= start < end <= len(text)
        and literal == f"{value} {unit}"
        and ev["quote_sha256"] == digest(literal.encode())
    )


def score():
    original = read(ROUND / "freeze.json")["manifest"]["input_sha256"]
    for name in ("gold", "corpus", "questions", "annotations"):
        if digest((ROUND / f"{name}.json").read_bytes()) != original[name]:
            raise ValueError(f"Frozen input changed: {name}")
    pred = read(PRED)
    lock = HERE / "freeze.json"
    if pred["freeze_sha256"] != digest(lock.read_bytes()):
        raise ValueError("Predictions and plan freeze differ")
    plans = {p["task"]: p for p in read(lock)["plans"]}
    cards = {c["id"]: c for c in read(ROUND / "corpus.json")}
    gold = read(ROUND / "gold.json")
    tasks = gold["tasks"]
    pairs = Counter((r["mode"], r["task"]) for r in pred["rows"])
    if pairs != Counter((m, q) for m in MODES for q in tasks) or set(tasks) != set(plans):
        raise ValueError("Missing, duplicate, or unexpected paired task")
    rows = []
    differences = Counter()
    for r in pred["rows"]:
        q, h, mode = r["task"], r["horizon"], r["mode"]
        if plans[q]["horizon"] != h or set(r["outputs"]) != set(ARMS):
            raise ValueError("Invalid arm set or horizon")
        differences[mode] += r["outputs"]["kvcs"] != r["outputs"]["table"]
        domain, category, expected, anchor = tasks[q]
        for arm, output in r["outputs"].items():
            val, cite = output["value"], output["cite"]
            if not check_span(output, plans[q]["key"]["unit"], cards):
                raise ValueError(f"Unsupported measurement span: {mode}/{arm}/{q}")
            abstain, gold_abstain = val == "ABSTAIN", expected == "ABSTAIN"
            numeric = not abstain and not gold_abstain and Decimal(val) == Decimal(expected)
            correct = (numeric or (abstain and gold_abstain)) and cite == anchor
            mentioned = {
                i
                for i, v in gold["numeric_anchors"].items()
                if not abstain and Decimal(v) == Decimal(val)
            }
            if cite is not None:
                mentioned.add(cite)
            rows.append(
                {
                    "mode": mode,
                    "arm": arm,
                    "task": q,
                    "horizon": h,
                    "category": category,
                    "domain": domain,
                    "value": val,
                    "citation": cite,
                    "expected": expected,
                    "expected_citation": anchor,
                    "correct": correct,
                    "numeric_with_citation": numeric and cite == anchor,
                    "value_only_correct": numeric,
                    "correct_abstention": abstain and gold_abstain,
                    "false_abstention": abstain and not gold_abstain,
                    "false_answer": not abstain and gold_abstain,
                    "wrong_answer_on_numeric": not abstain and not gold_abstain and not correct,
                    "stale": any(h >= gold["unsafe_from"].get(i, float("inf")) for i in mentioned),
                    "future": any(cards[i]["ordinal"] > h for i in mentioned),
                }
            )
    summaries = {}
    for mode in MODES:
        for arm in ARMS:
            group = [r for r in rows if r["mode"] == mode and r["arm"] == arm]
            by_category = defaultdict(list)
            for r in group:
                by_category[r["category"]].append(r)
            summaries[f"{mode}/{arm}"] = {
                "total": counts(group),
                "categories": {k: counts(v) for k, v in by_category.items()},
                "failures": [r["task"] for r in group if not r["correct"]],
            }
    annotations = read(ROUND / "annotations.json")
    edges = {}
    for kind in ("depends", "supersedes"):
        given = set(map(tuple, annotations[kind]))
        inferred = set(map(tuple, pred["imports"]["text_rules"]["edges"][kind]))
        edges[kind] = {
            "matched": len(given & inferred),
            "missing": sorted(given - inferred),
            "extra": sorted(inferred - given),
        }
    return {
        "gold_sha256": original["gold"],
        "freeze_sha256": pred["freeze_sha256"],
        "predictions_sha256": digest(PRED.read_bytes()),
        "scorer_sha256": digest(Path(__file__).read_bytes()),
        "kvcs_vs_table_full_output_differences": dict(differences),
        "summaries": summaries,
        "text_edge_audit": edges,
        "decisions": rows,
    }


if __name__ == "__main__":
    OUT.write_text(json.dumps(score(), indent=2, sort_keys=True, allow_nan=False) + "\n")
