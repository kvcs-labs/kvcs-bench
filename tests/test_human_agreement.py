import csv
import json
from pathlib import Path

import pytest

from kvcs_bench.human_agreement import main, score_agreement

KIT = Path(__file__).resolve().parents[1] / "harness/human-review"
HEADER = ["chain_id", "unit_id", "label", "rationale", "source_locators"]
PRIVATE = "synthetic, nonpublic\nfield"


def sheet(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def case(path, count):
    units = [{"unit_id": f"u{i}"} for i in range(count)]
    path.write_text(json.dumps({"chain_id": "synthetic", "units": units}))
    return path


def row(i, label="uncertain"):
    return ["synthetic", f"u{i}", label, PRIVATE, PRIVATE]


@pytest.mark.parametrize(("packet", "assigned"), [("packet", 6), ("muon-packet", 3)])
def test_frozen_blank_cli(packet, assigned, capsys):
    root = KIT / packet
    blank = str(root / "sheet.csv")
    main([str(root / "case.json"), blank, blank])
    result = json.loads(capsys.readouterr().out)
    assert result["assigned_units"] == result["missing_or_invalid_pairs"] == assigned
    assert result["valid_pairs"] == result["exact_matches"] == 0
    assert result["exact_agreement"] is None
    labels = {"not_flagged", "needs_review", "uncertain"}
    assert result["confusion_a_rows_b_columns"] == {k: dict.fromkeys(labels, 0) for k in labels}
    for audit in result["sheets"].values():
        assert audit["missing_units"] == len(audit["issue_unit_ids"]["blank"]) == assigned
        assert audit["invalid_units"] == 0


def test_synthetic_disagreement_joined_by_key(tmp_path):
    manifest = case(tmp_path / "case.json", 4)
    a = sheet(tmp_path / "a", [row(0), row(1, "needs_review"), row(2, "not_flagged")])
    b = sheet(tmp_path / "b", [row(2), row(1, "not_flagged"), row(0)])
    result = score_agreement(manifest, a, b)
    assert result["valid_pairs"] == 3
    assert result["missing_or_invalid_pairs"] == 1
    assert result["exact_matches"] == 1
    assert result["exact_agreement"] == 1 / 3
    matrix = result["confusion_a_rows_b_columns"]
    assert matrix["uncertain"]["uncertain"] == 1
    assert matrix["needs_review"]["not_flagged"] == 1
    assert matrix["not_flagged"]["uncertain"] == 1
    assert sum(sum(line.values()) for line in matrix.values()) == 3
    assert "nonpublic" not in json.dumps(result)
    with pytest.raises(ValueError, match="distinct sheets"):
        score_agreement(manifest, a, a)


def test_rejected_rows_do_not_change_denominator_or_disclose_values(tmp_path):
    manifest = case(tmp_path / "case.json", 7)
    rows = [
        row(0),
        row(0),
        row(0, "not_flagged"),
        row(1, PRIVATE),
        [*row(2)[:3], "  ", PRIVATE],
        [*row(3)[:4], ""],
        row(4)[:-1],
        [PRIVATE, *row(5)[1:]],
        ["synthetic", PRIVATE, *row(5)[2:]],
        row(6),
    ]
    a = sheet(tmp_path / "a", rows)
    b = sheet(tmp_path / "b", [row(i) for i in range(7)])
    result = score_agreement(manifest, a, b)
    assert result["assigned_units"] == 7
    assert result["valid_pairs"] == result["exact_matches"] == 1
    assert result["missing_or_invalid_pairs"] == 6
    assert result["sheets"]["A"] == {
        "valid_units": 1,
        "missing_units": 1,
        "invalid_units": 5,
        "wrong_chain_rows": 1,
        "extra_unit_rows": 1,
        "repeat_rows": 2,
        "issue_unit_ids": {
            "repeated": ["u0"],
            "invalid_label": ["u1"],
            "missing_support": ["u2", "u3"],
            "malformed_row": ["u4"],
            "absent": ["u5"],
        },
    }
    assert "nonpublic" not in json.dumps(result)


def test_cli_fails_closed_without_echoing_private_input(tmp_path, capsys):
    path = tmp_path / "private-filename.csv"
    path.write_text(",".join(HEADER) + '\n"unterminated-private-field')
    with pytest.raises(SystemExit) as exc:
        main([str(KIT / "packet/case.json"), str(path), str(path)])
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert "Cannot score" in output.err
    assert "private" not in output.err
