"""Offline pre-adjudication agreement for one verified case manifest and two locked sheets."""

import argparse
import csv
import json
from pathlib import Path

LABELS = ("needs_review", "not_flagged", "uncertain")
FIELDS = {"chain_id", "unit_id", "label", "rationale", "source_locators"}


def _assignment(path: Path) -> tuple[str, list[str]]:
    case = json.loads(path.read_text(encoding="utf-8"))
    chain = case["chain_id"]
    units = [unit["unit_id"] for unit in case["units"]]
    if (
        not isinstance(chain, str)
        or not chain.strip()
        or not units
        or not all(isinstance(key, str) and key.strip() for key in units)
        or len(set(units)) != len(units)
    ):
        raise ValueError("Invalid case assignment")
    return chain, units


def _sheet(path: Path, chain: str, units: list[str]) -> tuple[dict[str, str], dict]:
    # Retain only allowlisted labels or fixed issue codes for assigned manifest IDs.
    states = dict.fromkeys(units, "absent")
    rejected = {"wrong_chain_rows": 0, "extra_unit_rows": 0, "repeat_rows": 0}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle, strict=True)
        header = rows.fieldnames or []
        if set(header) != FIELDS or len(header) != len(FIELDS):
            raise ValueError("Invalid sheet header")
        for row in rows:
            key = row["unit_id"]
            if row["chain_id"] != chain:
                rejected["wrong_chain_rows"] += 1
            elif key not in states:
                rejected["extra_unit_rows"] += 1
            elif states[key] != "absent":
                rejected["repeat_rows"] += 1
                states[key] = "repeated"
            elif None in row or None in row.values():
                states[key] = "malformed_row"
            elif not any(row[col].strip() for col in ("label", "rationale", "source_locators")):
                states[key] = "blank"
            elif row["label"] not in LABELS:
                states[key] = "invalid_label"
            elif not row["rationale"].strip() or not row["source_locators"].strip():
                states[key] = "missing_support"
            else:
                states[key] = row["label"]

    issues: dict[str, list[str]] = {}
    for key, state in states.items():
        if state not in LABELS:
            issues.setdefault(state, []).append(key)
    missing = sum(len(issues.get(kind, [])) for kind in ("absent", "blank"))
    valid = sum(state in LABELS for state in states.values())
    return states, {
        "valid_units": valid,
        "missing_units": missing,
        "invalid_units": len(units) - valid - missing,
        "issue_unit_ids": issues,
        **rejected,
    }


def score_agreement(case: Path, sheet_a: Path, sheet_b: Path) -> dict:
    """Count each assigned unit once; only two individually valid rows form a pair."""
    chain, units = _assignment(case)
    a, audit_a = _sheet(sheet_a, chain, units)
    b, audit_b = _sheet(sheet_b, chain, units)
    confusion = {label: dict.fromkeys(LABELS, 0) for label in LABELS}
    valid_pairs = matches = 0
    for key in units:
        if a[key] in LABELS and b[key] in LABELS:
            confusion[a[key]][b[key]] += 1
            valid_pairs += 1
            matches += a[key] == b[key]
    if valid_pairs and sheet_a.samefile(sheet_b):
        raise ValueError("A scored pair requires distinct sheets")
    return {
        "chain_id": chain,
        "assigned_units": len(units),
        "valid_pairs": valid_pairs,
        "missing_or_invalid_pairs": len(units) - valid_pairs,
        "confusion_a_rows_b_columns": confusion,
        "exact_matches": matches,
        "exact_agreement": matches / valid_pairs if valid_pairs else None,
        "sheets": {"A": audit_a, "B": audit_b},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="verified packet case.json")
    parser.add_argument("sheet_a", type=Path, help="reader A working copy (matrix rows)")
    parser.add_argument("sheet_b", type=Path, help="reader B working copy (matrix columns)")
    args = parser.parse_args(argv)
    try:
        report = score_agreement(args.case, args.sheet_a, args.sheet_b)
    except OSError, ValueError, TypeError, KeyError, csv.Error:
        # Parse errors and OS exceptions can contain private sheet contents or filenames.
        parser.exit(2, "Cannot score: check the case manifest and the two UTF-8 CSV sheets.\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
