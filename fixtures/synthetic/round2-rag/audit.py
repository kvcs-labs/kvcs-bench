# SPDX-License-Identifier: LicenseRef-Proprietary
"""Post-run diagnostics: compare stored answer/citation fields without calling either model."""

import argparse
import json
from decimal import Decimal
from itertools import combinations
from pathlib import Path

from kvcs_bench import round2_rag as rag


def audit(report):
    data = rag.inputs()
    cards = {row["id"]: row for row in data["corpus"]}
    gold = data["gold"]
    questions = {q: (h, text) for q, h, text in data["questions"]}
    records = {k: rag.Record(**r) for k, r in cards.items()}
    decisions = []
    proof = {}
    seen = {}
    for row in report["decisions"]:
        q, arm = row["task"], row["arm"]
        h, text = questions[q]
        req = rag.request(
            report["answer_alias"], data["protocol"], h, text, row["context"], records
        )
        if report.get("replicate") == "schema-only":
            from repair import constrain

            req = constrain(req, row["context"])
        request_hash = rag.sha(rag.canonical(req))
        if request_hash != row["request_sha256"] or h != row["horizon"]:
            raise ValueError(f"Unreproducible request: {q} {arm}")
        if row["mode"] == "live":
            if request_hash in seen:
                raise ValueError("Duplicate live call")
            seen[request_hash] = row["response_sha256"]
        elif row["mode"] != "identical-replay" or seen.get(request_hash) != row["response_sha256"]:
            raise ValueError("Unsubstantiated replay")
        proof.setdefault(q, {})[arm] = {
            k: row[k] for k in ("request_sha256", "response_sha256", "mode")
        }
        displayed = {f"{k}; release {cards[k]['ordinal']}": k for k in row["context"]}
        cite = row["cite"]
        source = cite if cite in row["context"] else displayed.get(cite)
        answer = row["answer"]
        expected = row["expected"]
        correct_num = bool(
            answer
            and expected != "ABSTAIN"
            and rag.NUM.fullmatch(answer)
            and Decimal(answer) == Decimal(expected)
        )
        diag_correct = row["correct"] or (correct_num and source == row["evidence"])
        measurements = {Decimal(n) for n in rag.NUM.findall(answer or "")}
        value_ids = {k for k, v in gold["numeric_anchors"].items() if Decimal(v) in measurements}
        # Count explicit source-ID mentions even if the displayed citation is not admissible.
        citation_ids = {k for k in cards if k in (cite or "").lower().replace(";", " ").split()}
        bad = {
            "stale": {k for k, t in gold["unsafe_from"].items() if t <= h},
            "future": {k for k, rec in cards.items() if rec["ordinal"] > h},
        }
        flags = {
            f"{kind}_{reason}": bool(keys & forbidden)
            for kind, keys in (("answer", value_ids), ("citation", citation_ids))
            for reason, forbidden in bad.items()
        }
        decisions.append(
            {
                "task": q,
                "arm": arm,
                "domain": row["domain"],
                "category": row["category"],
                "strict_correct": row["correct"],
                "strict_invalid": row["invalid_reason"] is not None,
                "raw_abstain": answer == "ABSTAIN",
                "copied_header": cite in displayed,
                "display_correct": bool(diag_correct),
                "numeric_correct": correct_num,
                "citation_source": source,
                "citation_supports_target": source is not None and source == row["evidence"],
                **{
                    f"{kind}_{reason}": bool(row[kind + "_leaks"][reason])
                    for kind in ("context", "output")
                    for reason in bad
                },
                **flags,
            }
        )
    pairs = {}
    for q, arms in proof.items():
        if arms.keys() != set(rag.ARMS):
            raise ValueError(f"Missing arms: {q}")
        for method in ("hybrid", "graph"):
            table, kernel = (arms[f"{method}/{view}"] for view in ("table", "kvcs"))
            if table["mode"] != "identical-replay" or (
                table["request_sha256"],
                table["response_sha256"],
            ) != (kernel["request_sha256"], kernel["response_sha256"]):
                raise ValueError(f"Mismatched equally informed controls: {q} {method}")
    if proof.keys() != questions.keys():
        raise ValueError("Missing questions")
    for a, b in combinations(rag.ARMS, 2):
        first = {r["task"]: r for r in decisions if r["arm"] == a}
        second = {r["task"]: r for r in decisions if r["arm"] == b}
        pairs[f"{a} -> {b}"] = {
            key: {
                "false_to_true": [q for q in first if not first[q][key] and second[q][key]],
                "true_to_false": [q for q in first if first[q][key] and not second[q][key]],
            }
            for key in ("display_correct", "context_stale", "output_stale", "citation_stale")
        }

    def summarize(rows):
        return {
            arm: {
                "n": sum(r["arm"] == arm for r in rows),
                **{
                    k: sum(r[k] for r in rows if r["arm"] == arm)
                    for k, value in decisions[0].items()
                    if isinstance(value, bool)
                },
            }
            for arm in rag.ARMS
        }

    return {
        "scope": "Post hoc exact-header diagnostic; frozen scores stand. Zero new inference.",
        "fixture_protocol_sha256": report["freeze"]["manifest"]["fixture_protocol_sha256"],
        "model_calls": len(seen),
        "identical_replays": len(decisions) - len(seen),
        "overall": summarize(decisions),
        **{
            dim: {
                label: summarize([r for r in decisions if r[dim] == label])
                for label in sorted({r[dim] for r in decisions})
            }
            for dim in ("domain", "category")
        },
        "paired": pairs,
        "per_query_hash_proof": proof,
        "diagnostics": decisions,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=rag.REPORT)
    parser.add_argument("--output", type=Path, default=Path("reports/round2-rag-audit.json"))
    args = parser.parse_args()
    result = audit(rag.read(args.input))
    rag.write(args.output, result)
    print(json.dumps(result["overall"]))
