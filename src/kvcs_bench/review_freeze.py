"""Offline receipt and adjudicated gold export for frozen human-review packets."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .human_agreement import FIELDS, LABELS, score_agreement

KIT = Path(__file__).resolve().parents[2] / "harness/human-review"
KIT_SHA256 = "39300414f2d6b107fed2412cb0dc75aba78b5765ad3f9a36d356e94b49d212cd"
H01_KIT = KIT.parent / "holdout-01"
H01_KIT_SHA256 = "1d9e3f5fbb966af40b8a1a3321e5a1796c155b6c4941cb70d7c9e44a21ad3d86"
PACKETS = ("packet", "muon-packet", "holdout-01")
GOLD = {
    "needs_review": "needs_review",
    "not_flagged": "unaffected",
    "uncertain": "insufficient_evidence",
}
SUPPORT = ("rationale", "source_locators", "adjudicator_code", "decision_utc")


class Invalid(ValueError):
    """Only fixed diagnostic strings may be exposed to the operator."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def csv_bytes(fields, rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fields)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode()


def private(path):
    path = path.resolve(strict=True)
    for directory in (path, *path.parents):
        require(
            directory.name != ".git"
            and not os.path.lexists(directory / ".git")
            and not ((directory / "HEAD").is_file() and (directory / "objects").is_dir()),
            "Private paths must be outside Git.",
        )
    return path


def input_file(path):
    path = private(path)
    require(path.is_file(), "Expected a regular private file.")
    return path


@contextmanager
def new_directory(path):
    # mkdir reserves the name exclusively, including against concurrent invocations.
    path = private(path.parent) / path.name
    path.mkdir(mode=0o700)
    try:
        yield path
    except BaseException:
        shutil.rmtree(path)
        raise


def lock(path, data):
    with path.open("xb") as handle:
        handle.write(data)
    path.chmod(0o400)
    require(path.read_bytes() == data, "Locked file failed read-back.")
    return digest(data)


@dataclass(frozen=True)
class FreezeReference:
    root: Path
    sha256: str
    packet_dir: str
    source_pins: str | None = None

    def packet_spec(self):
        manifest = (self.root / "freeze-v1.sha256").read_bytes()
        require(digest(manifest) == self.sha256, "Frozen kit manifest changed.")
        verified = {}
        for line in manifest.decode("ascii").splitlines():
            expected, filename = line.split("  ")
            data = (self.root / filename).read_bytes()
            require(digest(data) == expected, "Frozen kit changed.")
            verified[filename] = data
        case_file = f"{self.packet_dir}/case.json"
        case = json.loads(verified[case_file])
        if self.source_pins is not None:
            pins = json.loads(verified[self.source_pins], object_pairs_hook=unique_keys)
            sources = case["sources_in_order"]
            require(pins.keys() == {s["source_id"] for s in sources}, "Wrong frozen source set.")
            for source in sources:
                source["sha256"] = pins[source["source_id"]]
        ledger_text = verified["adjudication.csv"].decode("utf-8-sig")
        return self.root / case_file, case, next(csv.reader(ledger_text.splitlines()))


def freeze_reference(packet):
    require(packet in PACKETS, "Unknown packet.")
    if packet == "holdout-01":
        return FreezeReference(H01_KIT, H01_KIT_SHA256, "reviewer-packet", "source-sha256.json")
    return FreezeReference(KIT, KIT_SHA256, packet)


def packet_spec(packet):
    return freeze_reference(packet).packet_spec()


def unique_keys(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate source record key.")
    return result


def verify_sources(record, case):
    record = input_file(record)
    files = json.loads(record.read_bytes(), object_pairs_hook=unique_keys)
    sources = case["sources_in_order"]
    require(
        isinstance(files, dict) and files.keys() == {s["source_id"] for s in sources},
        "Wrong source ID set.",
    )
    hashes = {}
    for source in sources:
        key = source["source_id"]
        entry = files[key]
        with input_file(record.parent / entry["path"]).open("rb") as handle:
            actual = hashlib.file_digest(handle, "sha256").hexdigest()
        require(
            actual == entry["sha256"]
            and source.get("pdf_sha256") in (None, actual)
            and actual == source.get("sha256", actual),
            "Source digest mismatch.",
        )
        require(actual not in hashes.values(), "Source editions must be distinct.")
        hashes[key] = actual
    return hashes


def rows_by_unit(data, fields, case):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    require(len(header) == len(fields) and set(header) == set(fields), "Invalid CSV header.")
    rows = {}
    for row in reader:
        require(None not in row and None not in row.values(), "Malformed CSV row.")
        require(row["chain_id"] == case["chain_id"], "Wrong chain ID.")
        key = row["unit_id"]
        require(key not in rows, "Duplicate unit ID.")
        rows[key] = row
    require(rows.keys() == {unit["unit_id"] for unit in case["units"]}, "Wrong unit ID set.")
    return rows


def check_support(row, case):
    ids = {source["source_id"] for source in case["sources_in_order"]}
    require(row["rationale"].strip(), "Missing rationale.")
    for locator in row["source_locators"].split(";"):
        match = re.fullmatch(r"(S\d+)(?:\s*:\s*|\s+)(\S.*)", locator.strip())
        require(
            match and match[1] in ids and set(re.findall(r"\bS\d+\b", locator)) <= ids,
            "Expected a packet source ID and location for every locator.",
        )


def initial_rows(run, case, records):
    sheets = {}
    for code in ("A", "B"):
        data = input_file(run / f"{code}.csv").read_bytes()
        require(digest(data) == records[code]["sha256"], "Original digest mismatch.")
        rows = rows_by_unit(data, FIELDS, case)
        for row in rows.values():
            require(row["label"] in LABELS, "Missing or invalid reviewer label.")
            check_support(row, case)
        sheets[code] = rows
    result = {}
    for unit in case["units"]:
        key = unit["unit_id"]
        a, b = (sheets[code][key]["label"] for code in ("A", "B"))
        result[key] = {
            "chain_id": case["chain_id"],
            "unit_id": key,
            "a_original_sha256": records["A"]["sha256"],
            "b_original_sha256": records["B"]["sha256"],
            "a_label": a,
            "b_label": b,
            "route": "agreement" if a == b else "pending",
            "final_label": a if a == b else "",
            **dict.fromkeys(SUPPORT, ""),
        }
    return result


def receive(packet, sources, sheet_a, sheet_b, output):
    freeze = freeze_reference(packet)
    case_path, case, fields = freeze.packet_spec()
    hashes = verify_sources(sources, case)
    paths = [input_file(sheet_a), input_file(sheet_b)]
    require(not paths[0].samefile(paths[1]), "Two distinct independent returns are required.")
    with new_directory(output) as run:
        originals = {}
        for code, path in zip(("A", "B"), paths, strict=True):
            data = path.read_bytes()
            originals[code] = {
                "sha256": lock(run / f"{code}.csv", data),
                "bytes": len(data),
                "filename": path.name,
                "locked_utc": datetime.now(UTC).isoformat(),
            }
        require(originals["A"]["sha256"] != originals["B"]["sha256"], "Identical return bytes.")
        rows = initial_rows(run, case, originals)
        agreement = score_agreement(case_path, run / "A.csv", run / "B.csv")
        score_hash = lock(run / "agreement.json", json_bytes(agreement))
        lock(run / "ledger-template.csv", csv_bytes(fields, rows.values()))
        receipt = {
            "packet": packet,
            "kit_sha256": freeze.sha256,
            "sources": hashes,
            "originals": originals,
            "agreement_sha256": score_hash,
            "independent_returns_attested": True,
        }
        return {
            "receipt_sha256": lock(run / "receipt.json", json_bytes(receipt)),
            "assigned": len(rows),
            "pending": len(rows) - agreement["exact_matches"],
        }


def export_gold(run, receipt_sha256, ledger, output):
    receipt_data = input_file(run / "receipt.json").read_bytes()
    require(digest(receipt_data) == receipt_sha256, "Receipt digest mismatch.")
    receipt = json.loads(receipt_data)
    freeze = freeze_reference(receipt["packet"])
    require(receipt["kit_sha256"] == freeze.sha256, "Wrong kit version.")
    _, case, fields = freeze.packet_spec()
    score = input_file(run / "agreement.json").read_bytes()
    require(digest(score) == receipt["agreement_sha256"], "Agreement digest mismatch.")
    expected = initial_rows(run, case, receipt["originals"])
    ledger_data = input_file(ledger).read_bytes()
    decisions = rows_by_unit(ledger_data, fields, case)
    gold = []
    for key, base in expected.items():
        row = decisions[key]
        require(all(row[k] == base[k] for k in fields[:6]), "Ledger original reference mismatch.")
        if base["route"] == "agreement":
            require(row == base, "Agreement row changed.")
        else:
            require(
                row["route"] == "adjudicated" and row["final_label"] in LABELS,
                "Every conflict needs a completed human decision.",
            )
            check_support(row, case)
            require(
                row["adjudicator_code"].strip().upper() not in ("", "A", "B"),
                "Third reader required.",
            )
            decision = datetime.fromisoformat(row["decision_utc"])
            require(decision.utcoffset() == timedelta(0), "UTC decision timestamp required.")
        gold.append(
            {"chain_id": case["chain_id"], "unit_id": key, "label": GOLD[row["final_label"]]}
        )
    with new_directory(output) as out:
        manifest = {
            "receipt_sha256": receipt_sha256,
            "horizon": case["horizon"],
            "ledger_sha256": lock(out / "adjudication.csv", ledger_data),
            "gold_sha256": lock(out / "gold.csv", csv_bytes(gold[0].keys(), gold)),
        }
        lock(out / "export.json", json_bytes(manifest))
    return {"exported": len(gold), "gold_sha256": manifest["gold_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    incoming = commands.add_parser("receive")
    incoming.add_argument("packet", choices=PACKETS)
    for field in ("sources", "sheet_a", "sheet_b", "output"):
        incoming.add_argument(field, type=Path)
    incoming.add_argument(
        "--independent",
        action="store_true",
        required=True,
        help="attest these are separate returns from two independent human readers",
    )
    outgoing = commands.add_parser("export")
    outgoing.add_argument("run", type=Path)
    outgoing.add_argument("receipt_sha256")
    outgoing.add_argument("ledger", type=Path)
    outgoing.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "receive":
            result = receive(args.packet, args.sources, args.sheet_a, args.sheet_b, args.output)
        else:
            result = export_gold(args.run, args.receipt_sha256, args.ledger, args.output)
    except Invalid as exc:
        parser.exit(2, f"Cannot {args.command}: {exc}\n")
    except OSError, ValueError, TypeError, KeyError, csv.Error:
        parser.exit(2, "Cannot complete review: check private inputs, dates and new output path.\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
