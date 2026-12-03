# SPDX-License-Identifier: Apache-2.0
"""Offline tests for the llama.cpp adapter and shared cosine ranking."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path

import pytest

from kvcs_bench.cli import main
from kvcs_bench.embeddings import EmbeddingRanker, LlamaCppEncoder, LlamaEmbeddingConfig

_FAKE_RUNTIME = r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
assert args[0] == "--offline"
assert not any(key.startswith("LLAMA_ARG_") for key in os.environ)
if args[1:] == ["--version"]:
    print("fake llama.cpp build 1", file=sys.stderr)
    sys.exit(0)

def arg(name):
    return args[args.index(name) + 1]

assert Path(arg("--model")).is_file()
assert "--no-escape" in args
assert arg("--embd-output-format") == "json"
assert arg("--embd-normalize") == "-1"
assert arg("--pooling") == "last"
assert arg("--gpu-layers") == "all"
assert arg("--ctx-size") == arg("--batch-size") == arg("--ubatch-size") == "512"
input_path = Path(arg("--binary-file"))
assert input_path.parent.stat().st_mode & 0o077 == 0
items = input_path.read_bytes().decode("utf-8").split(arg("--embd-separator"))
assert all(value not in args for value in items)
if items[0] == "fail":
    print("private runtime diagnostic", file=sys.stderr)
    sys.exit(4)
rows = [{"index": i, "embedding": [len(text), text.count("\n")]} for i, text in enumerate(items)]
if items[0] == "misaligned":
    rows.reverse()
if items[0] == "malformed":
    print("invalid output")
    sys.exit(0)
if items[0] == "missing":
    rows.pop()
print(json.dumps({"data": rows}))
"""


@pytest.fixture
def llama_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LlamaEmbeddingConfig:
    """Provide an executable that needs no installed model or runtime."""
    model = tmp_path / "test.gguf"
    model.write_bytes(b"synthetic model")
    executable = tmp_path / "fake-llama"
    executable.write_text(f"#!{sys.executable}\n{_FAKE_RUNTIME}", encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setenv("LLAMA_ARG_MODEL_URL", "must-not-be-forwarded")
    return LlamaEmbeddingConfig(model, str(executable), gpu_layers="all", ctx_size=512)


def test_llama_subprocess_preserves_text_and_records_provenance(
    llama_config: LlamaEmbeddingConfig,
) -> None:
    """Multiline inputs and literal escapes remain intact in a private batch file."""
    encoder = LlamaCppEncoder(llama_config)
    texts = ["first\nline", "literal\\n\r\n"]
    assert encoder.encode(texts) == [[len(text), 1] for text in texts]
    provenance = encoder.provenance()
    assert provenance["model"] == "test.gguf"
    assert provenance["model_sha256"] == sha256(b"synthetic model").hexdigest()
    assert provenance["runtime_version"] == "fake llama.cpp build 1"
    assert provenance["config"] == {
        "pooling": "last",
        "gpu_layers": "all",
        "ctx_size": 512,
        "batch_size": 512,
        "ubatch_size": 512,
        "timeout_seconds": 120,
        "runtime_normalization": "none",
        "offline": True,
    }


@pytest.mark.parametrize("text", ["", " \t", "text\0truncated", "<|kvcs-embedding-separator|>"])
def test_llama_rejects_invalid_batch_input(llama_config: LlamaEmbeddingConfig, text: str) -> None:
    """Invalid items cannot alter batch boundaries."""
    with pytest.raises(ValueError, match="nonblank"):
        LlamaCppEncoder(llama_config).encode([text])


@pytest.mark.parametrize("text", ["misaligned", "malformed", "missing"])
def test_llama_rejects_invalid_runtime_output(
    llama_config: LlamaEmbeddingConfig, text: str
) -> None:
    """Successful exits still require a complete, correctly ordered payload."""
    with pytest.raises(RuntimeError, match="malformed or misaligned"):
        LlamaCppEncoder(llama_config).encode([text, "candidate"])


def test_llama_runtime_failure_is_explicit_and_redacted(llama_config: LlamaEmbeddingConfig) -> None:
    """A failing runtime never exposes subprocess diagnostics or falls back to BM25."""
    with pytest.raises(RuntimeError, match=r"^llama-embedding encoding exited with status 4$"):
        LlamaCppEncoder(llama_config).encode(["fail"])


class FixedEncoder:
    """Inject controlled embeddings without a subprocess."""

    def __init__(self, vectors: Sequence[Sequence[float]]) -> None:
        self.vectors = vectors

    def encode(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Return the currently configured vectors."""
        return self.vectors

    def provenance(self) -> dict[str, object]:
        """Identify the test double."""
        return {"backend": "fixed"}


@pytest.mark.parametrize(
    ("vectors", "message"),
    [
        ([[1.0]], "one embedding per input"),
        ([[1.0], [1.0, 2.0]], "dimensions must be consistent"),
        ([[], []], "nonempty, finite, nonzero"),
        ([[0.0], [1.0]], "nonempty, finite, nonzero"),
        ([[float("nan")], [1.0]], "nonempty, finite, nonzero"),
        ([[1.0], [float("inf")]], "nonempty, finite, nonzero"),
        ([[1.0], [True]], "nonempty, finite, nonzero"),
    ],
)
def test_cosine_validates_embeddings(vectors: list[list[float]], message: str) -> None:
    """Bad encoder results cannot produce partial or arbitrary rankings."""
    with pytest.raises(ValueError, match=message):
        EmbeddingRanker(FixedEncoder(vectors)).scores("query", ["candidate"])


def test_cosine_normalizes_magnitude_and_checks_cross_batch_dimensions() -> None:
    """Cosine accounts for direction, not raw magnitudes."""
    encoder = FixedEncoder([[2, 0], [100, 100], [1, 0], [-2, 0]])
    ranker = EmbeddingRanker(encoder)
    assert ranker.scores("query", ["diagonal", "parallel", "opposite"]) == pytest.approx(
        [2**-0.5, 1, -1]
    )
    encoder.vectors = [[1], [1]]
    with pytest.raises(ValueError, match="dimensions must be consistent"):
        ranker.scores("query", ["candidate"])


def test_cli_reports_embedding_provenance(
    llama_config: LlamaEmbeddingConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    """The opt-in CLI uses the requested runtime and identifies the retrieval arm."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "paper-corrections" / "fig5c.json"
    assert (
        main(
            [
                "paper-corrections",
                "--fixture",
                str(fixture),
                "--ranker",
                "llama-cpp",
                "--embedding-model",
                str(llama_config.model),
                "--embedding-executable",
                llama_config.executable,
                "--embedding-gpu-layers",
                "all",
                "--embedding-ctx-size",
                "512",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["retrieval"]["runtime_version"] == "fake llama.cpp build 1"
    assert report["retrieval"]["dimensions"] == 2
    assert "version_filtered_embedding" in report["review"]
    assert "version_filtered_bm25" not in report["review"]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--ranker", "llama-cpp"], "requires --embedding-model"),
        (["--embedding-gpu-layers", "all"], "require --ranker llama-cpp"),
        (["--ranker", "llama-cpp", "--embedding-model", ""], "existing local GGUF"),
    ],
)
def test_cli_rejects_invalid_embedding_options(
    options: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Configuration errors fail before any benchmark output."""
    with pytest.raises(SystemExit) as raised:
        main(["paper-corrections", "--fixture", "unused.json", *options])
    assert raised.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
