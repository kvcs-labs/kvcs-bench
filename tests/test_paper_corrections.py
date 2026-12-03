# SPDX-License-Identifier: Apache-2.0
"""Regression tests for shared retrieval and correction impact scoring."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from kvcs_core import KvcsRepository, project_state

from kvcs_bench import paper_corrections
from kvcs_bench.cli import main
from kvcs_bench.paper_corrections import Record, _build_graph, run_correction_benchmark

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "paper-corrections" / "fig5c.json"


def test_planck_review_distinguishes_explicit_and_implicit_reuse_from_own_estimates() -> None:
    """Protect the pinned source case and its negative controls in offline runs."""
    result = run_correction_benchmark(
        FIXTURE.with_name("planck-relike.json"), top_k=6, include_plain_graph=True
    )
    assert [case["evidence_id"] for case in result["shared_evidence"]["cases"]] == [
        "planck-87b-original",
        "planck-87b-corrected",
        "planck-87a-original",
        "planck-87a-corrected",
    ]
    review = result["review"]
    implicit = "relike-abstract-comparison"
    independent = "relike-v2-own-pca"
    assert review["version_filtered_bm25"]["missed"] == [implicit]
    assert review["kvcs_variants"]["clean"]["predicted"] == review["gold"]
    assert review["kvcs_variants"]["clean"]["false_positives"] == []
    assert review["kvcs_variants"]["missing"]["missed"] == [implicit]
    assert review["kvcs_variants"]["noisy"]["false_positives"] == [independent]
    assert all(
        variant["impact_parity"]["exact_match"]
        for variant in review["plain_graph_variants"].values()
    )


def test_correction_pilot_separates_expansion_from_candidate_matched_review() -> None:
    """Missing edges reduce recall; noisy edges add review work without correcting old flags."""
    result = run_correction_benchmark(FIXTURE)
    assert [case["evidence_id"] for case in result["shared_evidence"]["cases"]] == [
        "fig5c-original-p",
        "fig5c-corrected-p",
        "fig5c-r",
        "fig5c-r",
    ]
    assert result["shared_evidence"]["wrong_version_rate"] == 0

    review = result["review"]
    baseline = review["version_filtered_bm25"]
    variants = review["kvcs_variants"]
    assert baseline == variants["none"]["candidate_matched"]
    assert baseline == variants["missing"]["candidate_matched"]
    assert baseline["false_positives"] == ["note-lexical-distractor"]
    assert baseline["recall"] == pytest.approx(1 / 3)
    assert variants["clean"]["recall"] == 1
    assert variants["clean"]["candidate_matched"]["recall"] == pytest.approx(2 / 3)
    assert variants["clean"]["outside_retrieval"] == ["note-rollup"]
    assert variants["clean"]["false_positives"] == baseline["false_positives"]
    assert variants["noisy"]["false_positives"] == ["note-background", "note-lexical-distractor"]
    for variant in variants.values():
        assert not {"note-future-stale", "note-coefficient"} & set(variant["predicted"])


def test_plain_graph_matches_each_edge_variant_without_changing_existing_results() -> None:
    """Compare both review arms and exact impact before combining predictions."""
    result = run_correction_benchmark(FIXTURE, include_plain_graph=True)
    review = result["review"]
    plain_variants = review.pop("plain_graph_variants")
    assert result == run_correction_benchmark(FIXTURE)

    clean = ["note-category", "note-literal", "note-rollup"]
    expected = {
        "none": [],
        "clean": clean,
        "missing": ["note-literal"],
        "noisy": ["note-background", *clean],
    }
    assert plain_variants.keys() == expected.keys()
    for name, ids in expected.items():
        plain = plain_variants[name]
        assert plain.pop("impact_parity") == {
            "exact_match": True,
            "kvcs_affected_assertion_ids": ids,
            "plain_graph_affected_assertion_ids": ids,
            "kvcs_only": [],
            "plain_graph_only": [],
            "kvcs_review_impact_ids": ids,
            "plain_graph_review_impact_ids": ids,
        }
        assert plain == review["kvcs_variants"][name]


def test_plain_graph_reports_impact_drift_even_when_review_scores_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep exact impact parity independent of filtered review metrics."""
    compute_impact = paper_corrections.compute_tms_impact_set

    def add_nonreview_assertion(
        repo: KvcsRepository, *, premise_kind: str, premise_id: str, max_reveal_ordinal: int
    ) -> dict[str, object]:
        impact = compute_impact(
            repo,
            premise_kind=premise_kind,
            premise_id=premise_id,
            max_reveal_ordinal=max_reveal_ordinal,
        )
        impact["affected_assertion_ids"].append("fig5c-r")
        return impact

    monkeypatch.setattr(paper_corrections, "compute_tms_impact_set", add_nonreview_assertion)
    review = run_correction_benchmark(FIXTURE, include_plain_graph=True)["review"]
    plain = review["plain_graph_variants"]["clean"]
    parity = plain.pop("impact_parity")
    assert not parity["exact_match"]
    assert parity["kvcs_only"] == ["fig5c-r"]
    assert parity["plain_graph_only"] == []
    assert parity["plain_graph_review_impact_ids"] == parity["kvcs_review_impact_ids"]
    assert plain == review["kvcs_variants"]["clean"]


@pytest.mark.parametrize("horizon", [4, 5])
def test_plain_graph_traverses_retired_and_fielded_intermediates(
    tmp_path: Path, horizon: int
) -> None:
    """Retain historical paths but exclude future edges and non-review records."""
    raw = json.loads(FIXTURE.read_bytes())
    raw["records"].extend(
        [
            {
                "id": "retired-bridge",
                "text": "Old intermediate value",
                "ordinal": 2,
                "field": "bridge",
                "value": "old",
                "retired_at": 3,
            },
            {
                "id": "new-bridge",
                "text": "New intermediate value",
                "ordinal": 3,
                "field": "bridge",
                "value": "new",
            },
            {"id": "review-at-horizon", "text": "Boundary downstream note", "ordinal": 4},
        ]
    )
    raw["replacements"]["retired-bridge"] = "new-bridge"
    raw["edge_variants"] = {
        "historical": [
            ["new-bridge", "review-at-horizon"],
            ["fig5c-r", "review-at-horizon"],
            ["review-at-horizon", "note-future-stale"],
            ["retired-bridge", "new-bridge"],
            ["fig5c-r", "note-coefficient"],
            ["retired-bridge", "review-at-horizon"],
            ["fig5c-original-p", "retired-bridge"],
        ]
    }
    raw["review_task"]["horizon"] = horizon
    raw["review_task"]["expected"] = ["review-at-horizon"]
    fixture = tmp_path / "historical.json"
    fixture.write_text(json.dumps(raw), encoding="utf-8")

    review = run_correction_benchmark(fixture, include_plain_graph=True)["review"]
    plain = review["plain_graph_variants"]["historical"]
    parity = plain["impact_parity"]
    visible = ["review-at-horizon"] if horizon == 4 else ["note-future-stale", "review-at-horizon"]
    affected = sorted([*visible, "retired-bridge", "new-bridge"])
    assert parity["exact_match"]
    assert parity["plain_graph_affected_assertion_ids"] == affected
    assert parity["kvcs_affected_assertion_ids"] == affected
    assert parity["plain_graph_review_impact_ids"] == parity["kvcs_review_impact_ids"] == visible
    assert "review-at-horizon" in plain["predicted"]
    assert "review-at-horizon" not in plain["candidate_matched"]["predicted"]


def test_correction_is_appended_without_changing_the_previous_horizon(tmp_path: Path) -> None:
    """The replacement transitions only the corrected threshold in the ledger."""
    raw = json.loads(FIXTURE.read_bytes())
    records = {row["id"]: Record(**row) for row in raw["records"]}
    with KvcsRepository.init(tmp_path / "pilot.sqlite", work_id="test", edition_key="test") as repo:
        _build_graph(repo, records, raw["edge_variants"]["clean"], raw["replacements"])
        before = project_state(repo, max_reveal_ordinal=3).assertions
        after = project_state(repo, max_reveal_ordinal=4).assertions

    assert before["fig5c-original-p"]["epistemic_status"] == "CLAIMED"
    assert "fig5c-corrected-p" not in before
    assert after["fig5c-original-p"]["epistemic_status"] == "SUPERSEDED"
    assert after["fig5c-corrected-p"]["epistemic_status"] == "CLAIMED"
    assert before["fig5c-r"] == after["fig5c-r"]


def test_inconsistent_replacement_is_rejected(tmp_path: Path) -> None:
    """A correction cannot retire a card without a same-field replacement."""
    raw = json.loads(FIXTURE.read_bytes())
    raw["replacements"]["fig5c-original-p"] = "fig5c-r"
    fixture = tmp_path / "invalid.json"
    fixture.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="same-field replacement"):
        run_correction_benchmark(fixture)


def test_cli_report_is_deterministic(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Fresh ledgers produce the same metrics and do not expose source prose."""
    destination = tmp_path / "report.json"
    assert main(["paper-corrections", "--fixture", str(FIXTURE), "--json", str(destination)]) == 0
    printed = capsys.readouterr().out
    assert printed == destination.read_text(encoding="utf-8")
    assert json.loads(printed) == run_correction_benchmark(FIXTURE)
    assert "Our independent analysis" not in printed
    assert "retrieval" not in json.loads(printed)
    assert "plain_graph_variants" not in json.loads(printed)["review"]

    assert main(["paper-corrections", "--fixture", str(FIXTURE), "--plain-graph"]) == 0
    opted_in = json.loads(capsys.readouterr().out)
    assert opted_in == run_correction_benchmark(FIXTURE, include_plain_graph=True)
    opted_in["review"].pop("plain_graph_variants")
    assert json.dumps(opted_in, indent=2, sort_keys=True) + "\n" == printed


def test_embedding_candidate_scope_and_budget_are_shared() -> None:
    """Apply field and horizon constraints before encoding, then share one top-k list."""
    raw = json.loads(FIXTURE.read_bytes())
    records = {row["id"]: Record(**row) for row in raw["records"]}
    review_task = raw["review_task"]
    vectors = {
        records["note-literal"].text: [1.0, 0.0],
        records["note-rollup"].text: [2.0, 0.0],
        records["note-future-stale"].text: [10.0, 0.0],
    }

    class RecordingEncoder:
        def __init__(self) -> None:
            self.batches: list[list[str]] = []

        def encode(self, texts: Sequence[str]) -> list[list[float]]:
            self.batches.append(list(texts))
            return [[1.0, 0.0], *(vectors.get(text, [-1.0, 1.0]) for text in texts[1:])]

        def provenance(self) -> dict[str, object]:
            return {"backend": "recording"}

    encoder = RecordingEncoder()
    result = run_correction_benchmark(FIXTURE, top_k=2, encoder=encoder, include_plain_graph=True)
    expected_batches = [
        [
            task["query"],
            *(
                r.text
                for r in records.values()
                if r.field == task["field"] and r.visible(task["horizon"])
            ),
        ]
        for task in raw["evidence_tasks"]
    ]
    expected_batches.append(
        [
            review_task["query"],
            *(
                r.text
                for r in records.values()
                if r.field is None and r.visible(review_task["horizon"])
            ),
        ]
    )
    assert encoder.batches == expected_batches
    assert [case["evidence_id"] for case in result["shared_evidence"]["cases"]] == [
        task["expected"] for task in raw["evidence_tasks"]
    ]
    assert result["retrieval"]["similarity"] == "l2_cosine"
    review = result["review"]
    assert review["retrieved"] == ["note-literal", "note-rollup"]
    assert review["version_filtered_embedding"]["predicted"] == ["note-literal"]
    clean = review["kvcs_variants"]["clean"]
    assert clean["candidate_matched"]["predicted"] == ["note-literal", "note-rollup"]
    assert clean["recall"] == 1
    plain_clean = review["plain_graph_variants"]["clean"]
    assert plain_clean.pop("impact_parity")["exact_match"]
    assert plain_clean == clean
    assert all(
        set(variant["candidate_matched"]["predicted"]) <= set(review["retrieved"])
        for variant in review["kvcs_variants"].values()
    )
