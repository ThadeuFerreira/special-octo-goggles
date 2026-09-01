"""Tests for approved-only chunking and SQLite/Chroma retrieval parity."""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from corpus_tools.rag.chunking import ChunkingConfig, chunk_markdown
from corpus_tools.rag.evaluation import run_backend_evaluation
from corpus_tools.rag.pipeline import build_chunks
from corpus_tools.rag.sources import APPROVAL_FIELDS, load_approved_sources


def _write_csv(path: Path, fields: list[str] | tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _approved_fixture(tmp_path: Path, *, include: str = "yes", title: str = "A Narrow Road") -> tuple[Path, Path]:
    phase2 = tmp_path / "phase2"
    phase2.mkdir(parents=True)
    artifact = tmp_path / "extracted.md"
    artifact.write_text("# Arrival\n\nMira arrived at the narrow road after dusk.\n\n# Departure\n\nThe road led to the harbor.", encoding="utf-8")
    artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
    _write_csv(
        phase2 / "bibliography.csv",
        ["work_id", "source_book_id", "author", "title", "series", "series_order", "include"],
        [{"work_id": "work-1", "source_book_id": "1", "author": "A. Author", "title": title, "series": "Roads", "series_order": "1", "include": include}],
    )
    _write_csv(
        phase2 / "manifest.csv",
        ["file_id", "is_canonical", "file_decision", "work_id", "sha256", "stage2_status", "stage2_content_hash", "stage2_markdown_path"],
        [{"file_id": "1", "is_canonical": "yes", "file_decision": "candidate", "work_id": "work-1", "sha256": "source-hash", "stage2_status": "needs_review", "stage2_content_hash": artifact_hash, "stage2_markdown_path": str(artifact)}],
    )
    approvals = tmp_path / "approved_sources.csv"
    _write_csv(
        approvals,
        APPROVAL_FIELDS,
        [{"canonical_work_id": "work-1", "source_book_id": "1", "approval_status": "approved", "approval_release": "pilot-v1", "approved_at": "2026-09-01", "stage2_content_hash": artifact_hash, "language": "en", "notes": "visual sample reviewed"}],
    )
    return phase2, approvals


def test_approved_loader_requires_all_phase2_gates(tmp_path: Path) -> None:
    phase2, approvals = _approved_fixture(tmp_path)
    accepted = load_approved_sources(phase2_dir=phase2, approvals_path=approvals)
    assert len(accepted.sources) == 1
    assert accepted.sources[0].canonical_work_id == "work-1"
    assert accepted.sources[0].artifact_path.name == "extracted.md"

    phase2_no, approvals_no = _approved_fixture(tmp_path / "not-included", include="maybe")
    rejected = load_approved_sources(phase2_dir=phase2_no, approvals_path=approvals_no)
    assert rejected.sources == ()
    assert any("include decision is not yes" in reason for reason in rejected.rejected)

    phase2_omnibus, approvals_omnibus = _approved_fixture(tmp_path / "omnibus", title="Collected Works")
    omnibus = load_approved_sources(phase2_dir=phase2_omnibus, approvals_path=approvals_omnibus)
    assert omnibus.sources == ()
    assert any("omnibus" in reason for reason in omnibus.rejected)


def test_chunking_keeps_heading_context_and_enforces_bound(tmp_path: Path) -> None:
    config = ChunkingConfig(max_chars=240, overlap_chars=40)
    text = "# Frost Citadel\n\n" + ("The navigator repaired the chart before dawn. " * 30)
    chunks = chunk_markdown(text, config)
    assert len(chunks) > 2
    assert all(len(chunk.text) <= config.max_chars for chunk in chunks)
    assert all(chunk.heading == "Frost Citadel" for chunk in chunks)
    assert all(chunk.text.startswith("Frost Citadel") for chunk in chunks)

    phase2, approvals = _approved_fixture(tmp_path / "source")
    loaded = load_approved_sources(phase2_dir=phase2, approvals_path=approvals)
    records = build_chunks(loaded.sources, config)
    assert records
    assert all(record.metadata["canonical_work_id"] == "work-1" for record in records)
    assert len({record.chunk_id for record in records}) == len(records)


def test_sqlite_and_chroma_return_expected_fixture_chunks(tmp_path: Path) -> None:
    report = run_backend_evaluation(tmp_path / "backend-evaluation")
    assert report["passed"] is True
    assert report["sqlite_chunk_count"] == report["chroma_chunk_count"] == 3
    assert all(case["passed"] for case in report["cases"])
