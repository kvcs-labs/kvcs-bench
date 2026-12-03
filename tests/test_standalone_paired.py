# SPDX-License-Identifier: Apache-2.0
import subprocess
from dataclasses import replace
from pathlib import Path

import kvcs_core
import pytest
from kvcs_core import KvcsRepository

from kvcs_bench import standalone_paired as exp


def test_query_has_no_evidence_address_and_uses_independent_dimensions():
    vocab = exp.read(exp.HERE / "vocabulary.json")
    text = "Which guarded press contact resistance in K/W did the Ochre Slab show at Tawny Kiln?"
    key = exp.plan(text, vocab)
    assert key == exp.Key(
        "Tawny Kiln", "Ochre Slab", "contact resistance", "K/W", ("guarded press",)
    )
    assert exp.plan(text.replace("contact", "radial"), vocab).measurement == "radial resistance"
    assert exp.plan(text.replace("K/W", "ms"), vocab).unit == "ms"
    with pytest.raises(ValueError, match="subject"):
        exp.plan(text.replace("Ochre Slab", "Ochre Slab or Ochre Tile"), vocab)
    with pytest.raises(ValueError, match="measurement"):
        exp.plan(text.replace("contact resistance", "conductivity"), vocab)


def test_projection_and_control_on_changed_values_and_opaque_ids(tmp_path):
    # Values, IDs and release schedule differ from Round 2. An independent reading
    # of the same specimen becomes admissible only when its own evidence appears.
    cards = [
        {"id": i, "ordinal": h, "text": f"{s} measured {v} ms."}
        for i, h, s, v in [
            ("zz", 1, "Source", "1.01"),
            ("bb", 2, "Middle", "7.2"),
            ("aa", 3, "Result", "3.0"),
            ("pp", 4, "Source", "8.8"),
            ("rr", 6, "Result", "13.6"),
        ]
    ]
    key = exp.Key("Field", "Result", "delay", "ms", ("shade",))
    facts = [
        exp.fact(c, replace(key, subject=c["text"].split()[0]), c["text"].split()[2]) for c in cards
    ]
    ann = {"depends": [["zz", "bb"], ["bb", "aa"]], "supersedes": [["zz", "pp"]]}
    with KvcsRepository.init(tmp_path / "db", work_id="test", edition_key="one") as repo:
        exp.build(repo, facts, ann, cards)
        for h, expected, cite in [
            (2, "ABSTAIN", None),
            (3, "3.0", "aa"),
            (4, "ABSTAIN", None),
            (6, "13.6", "rr"),
        ]:
            a = exp.answer(key, exp.project(repo, h))
            assert (a["value"], a["cite"]) == (expected, cite)
            assert a == exp.answer(key, exp.table(facts, ann, h, True))
        assert exp.answer(key, exp.table(facts, ann, 4, False))["cite"] == "aa"
        assert exp.answer(replace(key, unit="s"), exp.project(repo, 6))["value"] == "ABSTAIN"
        assert (
            exp.answer(replace(key, conditions=("sun",)), exp.project(repo, 6))["value"]
            == "ABSTAIN"
        )
        assert exp.answer(key, facts)["reason"] == "ambiguous"


def test_text_import_reads_changed_literal_and_never_uses_source_ids():
    vocab = exp.read(exp.HERE / "vocabulary.json")
    cards = [
        {
            "ordinal": 1,
            "id": "fresh",
            "text": "At Mica Sound the Reed Frame median channel delay was 4.77 ms.",
        }
    ]
    first, _, _ = exp.extract(cards, vocab)
    changed = {**cards[0], "id": "another", "text": cards[0]["text"].replace("4.77", "5.81")}
    second, _, _ = exp.extract([changed], vocab)
    assert first[0].key == second[0].key
    assert (second[0].value, second[0].cite) == ("5.81", "another")
    assert second[0].quote_sha256 != first[0].quote_sha256
    assert exp.extract([{**changed, "text": changed["text"] + " Or 8 ms."}], vocab)[2]


def test_predictions_reproduce_without_reading_labels(monkeypatch):
    original = Path.read_bytes

    def guarded(path):
        assert path.name not in {"gold.json", "abstention-witnesses.json"}
        assert "reports" not in path.parts
        return original(path)

    from kvcs_bench.standalone_boundaries import PIN as PUBLIC_PIN

    core_dir = Path(kvcs_core.__file__).resolve().parent
    pinned = exp.read(exp.ROUND / "protocol.json")["core_revision"]
    assert not subprocess.check_output(
        ["git", "-C", str(core_dir), "status", "--porcelain", "--", "."]
    )
    assert (
        subprocess.run(
            ["git", "-C", str(core_dir), "merge-base", "--is-ancestor", PUBLIC_PIN, "HEAD"],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )
    real_check_output = subprocess.check_output

    def fake_check_output(cmd, *args, **kwargs):
        if len(cmd) >= 5 and cmd[0] == "git" and cmd[3:5] == ["rev-parse", "HEAD"]:
            return pinned + "\n"
        return real_check_output(cmd, *args, **kwargs)

    expected = original(exp.PRED)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", guarded)
        m.setattr(exp.subprocess, "check_output", fake_check_output)
        assert exp.encoded(exp.predict()) == expected
