# SPDX-License-Identifier: LicenseRef-Proprietary
"""Local embedding retrieval for the correction pilot."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

_SEPARATOR = "<|kvcs-embedding-separator|>"


class EmbeddingEncoder(Protocol):
    """An encoder that returns one ordered vector per input."""

    def encode(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Encode the input texts in order."""

    def provenance(self) -> dict[str, object]:
        """Return JSON-ready backend metadata without input text."""


@dataclass(frozen=True, slots=True)
class LlamaEmbeddingConfig:
    """Settings for a local llama-embedding subprocess."""

    model: Path
    executable: str = "llama-embedding"
    pooling: str = "last"
    gpu_layers: str = "auto"
    ctx_size: int = 2048
    timeout: int = 120


class LlamaCppEncoder:
    """Run llama-embedding offline against an explicit local GGUF."""

    def __init__(self, config: LlamaEmbeddingConfig) -> None:
        if config.pooling not in {"last", "mean", "cls"}:
            raise ValueError("embedding pooling must be last, mean, or cls")
        layers = config.gpu_layers
        if layers not in {"auto", "all"} and not (layers.isascii() and layers.isdecimal()):
            raise ValueError("embedding GPU layers must be auto, all, or a nonnegative integer")
        if config.ctx_size < 1 or config.timeout < 1:
            raise ValueError("embedding context size and timeout must be positive")
        if not config.model.is_file():
            raise ValueError("embedding model must be an existing local GGUF file")
        executable = shutil.which(config.executable)
        if executable is None:
            raise ValueError(
                f"embedding executable not found or not executable: {config.executable}"
            )

        self._config = config
        self._executable = Path(executable).resolve()
        self._model = config.model.resolve()
        self._env = {
            key: value for key, value in os.environ.items() if not key.startswith("LLAMA_ARG_")
        }
        completed = self._run(["--version"], operation="version check")
        self._version = "\n".join(
            stream.strip() for stream in (completed.stdout, completed.stderr) if stream.strip()
        )
        if not self._version:
            raise RuntimeError("llama-embedding version check returned no build information")
        try:
            with self._model.open("rb") as model_file:
                self._model_hash = hashlib.file_digest(model_file, "sha256").hexdigest()
        except OSError:
            raise ValueError("could not read the local embedding model") from None

    def _run(self, args: list[str], *, operation: str) -> subprocess.CompletedProcess[str]:
        try:
            completed = subprocess.run(
                [str(self._executable), "--offline", *args],
                capture_output=True,
                encoding="utf-8",
                timeout=self._config.timeout,
                env=self._env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"llama-embedding {operation} timed out") from None
        except OSError, UnicodeError:
            raise RuntimeError(f"could not run or read llama-embedding {operation}") from None
        if completed.returncode:
            # Runtime diagnostics can include input text; do not copy them into logs.
            raise RuntimeError(
                f"llama-embedding {operation} exited with status {completed.returncode}"
            )
        return completed

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        """Encode a batch, preserving multiline text and literal escapes."""
        if not texts:
            return []
        if any(not text.strip() or _SEPARATOR in text or "\0" in text for text in texts):
            raise ValueError("embedding inputs must be nonblank and contain no separator or NUL")

        config = self._config
        budget = str(config.ctx_size)
        with TemporaryDirectory(prefix="kvcs-embedding-") as directory:
            prompt = Path(directory) / "inputs.txt"
            prompt.write_bytes(_SEPARATOR.join(texts).encode("utf-8"))
            output = self._run(
                [
                    "--model",
                    str(self._model),
                    "--binary-file",
                    str(prompt),
                    "--no-escape",
                    "--embd-separator",
                    _SEPARATOR,
                    "--embd-output-format",
                    "json",
                    "--embd-normalize",
                    "-1",
                    "--pooling",
                    config.pooling,
                    "--gpu-layers",
                    config.gpu_layers,
                    "--ctx-size",
                    budget,
                    "--batch-size",
                    budget,
                    "--ubatch-size",
                    budget,
                ],
                operation="encoding",
            ).stdout

        try:
            rows = json.loads(output)["data"]
            if not isinstance(rows, list) or len(rows) != len(texts):
                raise ValueError
            vectors = []
            for index, row in enumerate(rows):
                if type(row["index"]) is not int or row["index"] != index:
                    raise ValueError
                vector = row["embedding"]
                if not isinstance(vector, list):
                    raise ValueError
                vectors.append(vector)
        except KeyError, TypeError, ValueError:
            raise RuntimeError(
                "llama-embedding returned malformed or misaligned embeddings"
            ) from None
        return vectors

    def provenance(self) -> dict[str, object]:
        """Identify the exact model and the configured local runtime."""
        config = self._config
        return {
            "backend": "llama.cpp",
            "model": self._model.name,
            "model_sha256": self._model_hash,
            "executable": self._executable.name,
            "runtime_version": self._version,
            "config": {
                "pooling": config.pooling,
                "gpu_layers": config.gpu_layers,
                "ctx_size": config.ctx_size,
                "batch_size": config.ctx_size,
                "ubatch_size": config.ctx_size,
                "timeout_seconds": config.timeout,
                "runtime_normalization": "none",
                "offline": True,
            },
        }


def _unit_vector(values: Sequence[float]) -> tuple[float, ...]:
    try:
        if any(type(value) not in (int, float) for value in values):
            raise ValueError
        vector = tuple(float(value) for value in values)
        if not vector or not all(math.isfinite(value) for value in vector):
            raise ValueError
        norm = math.hypot(*vector)
        if not math.isfinite(norm) or norm == 0:
            raise ValueError
    except TypeError, OverflowError, ValueError:
        raise ValueError("embeddings must be nonempty, finite, nonzero numeric vectors") from None
    return tuple(value / norm for value in vector)


class EmbeddingRanker:
    """Score with L2 cosine and validate dimensions throughout one run."""

    def __init__(self, encoder: EmbeddingEncoder) -> None:
        self._encoder = encoder
        self._dimensions: int | None = None

    def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        """Return one cosine score per candidate in input order."""
        if not texts:
            return []
        vectors = self._encoder.encode([query, *texts])
        if len(vectors) != len(texts) + 1:
            raise ValueError("encoder must return one embedding per input")
        unit = [_unit_vector(vector) for vector in vectors]
        dimensions = len(unit[0])
        if any(len(vector) != dimensions for vector in unit) or self._dimensions not in {
            None,
            dimensions,
        }:
            raise ValueError("embedding dimensions must be consistent")
        self._dimensions = dimensions
        return [
            math.fsum(a * b for a, b in zip(unit[0], vector, strict=True)) for vector in unit[1:]
        ]

    def provenance(self) -> dict[str, object]:
        """Describe the encoder and the ranking policy used in the pilot."""
        return {
            **self._encoder.provenance(),
            "ranker": "embedding",
            "similarity": "l2_cosine",
            "tie_break": "record_id",
            "input_text": "verbatim",
            "dimensions": self._dimensions,
        }
