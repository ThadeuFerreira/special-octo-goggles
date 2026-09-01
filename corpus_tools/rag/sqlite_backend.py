"""A small persistent SQLite exact-search baseline for vector backend comparison."""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Mapping, Sequence

from .embeddings import Embeddings
from .models import ChunkRecord, RetrievalResult


FILTER_FIELDS = {
    "canonical_work_id",
    "source_book_id",
    "author",
    "title",
    "series",
    "language",
    "approval_release",
}


class SQLiteVectorBackend:
    """Portable baseline that ranks every vector exactly; appropriate for small pilots."""

    backend_name = "sqlite-exact"

    def __init__(self, path: Path, embeddings: Embeddings) -> None:
        self.path = path.resolve()
        self.embeddings = embeddings

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self, *, replace: bool = False) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    canonical_work_id TEXT NOT NULL,
                    source_book_id TEXT NOT NULL,
                    author TEXT NOT NULL,
                    title TEXT NOT NULL,
                    series TEXT NOT NULL,
                    language TEXT NOT NULL,
                    approval_release TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_work ON chunks(canonical_work_id);
                CREATE INDEX IF NOT EXISTS idx_chunks_author ON chunks(author);
                """
            )
            if replace:
                connection.execute("DELETE FROM chunks")

    def index(self, chunks: Sequence[ChunkRecord]) -> None:
        if not chunks:
            return
        embeddings = self.embeddings.embed_documents([chunk.text for chunk in chunks])
        if len(embeddings) != len(chunks):
            raise ValueError("embedding provider returned an unexpected number of vectors")
        rows = []
        for chunk, vector in zip(chunks, embeddings):
            metadata = dict(chunk.metadata)
            rows.append(
                (
                    chunk.chunk_id,
                    str(metadata["canonical_work_id"]),
                    str(metadata["source_book_id"]),
                    str(metadata["author"]),
                    str(metadata["title"]),
                    str(metadata.get("series", "")),
                    str(metadata.get("language", "und")),
                    str(metadata.get("approval_release", "")),
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                    chunk.text,
                    json.dumps(vector),
                )
            )
        with self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO chunks (
                    chunk_id, canonical_work_id, source_book_id, author, title, series,
                    language, approval_release, metadata_json, text, embedding_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chunk_id) DO UPDATE SET
                    canonical_work_id=excluded.canonical_work_id,
                    source_book_id=excluded.source_book_id,
                    author=excluded.author,
                    title=excluded.title,
                    series=excluded.series,
                    language=excluded.language,
                    approval_release=excluded.approval_release,
                    metadata_json=excluded.metadata_json,
                    text=excluded.text,
                    embedding_json=excluded.embedding_json
                """,
                rows,
            )

    @staticmethod
    def _similarity(left: Sequence[float], right: Sequence[float]) -> float:
        denominator = math.sqrt(sum(x * x for x in left)) * math.sqrt(sum(y * y for y in right))
        return sum(x * y for x, y in zip(left, right)) / denominator if denominator else 0.0

    def search(self, query: str, *, k: int = 5, filters: Mapping[str, str] | None = None) -> list[RetrievalResult]:
        filters = dict(filters or {})
        unknown = set(filters).difference(FILTER_FIELDS)
        if unknown:
            raise ValueError(f"unsupported SQLite metadata filter(s): {', '.join(sorted(unknown))}")
        clauses = [f"{field} = ?" for field in filters]
        sql = "SELECT * FROM chunks"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            rows = connection.execute(sql, tuple(filters.values())).fetchall()
        query_vector = self.embeddings.embed_query(query)
        ranked = [
            RetrievalResult(
                chunk_id=row["chunk_id"],
                text=row["text"],
                metadata=json.loads(row["metadata_json"]),
                score=self._similarity(query_vector, json.loads(row["embedding_json"])),
            )
            for row in rows
        ]
        return sorted(ranked, key=lambda item: (-item.score, item.chunk_id))[:k]

    def count(self) -> int:
        with self._connect() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
