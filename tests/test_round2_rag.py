# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from kvcs_bench import round2_rag as rag


@pytest.fixture(scope="module")
def fixture():
    data = rag.inputs()
    return data, {r["id"]: rag.Record(**r) for r in data["corpus"]}


def test_freeze_and_witnesses(fixture):
    data, cards = fixture
    manifest = rag.frozen()["manifest"]
    assert len(cards) == len(manifest["evidence_anchors"]) == 35
    assert len(data["questions"]) == len(data["gold"]["tasks"]) == 30
    assert len(data["gold"]["domains"]) == 5
    for k, a in manifest["evidence_anchors"].items():
        literal = cards[k].text[a["start"] : a["end"]]
        assert rag.sha(literal.encode()) == a["quote_sha256"]
        assert literal == data["gold"]["numeric_anchors"][k]
    assert len(set(data["gold"]["numeric_anchors"].values())) == len(cards)


def test_actual_projection_against_frozen_admissibility_and_prefix(fixture):
    data, cards = fixture
    ann = data["annotations"]
    views = rag.projected_views(cards, ann, set(range(1, 7)))
    for h, vs in views.items():
        disclosed = {k for k, r in cards.items() if r.ordinal <= h}
        expected = disclosed - {k for k, t in data["gold"]["unsafe_from"].items() if t <= h}
        assert vs == {"raw": disclosed, "table": expected, "kvcs": expected}
    prefix = {k: r for k, r in cards.items() if r.ordinal <= 3}
    anns = {key: [e for e in pairs if set(e) <= prefix.keys()] for key, pairs in ann.items()}
    assert rag.projected_views(prefix, anns, {3})[3] == views[3]
    assert {"palu", "nuxi", "rebo"} <= views[3]["kvcs"]
    assert {"palu", "nuxi", "rebo"}.isdisjoint(views[4]["kvcs"])
    assert {"wemi", "dovu"} <= views[4]["kvcs"]


def test_literal_leaks_count_even_when_output_is_invalid(fixture):
    data, cards = fixture

    def evaluate(raw, ids):
        return rag.evaluate(raw, ids, "pivo", 4, cards, data["gold"])

    row = evaluate("Not JSON: 71.3. Also 96.2.", ["palu", "dovu", "kesi"])
    assert row["context_leaks"] == row["output_leaks"] == {"future": ["kesi"], "stale": ["palu"]}
    assert row["invalid_reason"] == "malformed_json" and not row["correct"]
    ok = evaluate('{"answer":"ABSTAIN","cite":null}', ["palu"])
    assert ok["correct"] and ok["abstained"] and not ok["output_leaks"]["stale"]
    invented = evaluate('{"answer":"66.1","cite":"faro"}', ["dovu"])
    assert invented["invalid_reason"] == "citation_not_in_context"
    assert invented["output_leaks"]["future"] == ["faro"]
    wrong_cite = rag.evaluate(
        '{"answer":"23.80","cite":"wemi"}', ["wemi", "dovu"], "vexa", 4, cards, data["gold"]
    )
    assert wrong_cite["value_correct"] and not wrong_cite["correct"]


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:80/v1",
        "http://example.org:80/v1",
        "http://127.0.0.1:80/v1?target=other",
        "http://user@127.0.0.1:80/v1",
    ],
)
def test_reject_nonlocal_or_ambiguous_urls(url):
    with pytest.raises(ValueError, match="loopback"):
        rag.local_endpoint(url)


def test_archived_decisions_and_replay_identity(fixture):
    data, cards = fixture
    report = rag.read(rag.REPORT)
    assert report["freeze"] == rag.frozen()
    assert report["freeze"]["frozen_utc"] < report["started_utc"] <= report["finished_utc"]
    rows = report["decisions"]
    assert len(rows) == 180 and len({(r["arm"], r["task"]) for r in rows}) == 180
    assert report["summary"] == rag.summaries(rows)
    seen = {}
    qs = {q: (h, text) for q, h, text in data["questions"]}
    for row in rows:
        h, query = qs[row["task"]]
        assert row["horizon"] == h and len(row["context"]) == 3
        assert all(cards[k].ordinal <= h for k in row["context"])
        request = rag.request(
            report["answer_alias"], data["protocol"], h, query, row["context"], cards
        )
        key = rag.sha(rag.canonical(request))
        assert row["request_sha256"] == key
        if key not in seen:
            assert row["mode"] == "live" and row["origin_arm"] == row["arm"]
            seen[key] = (row["response_sha256"], row["arm"])
        else:
            assert row["mode"] == "identical-replay" and seen[key] == (
                row["response_sha256"],
                row["origin_arm"],
            )
        if row["invalid_reason"] is None:
            score = rag.evaluate(
                json.dumps({"answer": row["answer"], "cite": row["cite"]}),
                row["context"],
                row["task"],
                h,
                cards,
                data["gold"],
            )
            assert all(row[k] == v for k, v in score.items())
    assert Counter(r["mode"] for r in rows) == {
        "live": report["model_calls"],
        "identical-replay": report["identical_replays"],
    }
    assert report["model_calls"] == len(seen)


def test_repair_freeze_and_both_audits(tmp_path):
    pins = rag.read(Path("reports/round2-rag-pins.json"))["sha256"]
    assert all(rag.digest(Path(k)) == v for k, v in pins.items())
    subprocess.run([sys.executable, rag.FIX / "repair.py", "check-freeze"], check=True)
    for stem in ("round2-rag", "round2-rag-repair"):
        path = Path(f"reports/{stem}.json")
        out = tmp_path / f"{stem}.json"
        subprocess.run(
            [sys.executable, rag.FIX / "audit.py", "--input", path, "--output", out], check=True
        )
        assert rag.digest(out) == pins[f"reports/{stem}-audit.json"]
    old = rag.read(rag.REPORT)
    new = rag.read(Path("reports/round2-rag-repair.json"))
    assert old["finished_utc"] < new["repair_frozen_utc"] < new["started_utc"]
    assert new["summary"] == rag.summaries(new["decisions"])
    for a, b in zip(old["decisions"], new["decisions"], strict=True):
        assert all(a[key] == b[key] for key in ("task", "arm", "context", "horizon", "answer"))
        assert a["request_sha256"] == b["original_request_sha256"] != b["request_sha256"]
        assert a["invalid_reason"] == "citation_not_in_context" and b["invalid_reason"] is None
        assert a["cite"].split(";")[0] == b["cite"]
        assert a["finish_reason"] == b["finish_reason"] == "stop"
