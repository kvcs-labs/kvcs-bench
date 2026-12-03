# SPDX-License-Identifier: Apache-2.0
"""Probe a frozen numeric importer under meaning-preserving spacing changes."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from kvcs_core import KvcsRepository

from kvcs_bench import standalone_paired as base


def _extract(cards, vocab):
    normalized = []
    offsets = {}
    blocks = {c["id"]: c["text"] for c in cards}
    for c in cards:
        parts = []
        bounds = [0]
        for m in re.finditer(r"[^\S\r\n]+|.", c["text"], flags=re.S):
            parts.append(
                " " if m.group()[0].isspace() and m.group()[0] not in "\r\n" else m.group()
            )
            bounds.append(m.end())
        normalized.append({**c, "text": "".join(parts)})
        offsets[c["id"]] = bounds
    rows, ann, rejected = base.extract(normalized, vocab)
    original_rows = []
    for f in rows:
        start, end = offsets[f.cite][f.start], offsets[f.cite][f.end]
        literal = blocks[f.cite][start:end]
        if re.sub(r"[^\S\r\n]+", " ", literal) != f"{f.value} {f.key.unit}":
            raise ValueError("Reversible anchors failed readback")
        original_rows.append(
            replace(f, start=start, end=end, quote_sha256=base.sha(literal.encode()))
        )
    return original_rows, ann, rejected


def run(*, normalize: bool = False) -> dict:
    """Score the existing frozen questions after altering only value-to-unit separators.

    Returns:
        Counts by condition and domain. An empty import yields an empty native ledger.
    """
    lock = base.read(base.HERE / "freeze.json")
    if base.encoded(base.manifest()) != (base.HERE / "freeze.json").read_bytes():
        raise ValueError("Frozen standalone inputs changed")
    original = base.read(base.ROUND / "corpus.json")
    vocab = base.read(base.HERE / "vocabulary.json")
    facts, _, _ = base.extract(original, vocab)
    spans = {f.cite: f for f in facts}
    if len(spans) != len(original):
        raise ValueError("Original measurements no longer uniquely located")
    results = {}
    for mode, step, space in [
        ("original", 1, " "),
        ("double_every_third", 3, "  "),
        ("nbsp_every_third", 3, "\u00a0"),
        ("all_nbsp", 1, "\u00a0"),
    ]:
        cards = []
        for i, c in enumerate(original):
            f = spans[c["id"]]
            start = f.start + len(f.value)
            text = c["text"]
            if text[start] != " ":
                raise ValueError("Original delimiter mismatch")
            if i % step == 0:
                text = text[:start] + space + text[start + 1 :]
            cards.append({**c, "text": text})
        rows, ann, rejected = (_extract if normalize else base.extract)(cards, vocab)
        decisions = {}
        with (
            TemporaryDirectory() as tmp,
            KvcsRepository.init(
                Path(tmp) / "ledger.sqlite", work_id="spacing", edition_key="v1"
            ) as repo,
        ):
            if rows:
                base.build(repo, rows, ann, cards)
            for h in sorted({p["horizon"] for p in lock["plans"]}):
                view = base.project(repo, h)
                control = base.table(rows, ann, h, True)
                for p in lock["plans"]:
                    if p["horizon"] != h:
                        continue
                    key = base.Key(**p["key"])
                    a = base.answer(key, view)
                    if a != base.answer(key, control):
                        raise ValueError("Table differs on identical input")
                    decisions[p["task"]] = a
        # Only after all decisions are fixed, access the scoring side of the fixture.
        refs = base.read(base.ROUND / "gold.json")["tasks"]
        groups = {}
        for task, answer in decisions.items():
            d, _, expected, expected_cite = refs[task]
            pred = answer["value"]
            good = pred == expected and answer["cite"] == expected_cite
            for k in ("overall", d):
                counts = groups.setdefault(
                    k, Counter(n=0, correct=0, correct_abstain=0, false_abstain=0, false_number=0)
                )
                counts.update(
                    n=1,
                    correct=int(good),
                    correct_abstain=int(good and pred == "ABSTAIN"),
                    false_abstain=int(pred == "ABSTAIN" and expected != "ABSTAIN"),
                    false_number=int(pred != "ABSTAIN" and not good),
                )
        results[mode] = {
            "changed_cards": sum(a != b for a, b in zip(cards, original, strict=True)),
            "imported_facts": len(rows),
            "rejections": len(rejected),
            "groups": groups,
        }
    return {
        "experiment": "standalone-spacing-normalized-v1" if normalize else "standalone-spacing-v1",
        "cases": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", required=True, type=Path)
    parser.add_argument("--normalize", action="store_true")
    args = parser.parse_args()
    result = run(normalize=args.normalize)
    with args.json.open("x", encoding="utf-8") as output:
        json.dump(result, output, sort_keys=True, indent=2)
        output.write("\n")
