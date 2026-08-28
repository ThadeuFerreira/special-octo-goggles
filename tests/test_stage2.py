"""Unit and integration tests for Stage 2 text extraction and pilot quality gate."""

from __future__ import annotations

import zipfile
from pathlib import Path

import fitz
import pytest

from corpus_tools.db import CorpusDatabase
from corpus_tools.stage2.classifier import classify_epub, classify_pdf
from corpus_tools.stage2.config import Stage2Config
from corpus_tools.stage2.extractors.epub_native import extract_epub_native
from corpus_tools.stage2.page_sampler import get_deterministic_sample_pages, sample_and_render_review_pages
from corpus_tools.stage2.proper_nouns import extract_proper_noun_candidates
from corpus_tools.stage2.runner import process_book_stage2
from corpus_tools.stage2.schema import init_stage2_schema


def _create_sample_epub(path: Path) -> None:
    container = """<?xml version='1.0'?>
    <container xmlns='urn:oasis:names:tc:opendocument:xmlns:container'>
      <rootfiles><rootfile full-path='OPS/book.opf'/></rootfiles>
    </container>"""
    opf = """<?xml version='1.0'?>
    <package xmlns='http://www.idpf.org/2007/opf' xmlns:dc='http://purl.org/dc/elements/1.1/'>
      <metadata>
        <dc:title>Alien Clay</dc:title>
        <dc:creator>Adrian Tchaikovsky</dc:creator>
      </metadata>
      <manifest>
        <item id='ch1' href='ch1.xhtml' media-type='application/xhtml+xml'/>
      </manifest>
      <spine>
        <itemref idref='ch1'/>
      </spine>
    </package>"""
    ch1 = """<?xml version='1.0' encoding='utf-8'?>
    <!DOCTYPE html>
    <html xmlns="http://www.w3.org/1999/xhtml">
    <head><title>Chapter 1</title></head>
    <body>
      <h1>Chapter 1: The Landing</h1>
      <p>Professor Arton arrived at the Kiln labour camp. He met Commander Omiros near the boundary fence.</p>
      <p>The flora on this world was unlike anything seen in the solar system.</p>
    </body>
    </html>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OPS/book.opf", opf)
        archive.writestr("OPS/ch1.xhtml", ch1)


def _create_sample_pdf(path: Path) -> None:
    doc = fitz.open()
    for page_num in range(1, 15):
        page = doc.new_page(width=612, height=792)
        page.insert_text((50, 50), f"Section {page_num}: Overview and Analysis", fontsize=16)
        page.insert_text((50, 100), f"This is page {page_num} of the digital PDF document with clean font glyph layers.", fontsize=11)
    doc.save(str(path))
    doc.close()


def test_stage2_epub_classification_and_native_extraction(tmp_path: Path) -> None:
    epub_path = tmp_path / "sample.epub"
    _create_sample_epub(epub_path)

    # Test classification
    class_res = classify_epub(1, epub_path)
    assert class_res.route == "epub_native"
    assert class_res.glyph_char_count > 50

    # Test native extraction
    ext_res = extract_epub_native(epub_path)
    assert "Chapter 1: The Landing" in ext_res["markdown"]
    assert "Professor Arton" in ext_res["markdown"]
    assert ext_res["word_count"] > 10
    assert ext_res["chapter_count"] == 1


def test_stage2_pdf_classification(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sample.pdf"
    _create_sample_pdf(pdf_path)

    class_res = classify_pdf(2, pdf_path)
    assert class_res.route == "marker_fast"
    assert class_res.page_or_spine_count == 14
    assert not class_res.is_scanned


def test_deterministic_page_sampler(tmp_path: Path) -> None:
    # Deterministic seeding: same hash must always produce identical page samples
    seed1 = "a1b2c3d4e5f6"
    pages1 = get_deterministic_sample_pages(total_pages=50, seed_key=seed1, count=10)
    pages2 = get_deterministic_sample_pages(total_pages=50, seed_key=seed1, count=10)
    assert pages1 == pages2
    assert len(pages1) == 10
    assert min(pages1) >= 1
    assert max(pages1) <= 50

    # Different hash produces different sample
    seed2 = "f6e5d4c3b2a1"
    pages3 = get_deterministic_sample_pages(total_pages=50, seed_key=seed2, count=10)
    assert pages1 != pages3


def test_proper_nouns_and_anomaly_detection() -> None:
    text = """
    Adrian Tchaikovsky wrote Alien Clay. Commander Omiros commanded the Kiln settlement.
    The system detected an artifact with 1ntroduction and Tchaik0vsky spelling error.
    """
    nouns = extract_proper_noun_candidates(text, metadata={"author": "Adrian Tchaikovsky", "title": "Alien Clay"})
    candidate_terms = [c["term"] for c in nouns["candidates"]]
    assert any("Adrian Tchaikovsky" in t for t in candidate_terms)
    assert any("Kiln" in t for t in candidate_terms)
    assert any("Omiros" in t for t in candidate_terms)
    # Check that anomalies were flagged
    anomaly_terms = [a["term"] for a in nouns["anomalies"]]
    assert "1ntroduction" in anomaly_terms or "Tchaik0vsky" in anomaly_terms


def test_full_single_book_stage2_run(tmp_path: Path) -> None:
    db_path = tmp_path / "test_stage2.db"
    db = CorpusDatabase(db_path)
    db.initialize()
    with db.connect() as conn:
        init_stage2_schema(conn)

    epub_path = tmp_path / "book.epub"
    _create_sample_epub(epub_path)

    book_id = db.upsert_book({
        "file_path": str(epub_path),
        "file_name": "book.epub",
        "file_size": epub_path.stat().st_size,
        "file_format": "epub",
        "file_hash": "hash_sample_123",
        "author_raw": "Adrian Tchaikovsky",
        "author_norm": "adrian tchaikovsky",
        "title_raw": "Alien Clay",
        "title_norm": "alien clay",
        "publish_date": "2024",
        "is_canonical": 1,
        "needs_llm_refine": 0,
        "metadata_json": {},
    })

    # Configure custom test Stage2 output dir in tmp_path
    from corpus_tools.stage2 import config as stage2_cfg_module
    custom_cfg = Stage2Config(base_dir=tmp_path / "stage2_out")
    stage2_cfg_module.config = custom_cfg

    res = process_book_stage2(
        book_id=book_id,
        file_path=epub_path,
        file_format="epub",
        source_hash="hash_sample_123",
        route="epub_native",
        db=db,
        metadata={"title": "Alien Clay", "author": "Adrian Tchaikovsky", "publish_date": "2024"},
    )

    assert res["status"] == "success"
    assert Path(res["markdown_path"]).exists()
    assert Path(res["sidecar_path"]).exists()

    # Verify silver database update
    silver_row = db.fetch_silver("book_id = ?", (book_id,))
    assert len(silver_row) == 1
    assert silver_row[0]["word_count"] > 10
    assert silver_row[0]["status"] == "needs_review"
