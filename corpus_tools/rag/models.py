"""Small data contracts shared by the retrieval pipeline and its backends."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from langchain_core.documents import Document


@dataclass(frozen=True)
class ApprovedSource:
    """One explicitly approved Stage 2 artifact eligible for retrieval."""

    canonical_work_id: str
    source_book_id: str
    author: str
    title: str
    series: str
    series_order: str
    language: str
    source_hash: str
    artifact_hash: str
    approval_release: str
    artifact_path: Path


@dataclass(frozen=True)
class ChunkRecord:
    """A persisted text chunk with only retrieval-relevant provenance."""

    chunk_id: str
    text: str
    metadata: Mapping[str, str | int | float | bool]

    def document(self) -> Document:
        return Document(page_content=self.text, metadata=dict(self.metadata), id=self.chunk_id)


@dataclass(frozen=True)
class RetrievalResult:
    """One ranked match returned by a vector backend."""

    chunk_id: str
    text: str
    metadata: Mapping[str, str | int | float | bool]
    score: float


@dataclass(frozen=True)
class SourceLoadResult:
    """Approved source records plus transparent reasons for excluded records."""

    sources: tuple[ApprovedSource, ...]
    rejected: tuple[str, ...]
