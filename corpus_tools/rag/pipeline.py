"""Build bounded RAG chunks and record the immutable inputs of a local index."""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable, Sequence

from .chunking import ChunkingConfig, chunk_markdown
from .models import ApprovedSource, ChunkRecord


INDEX_FORMAT_VERSION = "phase2-rag-v1"


def build_chunks(sources: Iterable[ApprovedSource], config: ChunkingConfig | None = None) -> list[ChunkRecord]:
    """Create chunks from approved artifacts and attach concise retrieval provenance."""
    config = config or ChunkingConfig()
    chunks: list[ChunkRecord] = []
    for source in sources:
        markdown = source.artifact_path.read_text(encoding="utf-8")
        for index, markdown_chunk in enumerate(chunk_markdown(markdown, config)):
            token = f"{source.canonical_work_id}:{source.artifact_hash}:{index}".encode("utf-8")
            chunk_id = hashlib.sha256(token).hexdigest()[:24]
            metadata: dict[str, str | int] = {
                "chunk_id": chunk_id,
                "chunk_index": index,
                "canonical_work_id": source.canonical_work_id,
                "source_book_id": source.source_book_id,
                "author": source.author,
                "title": source.title,
                "series": source.series,
                "series_order": source.series_order,
                "language": source.language,
                "source_hash": source.source_hash,
                "artifact_hash": source.artifact_hash,
                "approval_release": source.approval_release,
                "heading": markdown_chunk.heading,
            }
            chunks.append(ChunkRecord(chunk_id=chunk_id, text=markdown_chunk.text, metadata=metadata))
    seen: set[str] = set()
    duplicates: set[str] = set()
    for chunk in chunks:
        if chunk.chunk_id in seen:
            duplicates.add(chunk.chunk_id)
        seen.add(chunk.chunk_id)
    if duplicates:
        raise ValueError(f"duplicate chunk ids: {', '.join(sorted(duplicates))}")
    return chunks


def git_commit() -> str | None:
    """Best-effort revision capture; index contents remain valid outside a checkout."""
    repository = Path(__file__).resolve().parents[2]
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def write_index_manifest(
    *,
    directory: Path,
    backend: str,
    embedding_name: str,
    sources: Sequence[ApprovedSource],
    chunks: Sequence[ChunkRecord],
    config: ChunkingConfig,
) -> Path:
    """Write compact lineage metadata adjacent to a derived cache index."""
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": INDEX_FORMAT_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "backend": backend,
        "embedding": embedding_name,
        "chunking": {"max_chars": config.max_chars, "overlap_chars": config.overlap_chars},
        "git_commit": git_commit(),
        "source_count": len(sources),
        "chunk_count": len(chunks),
        "sources": [
            {
                "canonical_work_id": source.canonical_work_id,
                "source_book_id": source.source_book_id,
                "source_hash": source.source_hash,
                "artifact_hash": source.artifact_hash,
                "approval_release": source.approval_release,
            }
            for source in sources
        ],
    }
    target = directory / "index_manifest.json"
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
