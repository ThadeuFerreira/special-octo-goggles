from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from corpus_tools.db import CorpusDatabase
from corpus_tools.dedup import resolve_duplicates
from corpus_tools.extractors.epub import extract_epub_metadata
from corpus_tools.extractors.heuristics import infer_filename_metadata, normalize_author, normalize_title
from corpus_tools.inventory import sha256_file, sha256_file_with_pdf_window, scan_directory


def _make_epub(path: Path, *, title: str = "The Cité", author: str = "Doe, Jane") -> None:
    container = """<?xml version='1.0'?>
    <container xmlns='urn:oasis:names:tc:opendocument:xmlns:container'>
      <rootfiles><rootfile full-path='OPS/book.opf'/></rootfiles>
    </container>"""
    opf = f"""<?xml version='1.0'?>
    <package xmlns='http://www.idpf.org/2007/opf' xmlns:dc='http://purl.org/dc/elements/1.1/'>
      <metadata>
        <dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>
        <dc:date>2020-05-01</dc:date><dc:language>en</dc:language>
        <dc:publisher>Example Press</dc:publisher><dc:identifier>978-0-306-40615-7</dc:identifier>
        <meta name='calibre:series' content='Solar Tales'/>
        <meta name='calibre:series_index'>2</meta>
      </metadata>
    </package>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OPS/book.opf", opf)


def _make_pdf(path: Path) -> None:
    path.write_bytes(
        b"%PDF-1.4\n1 0 obj << /Title (The Cite) /Author (Jane Doe) /CreationDate (D:20200101) >> endobj\n%%EOF"
    )


def test_epub_extracts_opf_and_dublin_core(tmp_path: Path) -> None:
    epub = tmp_path / "book.epub"
    _make_epub(epub)
    result = extract_epub_metadata(epub)
    assert result["title"] == "The Cité"
    assert result["author"] == "Doe, Jane"
    assert result["series"] == "Solar Tales"
    assert result["series_order"] == 2.0
    assert result["isbn"] == "9780306406157"


def test_filename_cleaning_and_normalization_are_stable() -> None:
    result = infer_filename_metadata("/library/Doe, Jane - The_Cité (Solar Tales, Book 3) (z-library.sk) (1).epub")
    assert result["title"] == "The Cité"
    assert result["author"] == "Doe, Jane"
    assert result["series"] == "Solar Tales"
    assert result["series_order"] == 3.0
    assert normalize_title("The Cité!") == "cite"
    assert normalize_author("Doe, Jane") == "jane doe"


def test_dedup_prefers_epub_over_matching_pdf(tmp_path: Path) -> None:
    database = CorpusDatabase(tmp_path / "inventory.db")
    common = {
        "file_size": 1,
        "author_raw": "Jane Doe",
        "author_norm": "jane doe",
        "title_raw": "Example Book",
        "title_norm": "example book",
        "subtitle": None,
        "series": None,
        "series_order": None,
        "edition": None,
        "publish_date": "2020",
        "publisher": None,
        "language": "en",
        "isbn": None,
        "source": "local_library",
        "rights_notes": "private_library_scan",
        "needs_llm_refine": 0,
        "metadata_json": {},
    }
    database.upsert_book({**common, "file_path": "C:/tmp/example.pdf", "file_name": "example.pdf", "file_format": "pdf", "file_hash": "a"})
    database.upsert_book({**common, "file_path": "C:/tmp/example.epub", "file_name": "example.epub", "file_format": "epub", "file_hash": "b"})
    summary = resolve_duplicates(database)
    books = database.fetch_books()
    assert summary == {"groups": 1, "canonical_books": 1, "alternate_editions": 1}
    assert [book["file_format"] for book in books if book["is_canonical"]] == ["epub"]


def test_scan_is_read_only_and_rejects_a_database_in_library(tmp_path: Path) -> None:
    library = tmp_path / "library"
    library.mkdir()
    epub = library / "Doe, Jane - The Cité.epub"
    pdf = library / "Doe, Jane - The Cite.pdf"
    _make_epub(epub)
    _make_pdf(pdf)
    before = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in library.iterdir()}
    database = CorpusDatabase(tmp_path / "inventory.db")
    result = scan_directory(library, database)
    after = {path.name: (path.stat().st_size, path.stat().st_mtime_ns) for path in library.iterdir()}
    assert result.discovered == result.indexed == 2
    assert after == before
    assert database.stats()["canonical_books"] == 1
    with pytest.raises(ValueError, match="outside"):
        scan_directory(library, CorpusDatabase(library / "never-create.db"))
    assert not (library / "never-create.db").exists()
    with pytest.raises(ValueError, match="outside"):
        database.assert_outside_library_roots(library / "never-write.csv")
    assert not (library / "never-write.csv").exists()


def test_pdf_hash_window_matches_standalone_hash(tmp_path: Path) -> None:
    pdf = tmp_path / "large.pdf"
    pdf.write_bytes(b"%PDF-1.4\n" + (b"a" * 1024 * 32) + b"\n%%EOF")
    combined_hash, window = sha256_file_with_pdf_window(pdf, window_size=1024)
    assert combined_hash == sha256_file(pdf)
    assert len(window) <= 1024 * 2 + 64


def test_cli_export_defaults_from_jsonl_suffix(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Smoke-test the public command path without relying on the host library.
    from corpus_tools.cli import main

    library = tmp_path / "library"
    library.mkdir()
    _make_epub(library / "Book.epub")
    db = tmp_path / "inventory.db"
    assert main(["--db", str(db), "scan", "--dir", str(library)]) == 0
    destination = tmp_path / "inventory.jsonl"
    assert main(["--db", str(db), "export", "--out", str(destination)]) == 0
    assert json.loads(destination.read_text(encoding="utf-8").splitlines()[0])["file_format"] == "epub"
    capsys.readouterr()


def test_silver_table_upsert_and_catalog_query(tmp_path: Path) -> None:
    from corpus_tools.catalog import query_catalog

    db = CorpusDatabase(tmp_path / "inventory.db")
    db.initialize()

    # Insert bronze book
    book_id = db.upsert_book({
        "file_path": "C:/tmp/test_book.epub",
        "file_name": "test_book.epub",
        "file_size": 1024,
        "file_format": "epub",
        "file_hash": "hash123",
        "author_raw": "Adrian Tchaikovsky",
        "author_norm": "adrian tchaikovsky",
        "title_raw": "Alien Clay",
        "title_norm": "alien clay",
        "subtitle": None,
        "series": None,
        "series_order": None,
        "edition": None,
        "publish_date": "2024-02-23",
        "publisher": "Pan Macmillan",
        "language": "en",
        "isbn": "9781035013777",
        "source": "local_library",
        "rights_notes": "private_library_scan",
        "needs_llm_refine": 0,
        "metadata_json": {},
    })

    # Upsert silver enriched data
    silver_id = db.upsert_silver({
        "book_id": book_id,
        "canonical_id": book_id,
        "title": "Alien Clay",
        "subtitle": "A Novel",
        "author": "Adrian Tchaikovsky",
        "publish_date": "2024-02-23",
        "page_count": 384,
        "token_count": 142000,
        "word_count": 108000,
        "quality_score": 0.95,
        "reading_level": "College",
        "status": "enriched",
    })
    assert silver_id > 0

    # Query with filters
    results = query_catalog(db, author="Tchaikovsky", min_pages=300, min_tokens=100000)
    assert len(results) == 1
    assert results[0]["title"] == "Alien Clay"
    assert results[0]["page_count"] == 384
    assert results[0]["token_count"] == 142000

    # Test filtering out by max_pages
    assert len(query_catalog(db, max_pages=200)) == 0


def test_sqlite_vec_vector_table_init(tmp_path: Path) -> None:
    from corpus_tools.db import HAS_SQLITE_VEC

    db = CorpusDatabase(tmp_path / "inventory.db")
    db.initialize()
    success = db.init_vector_table(dimensions=768)
    assert success == HAS_SQLITE_VEC

