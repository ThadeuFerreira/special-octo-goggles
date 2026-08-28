"""SQLite storage for the corpus inventory.

The database is deliberately separate from the scanned library.  Connections
are short-lived and use WAL mode so read-only reporting can run while scanning.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .paths import inventory_db_path

try:
    import sqlite_vec
    HAS_SQLITE_VEC = True
except ImportError:
    HAS_SQLITE_VEC = False


SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT NOT NULL UNIQUE,
    file_name TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    file_format TEXT NOT NULL CHECK (file_format IN ('pdf', 'epub')),
    file_hash TEXT NOT NULL,
    author_raw TEXT,
    author_norm TEXT,
    title_raw TEXT,
    title_norm TEXT,
    subtitle TEXT,
    series TEXT,
    series_order REAL,
    edition TEXT,
    publish_date TEXT,
    publisher TEXT,
    language TEXT,
    isbn TEXT,
    source TEXT NOT NULL DEFAULT 'local_library',
    rights_notes TEXT NOT NULL DEFAULT 'private_library_scan',
    is_canonical INTEGER NOT NULL DEFAULT 0 CHECK (is_canonical IN (0, 1)),
    dedup_group_id TEXT,
    needs_llm_refine INTEGER NOT NULL DEFAULT 0 CHECK (needs_llm_refine IN (0, 1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_books_hash ON books(file_hash);
CREATE INDEX IF NOT EXISTS idx_books_title_author ON books(title_norm, author_norm);
CREATE INDEX IF NOT EXISTS idx_books_dedup_group ON books(dedup_group_id);
CREATE INDEX IF NOT EXISTS idx_books_pending ON books(needs_llm_refine);

CREATE TABLE IF NOT EXISTS library_roots (
    path TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS books_silver (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL UNIQUE,
    canonical_id INTEGER,
    title TEXT NOT NULL,
    subtitle TEXT,
    author TEXT NOT NULL,
    series TEXT,
    series_order REAL,
    edition TEXT,
    publish_date TEXT,
    publisher TEXT,
    language TEXT,
    isbn TEXT,
    description TEXT,
    genres TEXT,
    subjects TEXT,
    table_of_contents TEXT,
    page_count INTEGER,
    word_count INTEGER,
    token_count INTEGER,
    chapter_count INTEGER,
    quality_score REAL,
    reading_level TEXT,
    ocr_applied INTEGER NOT NULL DEFAULT 0 CHECK (ocr_applied IN (0, 1)),
    extracted_text_path TEXT,
    content_hash TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    enrichment_source TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_silver_book_id ON books_silver(book_id);
CREATE INDEX IF NOT EXISTS idx_silver_author ON books_silver(author);
CREATE INDEX IF NOT EXISTS idx_silver_publish_date ON books_silver(publish_date);
CREATE INDEX IF NOT EXISTS idx_silver_page_count ON books_silver(page_count);
CREATE INDEX IF NOT EXISTS idx_silver_token_count ON books_silver(token_count);
CREATE INDEX IF NOT EXISTS idx_silver_status ON books_silver(status);
"""

_BOOK_COLUMNS = (
    "file_path", "file_name", "file_size", "file_format", "file_hash",
    "author_raw", "author_norm", "title_raw", "title_norm", "subtitle",
    "series", "series_order", "edition", "publish_date", "publisher",
    "language", "isbn", "source", "rights_notes", "needs_llm_refine",
    "metadata_json",
)

_SILVER_COLUMNS = (
    "book_id", "canonical_id", "title", "subtitle", "author", "series",
    "series_order", "edition", "publish_date", "publisher", "language",
    "isbn", "description", "genres", "subjects", "table_of_contents",
    "page_count", "word_count", "token_count", "chapter_count",
    "quality_score", "reading_level", "ocr_applied", "extracted_text_path",
    "content_hash", "status", "enrichment_source", "notes",
)


class CorpusDatabase:
    """Small database gateway; all values are parameterized before insertion."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path or inventory_db_path()).expanduser().resolve()
        self._initialized = False

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def initialize(self) -> None:
        if self._initialized:
            return
        with self.connect() as connection:
            connection.executescript(SCHEMA)
        self._initialized = True

    def _upsert_book(self, record: Mapping[str, Any], connection: sqlite3.Connection) -> int:
        """Upsert a row on an already-initialized connection."""
        values = dict(record)
        values.setdefault("source", "local_library")
        values.setdefault("rights_notes", "private_library_scan")
        if values.get("source") is None:
            values["source"] = "local_library"
        if values.get("rights_notes") is None:
            values["rights_notes"] = "private_library_scan"
        values["metadata_json"] = json.dumps(values.get("metadata_json", {}), ensure_ascii=False, sort_keys=True)
        placeholders = ", ".join(f":{column}" for column in _BOOK_COLUMNS)
        update_columns = ", ".join(
            f"{column}=excluded.{column}" for column in _BOOK_COLUMNS if column != "file_path"
        )
        sql = f"""
            INSERT INTO books ({", ".join(_BOOK_COLUMNS)}) VALUES ({placeholders})
            ON CONFLICT(file_path) DO UPDATE SET {update_columns}, updated_at=CURRENT_TIMESTAMP
        """
        connection.execute(sql, {column: values.get(column) for column in _BOOK_COLUMNS})
        row = connection.execute("SELECT id FROM books WHERE file_path = ?", (values["file_path"],)).fetchone()
        return int(row["id"])

    def upsert_book(self, record: Mapping[str, Any], connection: sqlite3.Connection | None = None) -> int:
        """Insert/update a book, optionally participating in a caller batch."""
        self.initialize()
        if connection is not None:
            return self._upsert_book(record, connection)
        with self.connect() as owned_connection:
            return self._upsert_book(record, owned_connection)

    def remember_library_root(self, root: str | Path) -> None:
        """Record a source root so later export commands can protect it."""
        self.initialize()
        value = str(Path(root).expanduser().resolve())
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO library_roots(path) VALUES (?)
                ON CONFLICT(path) DO UPDATE SET updated_at=CURRENT_TIMESTAMP
                """,
                (value,),
            )

    def assert_outside_library_roots(self, target: str | Path) -> None:
        """Reject database exports that would write into a scanned source tree."""
        candidate = Path(target).expanduser().resolve()
        self.initialize()
        with self.connect() as connection:
            roots = connection.execute("SELECT path FROM library_roots").fetchall()
        for row in roots:
            root = Path(row["path"])
            try:
                candidate.relative_to(root)
            except ValueError:
                continue
            raise ValueError(f"Output path must be outside read-only library directory: {root}")

    def fetch_books(self, where: str = "", params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        self.initialize()
        sql = "SELECT * FROM books"
        if where:
            sql += f" WHERE {where}"
        sql += " ORDER BY id"
        with self.connect() as connection:
            return connection.execute(sql, tuple(params)).fetchall()

    def update_dedup(self, groups: Mapping[int, tuple[str, bool]]) -> None:
        self.initialize()
        with self.connect() as connection:
            connection.execute("UPDATE books SET dedup_group_id = NULL, is_canonical = 0")
            connection.executemany(
                "UPDATE books SET dedup_group_id = ?, is_canonical = ?, updated_at=CURRENT_TIMESTAMP WHERE id = ?",
                ((group_id, int(is_canonical), book_id) for book_id, (group_id, is_canonical) in groups.items()),
            )

    def load_vector_extension(self, connection: sqlite3.Connection) -> bool:
        """Load sqlite-vec extension into the SQLite connection if available."""
        if not HAS_SQLITE_VEC:
            return False
        try:
            connection.enable_load_extension(True)
            sqlite_vec.load(connection)
            connection.enable_load_extension(False)
            return True
        except Exception:
            return False

    def init_vector_table(self, dimensions: int = 768, table_name: str = "book_embeddings") -> bool:
        """Initialize a vector virtual table using sqlite-vec vec0."""
        self.initialize()
        with self.connect() as connection:
            if not self.load_vector_extension(connection):
                return False
            connection.execute(
                f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS {table_name} USING vec0(
                    id INTEGER PRIMARY KEY,
                    book_id INTEGER,
                    chunk_index INTEGER,
                    embedding float[{dimensions}]
                )
                """
            )
            return True

    def upsert_silver(self, record: Mapping[str, Any], connection: sqlite3.Connection | None = None) -> int:
        """Insert or update an enriched silver record for a book."""
        self.initialize()
        values = dict(record)
        if "book_id" not in values:
            raise ValueError("book_id is required for books_silver")

        values.setdefault("ocr_applied", 0)
        values.setdefault("status", "pending")
        if values.get("ocr_applied") is None:
            values["ocr_applied"] = 0
        else:
            values["ocr_applied"] = 1 if values["ocr_applied"] else 0

        placeholders = ", ".join(f":{column}" for column in _SILVER_COLUMNS)
        update_columns = ", ".join(
            f"{column}=excluded.{column}" for column in _SILVER_COLUMNS if column != "book_id"
        )
        sql = f"""
            INSERT INTO books_silver ({", ".join(_SILVER_COLUMNS)}) VALUES ({placeholders})
            ON CONFLICT(book_id) DO UPDATE SET {update_columns}, updated_at=CURRENT_TIMESTAMP
        """

        def _do_upsert(conn: sqlite3.Connection) -> int:
            conn.execute(sql, {column: values.get(column) for column in _SILVER_COLUMNS})
            row = conn.execute("SELECT id FROM books_silver WHERE book_id = ?", (values["book_id"],)).fetchone()
            return int(row["id"])

        if connection is not None:
            return _do_upsert(connection)
        with self.connect() as owned_connection:
            return _do_upsert(owned_connection)

    def fetch_silver(self, where: str = "", params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        """Fetch silver records with optional WHERE clause."""
        self.initialize()
        sql = "SELECT * FROM books_silver"
        if where:
            sql += f" WHERE {where}"
        sql += " ORDER BY id"
        with self.connect() as connection:
            return connection.execute(sql, tuple(params)).fetchall()

    def fetch_catalog(
        self,
        *,
        author: str | None = None,
        title: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        min_pages: int | None = None,
        max_pages: int | None = None,
        min_tokens: int | None = None,
        max_tokens: int | None = None,
        file_format: str | None = None,
        is_canonical: bool | int | None = None,
        has_silver: bool | None = None,
        status: str | None = None,
        tier: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[sqlite3.Row]:
        """Query unified catalog joining books (bronze) with books_silver."""
        self.initialize()
        clauses: list[str] = []
        params: list[Any] = []

        if tier:
            # Curation tiers are stored as the first item in the JSON ``genres``
            # list.  LIKE keeps the query compatible with inventories created
            # without SQLite's JSON extension.
            clauses.append("LOWER(COALESCE(s.genres, '')) LIKE ?")
            params.append(f'%"{tier.lower().strip()}"%')

        if author:
            clauses.append("(b.author_norm LIKE ? OR b.author_raw LIKE ? OR s.author LIKE ?)")
            pat = f"%{author.lower().strip()}%"
            params.extend([pat, f"%{author.strip()}%", f"%{author.strip()}%"])

        if title:
            clauses.append("(b.title_norm LIKE ? OR b.title_raw LIKE ? OR s.title LIKE ?)")
            pat = f"%{title.lower().strip()}%"
            params.extend([pat, f"%{title.strip()}%", f"%{title.strip()}%"])

        if date_from:
            clauses.append("COALESCE(s.publish_date, b.publish_date) >= ?")
            params.append(str(date_from))

        if date_to:
            clauses.append("COALESCE(s.publish_date, b.publish_date) <= ?")
            params.append(str(date_to))

        if min_pages is not None:
            clauses.append("s.page_count >= ?")
            params.append(int(min_pages))

        if max_pages is not None:
            clauses.append("s.page_count <= ?")
            params.append(int(max_pages))

        if min_tokens is not None:
            clauses.append("s.token_count >= ?")
            params.append(int(min_tokens))

        if max_tokens is not None:
            clauses.append("s.token_count <= ?")
            params.append(int(max_tokens))

        if file_format:
            clauses.append("b.file_format = ?")
            params.append(file_format.lower().strip().lstrip("."))

        if is_canonical is not None:
            clauses.append("b.is_canonical = ?")
            params.append(1 if is_canonical else 0)

        if has_silver is not None:
            if has_silver:
                clauses.append("s.id IS NOT NULL")
            else:
                clauses.append("s.id IS NULL")

        if status:
            clauses.append("s.status = ?")
            params.append(status)

        where_clause = " WHERE " + " AND ".join(clauses) if clauses else ""
        pagination = ""
        if limit is not None:
            pagination += f" LIMIT {int(limit)}"
            if offset is not None:
                pagination += f" OFFSET {int(offset)}"

        sql = f"""
            SELECT 
                b.id AS book_id,
                b.file_path,
                b.file_name,
                b.file_size,
                b.file_format,
                b.file_hash,
                b.author_raw,
                b.author_norm,
                b.title_raw,
                b.title_norm,
                b.subtitle AS bronze_subtitle,
                b.series AS bronze_series,
                b.series_order AS bronze_series_order,
                b.edition AS bronze_edition,
                b.publish_date AS bronze_publish_date,
                b.publisher AS bronze_publisher,
                b.language AS bronze_language,
                b.isbn AS bronze_isbn,
                b.source,
                b.rights_notes,
                b.is_canonical,
                b.dedup_group_id,
                b.needs_llm_refine,
                b.created_at AS bronze_created_at,
                s.id AS silver_id,
                COALESCE(s.title, b.title_raw, b.title_norm) AS title,
                COALESCE(s.author, b.author_raw, b.author_norm) AS author,
                COALESCE(s.series, b.series) AS series,
                COALESCE(s.series_order, b.series_order) AS series_order,
                COALESCE(s.edition, b.edition) AS edition,
                COALESCE(s.publish_date, b.publish_date) AS publish_date,
                COALESCE(s.publisher, b.publisher) AS publisher,
                COALESCE(s.language, b.language) AS language,
                COALESCE(s.isbn, b.isbn) AS isbn,
                s.description,
                s.genres,
                s.subjects,
                s.table_of_contents,
                s.page_count,
                s.word_count,
                s.token_count,
                s.chapter_count,
                s.quality_score,
                s.reading_level,
                s.ocr_applied,
                s.extracted_text_path,
                s.content_hash,
                s.status AS silver_status,
                s.enrichment_source,
                s.updated_at AS silver_updated_at
            FROM books b
            LEFT JOIN books_silver s ON b.id = s.book_id
            {where_clause}
            ORDER BY b.id
            {pagination}
        """

        with self.connect() as connection:
            return connection.execute(sql, tuple(params)).fetchall()

    def stats(self) -> dict[str, int]:
        self.initialize()
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total_items,
                       SUM(CASE WHEN is_canonical = 1 THEN 1 ELSE 0 END) AS canonical_books,
                       SUM(CASE WHEN file_format = 'epub' THEN 1 ELSE 0 END) AS epub_items,
                       SUM(CASE WHEN file_format = 'pdf' THEN 1 ELSE 0 END) AS pdf_items,
                       SUM(CASE WHEN needs_llm_refine = 1 THEN 1 ELSE 0 END) AS pending_refinement,
                       SUM(CASE WHEN is_canonical = 0 AND dedup_group_id IS NOT NULL THEN 1 ELSE 0 END) AS alternate_editions
                FROM books
                """
            ).fetchone()
            silver_count = connection.execute("SELECT COUNT(*) FROM books_silver").fetchone()[0]
        res = {key: int(row[key] or 0) for key in row.keys()}
        res["silver_records"] = int(silver_count)
        return res
