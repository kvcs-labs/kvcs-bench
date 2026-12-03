import json
from collections import Counter
from datetime import date

import pytest

from kvcs_bench import round2_global as g


def test_corpus_gold_and_frozen_prompts():
    briefs, questions, gold = g.load_inputs(g.ROOT)
    by_id = {r["anchor"]: r for r in briefs}
    assert len(briefs) == len(by_id) == 48
    assert len({r["paper"] for r in briefs}) == 24
    assert set(questions["questions"]) == set(gold)
    for program, domain in gold.items():
        for theme in domain["themes"].values():
            papers = [by_id[a] for a in theme["anchors"]]
            assert all(b["program"] == program for b in papers)
            assert len({b["paper"] for b in papers}) == len(papers) == 2
        for category, cutoff in questions["horizons"].items():
            visible = {
                tag
                for tag, spec in domain["themes"].items()
                if all(
                    date.fromisoformat(by_id[a]["published"]) <= date.fromisoformat(cutoff)
                    for a in spec["anchors"]
                )
            }
            assert visible == set(domain[category])
    rows = list(g.trials(briefs, questions))
    assert len(rows) == 32
    for row in rows:
        assert len(set(row["anchors"])) == g.EVIDENCE_K
        assert not any(tag in g.dump(row["messages"]) for tag in gold[row["program"]]["themes"])
        if row["visibility"] == "dated":
            assert all(by_id[a]["published"] <= row["cutoff"] for a in row["anchors"])
    assert (
        g.frozen(g.ROOT, briefs, rows)
        == json.loads((g.ROOT / "freeze.json").read_text())["manifest"]
    )


def test_scoring_requires_precise_claim_and_visible_pair():
    briefs, _, gold = g.load_inputs(g.ROOT)
    row = {
        "program": "ceramics",
        "category": "early",
        "cutoff": "2024-12-31",
        "anchors": ["A17", "A54", "A06", "A39", "A23", "A68"],
    }
    valid = {"finding": "Damp clay caused blisters.", "anchors": ["A54", "A17"]}
    items = [
        valid,
        valid,
        {"finding": "A thick rim cracked.", "anchors": ["A23", "A68"]},
        {"finding": "Iron stains.", "anchors": ["A06", "A06"]},
        {"finding": "Harmless differences.", "anchors": ["A06", "A39"]},
        {"finding": "Iron spots.", "anchors": ["A06", "Z99"]},
    ]
    reply = {"finish_reason": "stop", "content": json.dumps({"items": items})}
    result, details = g.score(row, reply, briefs, gold)
    assert details["covered"] == ["wet_blister"]
    assert result["available"] == 2
    assert result["duplicates"] == 1 and result["unsupported"] == 4
    assert (
        result["future_shown"] == result["future_theme_items"] == result["future_cited_items"] == 1
    )
    assert result["invalid"] == result["exact_sets"] == 0


@pytest.mark.parametrize(
    ("content", "finish"),
    [
        ('{"items":[]}', "length"),
        ("{", "stop"),
        ('{"items":[{"finding":"x","anchors":["A17"]}]}', "stop"),
    ],
)
def test_invalid_kept_in_gold_denominator(content, finish):
    briefs, q, gold = g.load_inputs(g.ROOT)
    row = next(g.trials(briefs, q))
    counts, _ = g.score(row, {"content": content, "finish_reason": finish}, briefs, gold)
    assert (counts["invalid"], counts["gold_items"], counts["covered"]) == (1, 2, 0)


def test_current_visibility_has_identical_prompts():
    briefs, q, _ = g.load_inputs(g.ROOT)
    rows = list(g.trials(briefs, q))
    hashes = Counter(r["prompt_sha256"] for r in rows if r["category"] == "current")
    assert len(hashes) == 8 and set(hashes.values()) == {2}


def test_published_trial_replays_without_inference():
    from pathlib import Path

    report = json.loads(Path("reports/round2-global.json").read_text())
    briefs, q, gold = g.load_inputs(g.ROOT)
    frozen = json.loads((g.ROOT / "freeze.json").read_text())
    assert frozen["frozen_utc"] <= report["started_utc"] <= report["completed_utc"]
    assert report["freeze_sha256"] == g.filehash(g.ROOT / "freeze.json")
    assert report["model_config"]["decoding"] == g.SETTINGS
    generated = set()
    for template, observed in zip(g.trials(briefs, q), report["rows"], strict=True):
        assert observed["key"] == template["key"]
        assert observed["prompt_sha256"] == template["prompt_sha256"]
        assert observed["anchors"] == template["anchors"]
        answer = observed["reply"]
        assert 0 < answer["evidence_tokens"] <= g.EVIDENCE_TOKEN_CAP
        assert 0 < answer["usage"]["completion_tokens"] <= g.SETTINGS["max_tokens"]
        if answer["first_generated_for"] == observed["key"]:
            generated.add(observed["prompt_sha256"])
        assert g.score(template, answer, briefs, gold) == (observed["counts"], observed["details"])
    assert report["unique_generations"] == len(generated) == 24
    assert report["summary"] == g.summarize(report["rows"])
