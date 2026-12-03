# SPDX-License-Identifier: Apache-2.0
"""Command-line entry point for the KVCS benchmark."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from kvcs_bench.ablation_study import main as run_ablation_cli
from kvcs_bench.alfred_replay import run_alfred_replay
from kvcs_bench.baselines import BASELINES, build_baseline
from kvcs_bench.corpus import load_corpus
from kvcs_bench.correction_replay import run_correction_replay
from kvcs_bench.decision_review import run_decision_review
from kvcs_bench.e2e_extraction import main as run_e2e_cli
from kvcs_bench.embeddings import LlamaCppEncoder, LlamaEmbeddingConfig
from kvcs_bench.mquake_e2e_qa import main as run_mquake_qa_cli
from kvcs_bench.mquake_replay import run_mquake_replay
from kvcs_bench.narrative_stress import run_narrative_stress
from kvcs_bench.paper_corrections import run_correction_benchmark
from kvcs_bench.round2_rag_hosted import main as run_hosted_rag_cli
from kvcs_bench.runner import run
from kvcs_bench.tasks import load_tasks
from kvcs_bench.timeqa_eval import main as run_timeqa_cli
from kvcs_bench.web_demo import main as run_web_demo_cli

_DELEGATED = {
    "ablation-study": ("Run 7-variant structural ablation suite.", run_ablation_cli),
    "round2-rag-hosted": ("Run hosted 7-arm Round 2 RAG comparison.", run_hosted_rag_cli),
    "e2e-extraction": ("Run end-to-end automated extraction benchmark.", run_e2e_cli),
    "mquake-e2e-qa": ("Run hosted MQuAKE-T multi-hop QA benchmark.", run_mquake_qa_cli),
    "timeqa-eval": ("Run hosted TimeQA valid-time QA evaluation.", run_timeqa_cli),
    "web-demo": ("Launch configurable KVCS Web visualization demo.", run_web_demo_cli),
}


def build_parser() -> argparse.ArgumentParser:
    """Build the benchmark argument parser."""
    parser = argparse.ArgumentParser(prog="kvcs-bench")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run", help="Run one baseline over a task set.")
    run_parser.add_argument("--corpus", required=True, type=Path)
    run_parser.add_argument("--tasks", required=True, type=Path)
    run_parser.add_argument("--baseline", required=True, choices=sorted(BASELINES))
    run_parser.add_argument("--json", default=None, type=Path, help="Write the report to a file.")
    corrections = subparsers.add_parser(
        "paper-corrections", help="Run the offline correction pilot."
    )
    corrections.add_argument("--fixture", required=True, type=Path)
    corrections.add_argument("--top-k", default=8, type=int)
    corrections.add_argument("--ranker", choices=("bm25", "llama-cpp"), default="bm25")
    corrections.add_argument(
        "--plain-graph", action="store_true", help="Compare KVCS with same-edge graph traversal."
    )
    embeddings = corrections.add_argument_group("llama-cpp ranker options")
    embeddings.add_argument("--embedding-model", type=Path, default=argparse.SUPPRESS)
    embeddings.add_argument(
        "--embedding-executable",
        default=argparse.SUPPRESS,
        help="Local executable (default: llama-embedding).",
    )
    embeddings.add_argument(
        "--embedding-pooling",
        choices=("last", "mean", "cls"),
        default=argparse.SUPPRESS,
        help="Pooling method (default: last).",
    )
    embeddings.add_argument(
        "--embedding-gpu-layers",
        default=argparse.SUPPRESS,
        help="auto, all, or a nonnegative integer (default: auto).",
    )
    embeddings.add_argument(
        "--embedding-ctx-size",
        type=int,
        default=argparse.SUPPRESS,
        help="Context and batch token budget (default: 2048).",
    )
    embeddings.add_argument(
        "--embedding-timeout",
        type=int,
        default=argparse.SUPPRESS,
        help="Timeout per subprocess in seconds (default: 120).",
    )
    corrections.add_argument("--json", default=None, type=Path)
    replay = subparsers.add_parser(
        "correction-replay", help="Compare historical views after sequential corrections."
    )
    replay.add_argument("--fixture", required=True, type=Path)
    replay.add_argument("--json", default=None, type=Path)
    decision = subparsers.add_parser("decision-review", help="Run paired correction decisions.")
    decision.add_argument("--fixture", required=True, type=Path)
    mode = decision.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="Validate inputs without inference.")
    mode.add_argument(
        "--run", action="store_true", help="Call the configured loopback llama-server."
    )
    decision.add_argument("--json", default=None, type=Path)
    alfred = subparsers.add_parser("alfred-replay", help="Run bitemporal ALFRED vintage replay.")
    alfred.add_argument("--data", required=True, type=Path)
    alfred.add_argument("--json", default=None, type=Path)
    mquake = subparsers.add_parser("mquake-replay", help="Run MQuAKE multi-hop revision replay.")
    mquake.add_argument("--data", required=True, type=Path)
    mquake.add_argument("--limit", default=None, type=int)
    mquake.add_argument("--json", default=None, type=Path)
    narrative = subparsers.add_parser(
        "narrative-stress", help="Run synthetic mystery-novel adversarial invariant checks."
    )
    narrative.add_argument("--fixture", required=True, type=Path)
    narrative.add_argument("--json", default=None, type=Path)
    for cmd_name, (help_text, _) in _DELEGATED.items():
        subparsers.add_parser(cmd_name, help=help_text, add_help=False)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the benchmark CLI."""
    argv_list = list(sys.argv[1:] if argv is None else argv)
    if argv_list and argv_list[0] in _DELEGATED:
        _, handler = _DELEGATED[argv_list[0]]
        return int(handler(argv_list[1:]))
    parser = build_parser()
    args = parser.parse_args(argv_list)
    exit_code = 0
    if args.command == "paper-corrections":
        options = {
            key.removeprefix("embedding_"): value
            for key, value in vars(args).items()
            if key.startswith("embedding_")
        }
        if args.ranker == "bm25":
            if options:
                parser.error("embedding options require --ranker llama-cpp")
            report = run_correction_benchmark(
                args.fixture, top_k=args.top_k, include_plain_graph=args.plain_graph
            )
        else:
            if "model" not in options:
                parser.error("--ranker llama-cpp requires --embedding-model")
            try:
                encoder = LlamaCppEncoder(LlamaEmbeddingConfig(**options))
                report = run_correction_benchmark(
                    args.fixture,
                    top_k=args.top_k,
                    encoder=encoder,
                    include_plain_graph=args.plain_graph,
                )
            except (OSError, RuntimeError, ValueError) as exc:
                parser.error(str(exc))
    elif args.command == "decision-review":
        try:
            report = run_decision_review(args.fixture, live=args.run)
        except (OSError, RuntimeError, ValueError) as exc:
            parser.error(str(exc))
    elif args.command == "correction-replay":
        try:
            report = run_correction_replay(args.fixture)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        exit_code = int(not report["passed"])
    elif args.command == "alfred-replay":
        try:
            report = run_alfred_replay(args.data)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    elif args.command == "mquake-replay":
        try:
            report = run_mquake_replay(args.data, limit=args.limit)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    elif args.command == "narrative-stress":
        try:
            report = run_narrative_stress(args.fixture)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        exit_code = int(not report["all_passed"])
    else:
        report = run(
            build_baseline(args.baseline), load_corpus(args.corpus), load_tasks(args.tasks)
        )
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    sys.stdout.write(rendered + "\n")
    return exit_code
