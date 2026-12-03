# SPDX-License-Identifier: Apache-2.0
"""Synthetic corpus loading and evidence helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kvcs_bench.types import Evidence


@dataclass(frozen=True, slots=True)
class Claim:
    """A structured policy claim attached to a block."""

    entity_id: str
    state_key: str
    value: str


@dataclass(frozen=True, slots=True)
class Block:
    """A source block with text and optional claims."""

    block_id: str
    text: str
    claims: tuple[Claim, ...]


@dataclass(frozen=True, slots=True)
class Document:
    """A versioned source document."""

    doc_id: str
    effective_from: str
    blocks: tuple[Block, ...]


@dataclass(frozen=True, slots=True)
class Corpus:
    """A named collection of documents."""

    corpus_id: str
    documents: tuple[Document, ...]

    def block(self, doc_id: str, block_id: str) -> Block:
        """Return a block by document and block ID.

        Args:
            doc_id: Document identifier.
            block_id: Block identifier.

        Returns:
            The matching block.

        Raises:
            KeyError: If the document or block does not exist.
        """
        for document in self.documents:
            if document.doc_id != doc_id:
                continue
            for block in document.blocks:
                if block.block_id == block_id:
                    return block
        raise KeyError(f"unknown block {doc_id}/{block_id}")

    def evidence(self, doc_id: str, block_id: str) -> Evidence:
        """Build an evidence reference for a block."""
        block = self.block(doc_id, block_id)
        return Evidence(
            doc_id=doc_id,
            block_id=block_id,
            quote_sha256=hashlib.sha256(block.text.encode("utf-8")).hexdigest(),
        )


def load_corpus(path: Path) -> Corpus:
    """Load a corpus JSON file.

    Args:
        path: Path to ``corpus.json``.

    Returns:
        A validated corpus.
    """
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    documents: list[Document] = []
    for doc_raw in raw["documents"]:
        blocks: list[Block] = []
        for block_raw in doc_raw["blocks"]:
            claims = tuple(
                Claim(
                    entity_id=str(claim["entity_id"]),
                    state_key=str(claim["state_key"]),
                    value=str(claim["value"]),
                )
                for claim in block_raw.get("claims", [])
            )
            blocks.append(
                Block(
                    block_id=str(block_raw["block_id"]),
                    text=str(block_raw["text"]),
                    claims=claims,
                )
            )
        documents.append(
            Document(
                doc_id=str(doc_raw["doc_id"]),
                effective_from=str(doc_raw["effective_from"]),
                blocks=tuple(blocks),
            )
        )
    return Corpus(corpus_id=str(raw["corpus_id"]), documents=tuple(documents))
