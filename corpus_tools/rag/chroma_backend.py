"""LangChain Chroma persistent backend using the same chunk contract as SQLite."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

from langchain_chroma import Chroma

from .embeddings import Embeddings
from .models import ChunkRecord, RetrievalResult


class ChromaVectorBackend:
    """On-disk Chroma HNSW index, suitable for comparison and later scale-up."""

    backend_name = "chroma-hnsw"
    collection_name = "approved_corpus_chunks"

    def __init__(self, directory: Path, embeddings: Embeddings) -> None:
        self.directory = directory.resolve()
        self.embeddings = embeddings
        self._store: Chroma | None = None

    def initialize(self, *, replace: bool = False) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        if replace:
            # This deletes only the named collection, never the surrounding
            # data-root directory nor any source/Stage 2 artifact.
            stale = Chroma(
                collection_name=self.collection_name,
                embedding_function=self.embeddings,
                persist_directory=str(self.directory),
            )
            stale.delete_collection()
        self._store = Chroma(
            collection_name=self.collection_name,
            embedding_function=self.embeddings,
            persist_directory=str(self.directory),
            collection_metadata={"hnsw:space": "cosine"},
        )

    @property
    def store(self) -> Chroma:
        if self._store is None:
            self.initialize()
        assert self._store is not None
        return self._store

    def index(self, chunks: Sequence[ChunkRecord]) -> None:
        if chunks:
            self.store.add_documents([chunk.document() for chunk in chunks], ids=[chunk.chunk_id for chunk in chunks])

    def search(self, query: str, *, k: int = 5, filters: Mapping[str, str] | None = None) -> list[RetrievalResult]:
        kwargs: dict[str, object] = {"k": k}
        if filters:
            kwargs["filter"] = dict(filters)
        matches = self.store.similarity_search_with_relevance_scores(query, **kwargs)
        return [
            RetrievalResult(
                chunk_id=str(document.id or document.metadata.get("chunk_id", "")),
                text=document.page_content,
                metadata=document.metadata,
                score=float(score),
            )
            for document, score in matches
        ]

    def count(self) -> int:
        return int(self.store._collection.count())
