import gzip
import tarfile
import zipfile
from hashlib import sha256
from io import BytesIO

import pytest
from kvcs_core import KvcsRepository

from kvcs_bench.bear_replay import (
    Pattern,
    active_triples,
    derived_answers,
    ingest,
    load_official,
    materialize,
    read_snapshots,
)

EX = "<https://example.test/"
SUBJECT, PREDICATE, OBJECT, OTHER = (f"{EX}{x}>" for x in ("s", "p", "o", "other"))
P_QUERY = Pattern("p", 1, PREDICATE, None)
PO_QUERY = Pattern("po", 1, PREDICATE, OBJECT)


def archive(path, *snapshots):
    with tarfile.open(path, "w:gz") as outer:
        for i, raw in enumerate(snapshots, 1):
            compressed = gzip.compress(raw, mtime=0)
            info = tarfile.TarInfo(f"{i:06d}.nt.gz")
            info.size = len(compressed)
            outer.addfile(info, BytesIO(compressed))


def test_snapshot_replay_respects_revision_and_horizon(tmp_path):
    row = f"{SUBJECT} {PREDICATE} {OBJECT} .\n".encode()
    new = f"{SUBJECT} {PREDICATE} {OTHER} .\n".encode()
    ignored = f'{SUBJECT} {OTHER} "literal (ignored)" .\n'.encode()
    first = b"# timestamp\n" + row * 2 + ignored
    path = tmp_path / "snapshots.nt.tar.gz"
    archive(path, first, b"", new, new + row, new + row)
    snapshots = tuple(read_snapshots(path, (P_QUERY, PO_QUERY), expected_count=5))
    assert snapshots[0].records == 3
    assert snapshots[0].duplicate_selected_records == 1
    span = snapshots[0].lines[SUBJECT, PREDICATE, OBJECT]
    assert span.block_id == "line:2"
    assert span.quote_sha256 == sha256(row.rstrip(b"\n")).hexdigest()
    assert snapshots[0].coverage.quote_sha256 == sha256(first).hexdigest()
    old, latest = (SUBJECT, PREDICATE, OBJECT), (SUBJECT, PREDICATE, OTHER)
    both = frozenset({old, latest})
    expected = (frozenset({old}), frozenset(), frozenset({latest}), both, both)
    assert tuple(s.triples for s in snapshots) == expected
    with KvcsRepository.init(tmp_path / "repo.sqlite", work_id="test", edition_key="test") as repo:
        revisions, counts = ingest(repo, snapshots)
        assert counts == {
            "add_ops": 3,
            "remove_ops": 1,
            "reappearance_add_ops": 1,
            "unique_triples": 2,
        }
        assert not active_triples(repo, 0)
        assert tuple(active_triples(repo, i) for i in range(1, 6)) == expected
        assert tuple(active_triples(repo, 5, rev=rev) for rev in revisions) == expected
        assert active_triples(repo, 2, rev=revisions[3]) == frozenset()
    views = materialize(expected, (P_QUERY, PO_QUERY))
    adjacent, _, versions = derived_answers(views)
    assert adjacent[PO_QUERY][0] == (frozenset(), frozenset({(SUBJECT,)}))
    assert adjacent[PO_QUERY][2] == (frozenset({(SUBJECT,)}), frozenset())
    assert versions[PO_QUERY] == {(SUBJECT,): (0, 3, 4)}
    assert versions[P_QUERY] == {(SUBJECT, OBJECT): (0, 3, 4), (SUBJECT, OTHER): (2, 3, 4)}


def test_missing_snapshot_and_non_iri_matches_fail_loudly(tmp_path):
    path = tmp_path / "snapshots.nt.tar.gz"
    archive(path, f'{SUBJECT} {PREDICATE} "not an IRI" .\n'.encode())
    with pytest.raises(ValueError, match="Selected RDF row is not IRI-only: 1:1"):
        tuple(read_snapshots(path, (P_QUERY,), expected_count=1))
    assert not next(read_snapshots(path, (PO_QUERY,), expected_count=1)).triples
    with pytest.raises(ValueError, match="Expected 2 snapshots; found 1"):
        tuple(read_snapshots(path, (PO_QUERY,), expected_count=2))


@pytest.mark.parametrize("operation", ["mat", "ver", "diff"])
def test_official_format_requires_binding_arity_and_valid_labels(tmp_path, operation):
    (tmp_path / "po").mkdir()
    stem = f"{operation}-po-queries"
    label, ordinal = ("ADD in jump", 5) if operation == "diff" else ("Solution in version", 0)
    path = tmp_path / "po" / f"{stem}.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{stem}/{stem}-1.txt", f"[{label} {ordinal}]{SUBJECT}\n")
    assert load_official(tmp_path, PO_QUERY, operation) == {
        (label, ordinal): frozenset({(SUBJECT,)})
    }
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{stem}/{stem}-1.txt", f"[{label} {ordinal}]{SUBJECT} {OBJECT}\n")
    with pytest.raises(ValueError, match=f"Unsupported {operation} answer: po:1:1"):
        load_official(tmp_path, PO_QUERY, operation)
