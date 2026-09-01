"""Functional parity evaluation for SQLite and Chroma persistent indexes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import chromadb

from .chroma_backend import ChromaVectorBackend
from .embeddings import HashingEmbeddings
from .models import ChunkRecord
from .sqlite_backend import SQLiteVectorBackend


def _fixture_chunks() -> list[ChunkRecord]:
    """Tiny original texts that exercise ranking and metadata filtering safely."""
    records = [
        (
            "fixture-citadel",
            "Captain Mira crossed the frost citadel carrying a sealed navigation chart.",
            {"canonical_work_id": "fixture-core-1", "source_book_id": "1", "author": "A. Example", "title": "Frost Citadel", "series": "", "language": "en", "approval_release": "fixture-v1"},
        ),
        (
            "fixture-orchard",
            "Scholar Iven catalogued the violet orchard and its medicinal mosses.",
            {"canonical_work_id": "fixture-core-2", "source_book_id": "2", "author": "B. Example", "title": "Violet Orchard", "series": "", "language": "en", "approval_release": "fixture-v1"},
        ),
        (
            "fixture-citadel-alt",
            "The citadel archivist repaired a navigation chart after the winter storm.",
            {"canonical_work_id": "fixture-core-3", "source_book_id": "3", "author": "B. Example", "title": "Winter Archive", "series": "", "language": "en", "approval_release": "fixture-v1"},
        ),
    ]
    return [
        ChunkRecord(
            chunk_id=identifier,
            text=text,
            metadata={**metadata, "chunk_id": identifier, "chunk_index": 0, "heading": "Fixture", "source_hash": identifier, "artifact_hash": identifier},
        )
        for identifier, text, metadata in records
    ]


def run_backend_evaluation(output_root: Path) -> dict[str, object]:
    """Build two ephemeral-on-disk fixture indexes and compare retrieval behavior."""
    output_root = output_root.resolve()
    embeddings = HashingEmbeddings(dimensions=384)
    chunks = _fixture_chunks()
    sqlite = SQLiteVectorBackend(output_root / "sqlite" / "fixture.sqlite3", embeddings)
    chroma = ChromaVectorBackend(output_root / "chroma", embeddings)
    sqlite.initialize(replace=True)
    chroma.initialize(replace=True)
    sqlite.index(chunks)
    chroma.index(chunks)

    cases = (
        ("frost citadel navigation", {}, "fixture-citadel"),
        ("violet orchard moss", {"author": "B. Example"}, "fixture-orchard"),
        ("navigation chart", {"canonical_work_id": "fixture-core-3"}, "fixture-citadel-alt"),
    )
    results: list[dict[str, object]] = []
    for query, filters, expected_id in cases:
        sqlite_hits = sqlite.search(query, k=2, filters=filters)
        chroma_hits = chroma.search(query, k=2, filters=filters)
        sqlite_ids = [item.chunk_id for item in sqlite_hits]
        chroma_ids = [item.chunk_id for item in chroma_hits]
        passed = bool(sqlite_ids and chroma_ids) and sqlite_ids[0] == expected_id and chroma_ids[0] == expected_id
        results.append(
            {
                "query": query,
                "filters": filters,
                "expected_top_chunk": expected_id,
                "sqlite_ids": sqlite_ids,
                "chroma_ids": chroma_ids,
                "passed": passed,
            }
        )
    report: dict[str, object] = {
        "created_at": datetime.now(UTC).isoformat(),
        "fixture_only": True,
        "embedding": embeddings.name,
        "chroma_version": chromadb.__version__,
        "sqlite_chunk_count": sqlite.count(),
        "chroma_chunk_count": chroma.count(),
        "cases": results,
        "passed": all(bool(item["passed"]) for item in results),
    }
    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / "backend_evaluation.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report
