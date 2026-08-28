"""Read-only corpus scanning and metadata orchestration."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from .db import CorpusDatabase
from .dedup import resolve_duplicates
from .extractors.epub import extract_epub_metadata
from .extractors.heuristics import infer_filename_metadata, normalize_author, normalize_title
from .extractors.pdf import extract_pdf_metadata


SUPPORTED_FORMATS = {".epub", ".pdf"}


@dataclass(frozen=True)
class ScanResult:
    discovered: int = 0
    indexed: int = 0
    errors: int = 0
    groups: int = 0
    canonical_books: int = 0
    alternate_editions: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file with read-only streaming I/O."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file_with_pdf_window(
    path: str | Path,
    *,
    chunk_size: int = 1024 * 1024,
    window_size: int = 8 * 1024 * 1024,
) -> tuple[str, bytes]:
    """Hash a PDF while retaining just enough data for native metadata parsing.

    This avoids a second full-file read for the fallback PDF extractor.  The
    retained buffer is at most 16 MiB, even for very large image-heavy books.
    """
    pdf_path = Path(path)
    total_size = pdf_path.stat().st_size
    digest = hashlib.sha256()
    if total_size <= window_size * 2:
        complete = bytearray()
        with pdf_path.open("rb") as handle:
            while chunk := handle.read(chunk_size):
                digest.update(chunk)
                complete.extend(chunk)
        return digest.hexdigest(), bytes(complete)

    head = bytearray()
    tail = bytearray()
    with pdf_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
            if len(head) < window_size:
                head.extend(chunk[: window_size - len(head)])
            tail.extend(chunk)
            if len(tail) > window_size:
                del tail[: len(tail) - window_size]
    break_marker = b"\n<!-- corpus_tools hash window break -->\n"
    return digest.hexdigest(), bytes(head) + break_marker + bytes(tail)


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _extract(path: Path, *, pdf_metadata_window: bytes | None = None) -> dict[str, Any]:
    if path.suffix.casefold() == ".epub":
        return extract_epub_metadata(path)
    return extract_pdf_metadata(path, fallback_data=pdf_metadata_window)


def _record_for(path: Path, root: Path) -> dict[str, Any]:
    hint = infer_filename_metadata(path)
    raw_metadata: dict[str, Any]
    failed = False
    if path.suffix.casefold() == ".pdf":
        file_hash, pdf_metadata_window = sha256_file_with_pdf_window(path)
    else:
        file_hash, pdf_metadata_window = sha256_file(path), None
    try:
        extracted = _extract(path, pdf_metadata_window=pdf_metadata_window)
        raw_metadata = dict(extracted.pop("raw", {}))
    except Exception as exc:  # inventory must continue across malformed files
        extracted = {}
        raw_metadata = {"extractor": "failed", "error": f"{type(exc).__name__}: {exc}"}
        failed = True

    title = extracted.get("title") or hint["title"]
    author = extracted.get("author") or hint["author"]
    series = extracted.get("series") or hint["series"]
    series_order = extracted.get("series_order")
    if series_order is None:
        series_order = hint["series_order"]
    title_norm = normalize_title(title)
    author_norm = normalize_author(author)
    # Missing publication data or incomplete series hints are deliberate Stage 2
    # review signals.  Standalone books are not flagged merely for no series.
    needs_refine = failed or not title_norm or not extracted.get("publish_date") or bool(series and series_order is None)
    stat = path.stat()
    raw_metadata["filename_heuristics"] = hint
    raw_metadata["relative_path"] = str(path.relative_to(root))
    return {
        "file_path": str(path.resolve()),
        "file_name": path.name,
        "file_size": stat.st_size,
        "file_format": path.suffix[1:].casefold(),
        "file_hash": file_hash,
        "author_raw": author,
        "author_norm": author_norm,
        "title_raw": title,
        "title_norm": title_norm,
        "subtitle": extracted.get("subtitle"),
        "series": series,
        "series_order": series_order,
        "edition": extracted.get("edition"),
        "publish_date": extracted.get("publish_date"),
        "publisher": extracted.get("publisher"),
        "language": extracted.get("language"),
        "isbn": extracted.get("isbn"),
        "source": "local_library",
        "rights_notes": "private_library_scan",
        "needs_llm_refine": int(needs_refine),
        "metadata_json": raw_metadata,
    }


def scan_directory(
    directory: str | Path,
    database: CorpusDatabase | None = None,
    *,
    progress: Callable[[Path], None] | None = None,
) -> ScanResult:
    """Inventory PDF/EPUB files without writing anywhere beneath ``directory``.

    The database must live outside the library root.  This invariant protects
    source collections even if a caller provides a custom database path.
    """
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Library directory does not exist: {root}")
    database = database or CorpusDatabase()
    if _is_within(database.path, root):
        raise ValueError("Database path must be outside the read-only library directory")

    discovered = indexed = errors = 0
    database.initialize()
    database.remember_library_root(root)
    with database.connect() as connection:
        for path in sorted(root.rglob("*"), key=lambda item: str(item).casefold()):
            if not path.is_file() or path.suffix.casefold() not in SUPPORTED_FORMATS:
                continue
            discovered += 1
            if progress:
                progress(path)
            try:
                database.upsert_book(_record_for(path, root), connection)
                indexed += 1
            except OSError:
                # Permission changes or a removed file can happen during scanning.
                errors += 1
    dedup = resolve_duplicates(database)
    return ScanResult(discovered, indexed, errors, **dedup)
