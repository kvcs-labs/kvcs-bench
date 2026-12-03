import csv
import hashlib
import json
import stat

import pytest

from kvcs_bench import review_freeze as rf

PRIVATE = "private synthetic explanation"
SHEET = ["chain_id", "unit_id", "label", "rationale", "source_locators"]
LEDGER = [
    "chain_id",
    "unit_id",
    "a_original_sha256",
    "b_original_sha256",
    "a_label",
    "b_label",
    "route",
    "final_label",
    "rationale",
    "source_locators",
    "adjudicator_code",
    "decision_utc",
]


def write_rows(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fields)
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pin_test_kit(kit):
    manifest = kit / "freeze-v1.sha256"
    manifest.write_text(
        "".join(f"{sha(p)}  {p.relative_to(kit)}\n" for p in sorted(kit.rglob("*")) if p.is_file())
    )
    return sha(manifest)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    kit = tmp_path / "synthetic-kit"
    sources = {}
    for key in ("S1", "S2"):
        path = tmp_path / key
        path.write_bytes(f"synthetic artifact {key}".encode())
        sources[key] = {"path": key, "sha256": sha(path)}
    (tmp_path / "sources").write_text(json.dumps(sources))
    (kit / "packet").mkdir(parents=True)
    case = {
        "chain_id": "toy",
        "horizon": "S2",
        "units": [{"unit_id": k} for k in "xyz"],
        "sources_in_order": [
            {"source_id": "S1"},
            {"source_id": "S2", "pdf_sha256": sources["S2"]["sha256"]},
        ],
    }
    (kit / "packet/case.json").write_text(json.dumps(case))
    write_rows(kit / "adjudication.csv", LEDGER, [])
    monkeypatch.setattr(rf, "KIT", kit)
    monkeypatch.setattr(rf, "KIT_SHA256", pin_test_kit(kit))
    rows = [
        dict(zip(SHEET, ["toy", k, label, f"{PRIVATE},\nline", "S2: p. 9; S1 sec. 1"], strict=True))
        for k, label in zip("xyz", ["not_flagged", "needs_review", "uncertain"], strict=True)
    ]
    write_rows(tmp_path / "A", SHEET, rows)
    rows[2]["label"] = "not_flagged"
    write_rows(tmp_path / "B", SHEET, reversed(rows))
    return tmp_path


@pytest.fixture
def both_kits(inputs, monkeypatch):
    # Same toy assignment in two kits: only the freeze reference distinguishes them.
    kit = inputs / "synthetic-h01"
    (kit / "reviewer-packet").mkdir(parents=True)
    case = json.loads((rf.KIT / "packet/case.json").read_bytes())
    inventory = {}
    for key, extension in zip(("S1", "S2", "S3", "S4"), ("pdf", "pdf", "html", "pdf"), strict=True):
        path = inputs / f"{key}.{extension}"
        path.write_bytes(f"synthetic bytes for {path.name}".encode())
        inventory[key] = {"path": path.name, "sha256": sha(path)}
    case["sources_in_order"] = [{"source_id": key} for key in inventory]
    (kit / "reviewer-packet/case.json").write_text(json.dumps(case))
    (kit / "source-sha256.json").write_text(
        json.dumps({k: v["sha256"] for k, v in inventory.items()})
    )
    write_rows(kit / "adjudication.csv", LEDGER, [])
    monkeypatch.setattr(rf, "H01_KIT", kit)
    monkeypatch.setattr(rf, "H01_KIT_SHA256", pin_test_kit(kit))
    (inputs / "h01-inputs.json").write_text(json.dumps(inventory))
    return inputs


def receive_args(p, packet="packet"):
    inventory = "h01-inputs.json" if packet == "holdout-01" else "sources"
    return [
        "receive",
        packet,
        *map(str, (p / inventory, p / "A", p / "B", p / "run")),
        "--independent",
    ]


def export_args(p, receipt):
    return ["export", str(p / "run"), receipt, str(p / "decisions"), str(p / "release")]


def resolved(p):
    rows = read_rows(p / "run/ledger-template.csv")
    assert rows[2]["route"] == "pending" and not rows[2]["final_label"]
    rows[2].update(
        route="adjudicated",
        final_label="uncertain",
        rationale=PRIVATE,
        source_locators="S2: p. 9",
        adjudicator_code="third-private",
        decision_utc="2026-11-30T15:23:00Z",
    )
    return rows


def rejected(args, capsys):
    with pytest.raises(SystemExit) as exc:
        rf.main(args)
    assert exc.value.code == 2
    out = capsys.readouterr()
    assert not out.out and PRIVATE not in out.err


def test_frozen_kit_metadata_only():
    for packet, count in (("packet", 6), ("muon-packet", 3)):
        _, case, fields = rf.packet_spec(packet)
        assert len(case["units"]) == count
        assert fields == LEDGER
        assert rf.freeze_reference(packet).sha256 == (
            "39300414f2d6b107fed2412cb0dc75aba78b5765ad3f9a36d356e94b49d212cd"
        )


def test_real_h01_freeze_reference_is_metadata_only():
    freeze = rf.freeze_reference("holdout-01")
    assert freeze.sha256 == "1d9e3f5fbb966af40b8a1a3321e5a1796c155b6c4941cb70d7c9e44a21ad3d86"
    path, case, fields = freeze.packet_spec()
    assert (case["chain_id"], case["horizon"]) == ("H01-S2-P3", "2012-07-12T23:59:59Z")
    assert fields == LEDGER
    pins = json.loads((freeze.root / "source-sha256.json").read_bytes())
    assert pins.keys() == {"S1", "S2", "S3", "S4"}
    assert {s["source_id"]: s["sha256"] for s in case["sources_in_order"]} == pins
    sheet = read_rows(path.with_name("sheet.csv"))
    assert [row["unit_id"] for row in sheet] == ["U01", "U02", "U03", "U04"]
    assert all(row["label"] == row["rationale"] == row["source_locators"] == "" for row in sheet)
    assert not read_rows(freeze.root / "adjudication.csv")


def test_h01_receive_and_export(both_kits, capsys):
    p = both_kits
    rf.main(receive_args(p, "holdout-01"))
    result = json.loads(capsys.readouterr().out)
    receipt = json.loads((p / "run/receipt.json").read_bytes())
    assert receipt["packet"] == "holdout-01" and receipt["kit_sha256"] == rf.H01_KIT_SHA256
    assert receipt["sources"] == {
        k: sha(p / f)
        for k, f in (("S1", "S1.pdf"), ("S2", "S2.pdf"), ("S3", "S3.html"), ("S4", "S4.pdf"))
    }
    write_rows(p / "decisions", LEDGER, resolved(p))
    rf.main(export_args(p, result["receipt_sha256"]))
    assert json.loads(capsys.readouterr().out)["exported"] == 3
    release = json.loads((p / "release/export.json").read_bytes())
    assert release["receipt_sha256"] == sha(p / "run/receipt.json")


@pytest.mark.parametrize("key", ["S1", "S2", "S3", "S4"])
def test_h01_substituted_edition_rejected_even_with_matching_inventory(both_kits, key):
    p = both_kits
    record = p / "h01-inputs.json"
    inventory = json.loads(record.read_bytes())
    path = p / inventory[key]["path"]
    path.write_bytes(b"substituted edition")
    inventory[key]["sha256"] = sha(path)
    record.write_text(json.dumps(inventory))
    with pytest.raises(rf.Invalid, match="Source digest mismatch"):
        rf.receive("holdout-01", record, p / "A", p / "B", p / "run")
    assert not (p / "run").exists()


@pytest.mark.parametrize("packet,other", [("holdout-01", "packet"), ("packet", "holdout-01")])
@pytest.mark.parametrize("switch", ["kit_sha256", "packet"])
def test_receipt_cannot_switch_freeze_reference(both_kits, packet, other, switch):
    p = both_kits
    rf.main(receive_args(p, packet))
    write_rows(p / "decisions", LEDGER, resolved(p))
    path = p / "run/receipt.json"
    receipt = json.loads(path.read_bytes())
    receipt[switch] = rf.freeze_reference(other).sha256 if switch == "kit_sha256" else other
    path.chmod(0o600)
    path.write_bytes(rf.json_bytes(receipt))
    with pytest.raises(rf.Invalid, match="Wrong kit version"):
        rf.export_gold(p / "run", sha(path), p / "decisions", p / "release")
    assert not (p / "release").exists()


@pytest.mark.parametrize(
    "file", ["freeze-v1.sha256", "source-sha256.json", "reviewer-packet/case.json"]
)
def test_h01_kit_tampering_blocks_receive_and_export(both_kits, capsys, file):
    p = both_kits
    rf.main(receive_args(p, "holdout-01"))
    receipt = json.loads(capsys.readouterr().out)["receipt_sha256"]
    write_rows(p / "decisions", LEDGER, resolved(p))
    with (rf.H01_KIT / file).open("ab") as changed:
        changed.write(b"\n")
    with pytest.raises(rf.Invalid, match="Frozen kit"):
        rf.receive("holdout-01", p / "h01-inputs.json", p / "A", p / "B", p / "another-run")
    with pytest.raises(rf.Invalid, match="Frozen kit"):
        rf.export_gold(p / "run", receipt, p / "decisions", p / "release")
    assert not (p / "another-run").exists() and not (p / "release").exists()


def test_freeze_and_export(inputs, capsys):
    p = inputs
    rf.main(receive_args(p))
    result = json.loads(capsys.readouterr().out)
    assert result == {"assigned": 3, "pending": 1, "receipt_sha256": sha(p / "run/receipt.json")}
    receipt = json.loads((p / "run/receipt.json").read_bytes())
    for code in ("A", "B"):
        original = p / "run" / f"{code}.csv"
        assert original.read_bytes() == (p / code).read_bytes()
        assert stat.S_IMODE(original.stat().st_mode) == 0o400
        assert receipt["originals"][code]["sha256"] == sha(original)
    assert stat.S_IMODE((p / "run").stat().st_mode) == 0o700
    score = json.loads((p / "run/agreement.json").read_bytes())
    assert score["exact_matches"] == 2 and score["valid_pairs"] == 3
    rows = resolved(p)
    write_rows(p / "decisions", LEDGER, reversed(rows))
    args = export_args(p, result["receipt_sha256"])
    rf.main(args)
    exported = json.loads(capsys.readouterr().out)
    gold = p / "release/gold.csv"
    assert exported == {"exported": 3, "gold_sha256": sha(gold)}
    assert read_rows(gold) == [
        {"chain_id": "toy", "unit_id": key, "label": label}
        for key, label in zip(
            "xyz", ["unaffected", "needs_review", "insufficient_evidence"], strict=True
        )
    ]
    assert PRIVATE not in gold.read_text()
    assert (p / "release/adjudication.csv").read_bytes() == (p / "decisions").read_bytes()
    manifest = json.loads((p / "release/export.json").read_bytes())
    assert manifest["ledger_sha256"] == sha(p / "decisions")
    assert manifest["receipt_sha256"] == result["receipt_sha256"]
    rejected(args, capsys)
    rejected(receive_args(p), capsys)
    assert sha(gold) == exported["gold_sha256"]


@pytest.mark.parametrize(
    "error",
    [
        "missing",
        "extra",
        "duplicate",
        "chain",
        "id",
        "blank",
        "vocab",
        "rationale",
        "locator",
        "unknown",
        "malformed",
        "identical",
        "hardlink",
        "no_file",
        "absent_attestation",
        "output_in_git",
        "broken_kit",
        "wrong_digest",
        "bad_source",
        "wrong_preparation",
        "missing_source_id",
    ],
)
def test_bad_receipt_is_private_and_leaves_no_output(inputs, capsys, error):
    p = inputs
    rows = read_rows(p / "B")
    args = receive_args(p)
    if error == "missing":
        rows.pop()
    elif error in {"extra", "duplicate"}:
        rows.append(rows[0] | ({"unit_id": "extra"} if error == "extra" else {}))
    elif error in {"chain", "id", "blank", "vocab", "rationale", "locator", "unknown"}:
        field, value = {
            "chain": ("chain_id", PRIVATE),
            "id": ("unit_id", PRIVATE),
            "blank": ("label", ""),
            "vocab": ("label", "unaffected"),
            "rationale": ("rationale", " \t"),
            "locator": ("source_locators", ""),
            "unknown": ("source_locators", "S2 p. 4; S9 p. 8"),
        }[error]
        rows[0][field] = value
    write_rows(p / "B", SHEET, rows)
    if error == "malformed":
        with (p / "B").open("ab") as f:
            f.write(b'"invalid')
    elif error == "identical":
        (p / "B").write_bytes((p / "A").read_bytes())
    elif error in {"hardlink", "no_file"}:
        (p / "B").unlink()
        if error == "hardlink":
            (p / "B").hardlink_to(p / "A")
    elif error == "absent_attestation":
        args.pop()
    elif error == "output_in_git":
        (p / "repo/.git").mkdir(parents=True)
        (p / "alias").symlink_to(p / "repo")
        args[-2] = str(p / "alias/run")
    elif error == "broken_kit":
        (rf.KIT / "adjudication.csv").write_bytes(b"changed")
    elif error == "wrong_digest":
        (p / "S1").write_bytes(b"changed")
    elif error in {"bad_source", "wrong_preparation", "missing_source_id"}:
        sources = json.loads((p / "sources").read_bytes())
        if error == "bad_source":
            sources["S9"] = sources.pop("S1")
        elif error == "wrong_preparation":
            (p / "S2").write_bytes(b"other edition")
            sources["S2"]["sha256"] = sha(p / "S2")
        else:
            del sources["S2"]
        (p / "sources").write_text(json.dumps(sources))
    rejected(args, capsys)
    assert not (p / "run").exists() and not (p / "repo/run").exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("route", "pending"),
        ("route", "incomplete"),
        ("route", "agreement"),
        ("final_label", ""),
        ("final_label", "insufficient_evidence"),
        ("rationale", " "),
        ("source_locators", "S9 p. 1"),
        ("source_locators", "S2"),
        ("adjudicator_code", ""),
        ("adjudicator_code", "B"),
        ("decision_utc", "bad date"),
        ("decision_utc", "2026-11-30"),
        ("a_original_sha256", "0" * 64),
        ("b_label", "uncertain"),
        ("chain_id", PRIVATE),
        ("unit_id", "y"),
    ],
)
def test_invalid_decision_blocks_export(inputs, capsys, field, value):
    p = inputs
    rf.main(receive_args(p))
    receipt = json.loads(capsys.readouterr().out)["receipt_sha256"]
    rows = resolved(p)
    rows[2][field] = value
    write_rows(p / "decisions", LEDGER, rows)
    rejected(export_args(p, receipt), capsys)
    assert not (p / "release").exists()
    assert sha(p / "run/receipt.json") == receipt


@pytest.mark.parametrize(
    "error", ["agreement_override", "missing_row", "receipt", "A.csv", "agreement.json"]
)
def test_tampering_or_incomplete_coverage_blocks_export(inputs, capsys, error):
    p = inputs
    rf.main(receive_args(p))
    receipt = json.loads(capsys.readouterr().out)["receipt_sha256"]
    rows = resolved(p)
    if error == "agreement_override":
        rows[0]["final_label"] = "uncertain"
    elif error == "missing_row":
        rows.pop(0)
    elif error == "receipt":
        receipt = "0" * 64
    else:
        path = p / "run" / error
        path.chmod(0o600)
        path.write_text(PRIVATE)
    write_rows(p / "decisions", LEDGER, rows)
    rejected(export_args(p, receipt), capsys)
    assert not (p / "release").exists()
