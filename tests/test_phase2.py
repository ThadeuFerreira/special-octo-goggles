from __future__ import annotations

import csv
import json
from pathlib import Path

from corpus_tools.catalog import query_catalog
from corpus_tools.curation import audit_curation, determine_curation_tier
from corpus_tools.db import CorpusDatabase
from corpus_tools.phase2 import build_manifests
from corpus_tools.stage2.schema import init_stage2_schema


def _book_payload(path: Path) -> dict[str, object]:
    return {
        "file_path": str(path),
        "file_name": path.name,
        "file_size": 42,
        "file_format": "epub",
        "file_hash": "phase2-test-hash",
        "author_raw": "George R. R. Martin",
        "author_norm": "george r r martin",
        "title_raw": "A Game of Thrones",
        "title_norm": "a game of thrones",
        "series": "A Song of Ice and Fire",
        "series_order": 1,
        "publish_date": "1996",
        "is_canonical": 1,
        "needs_llm_refine": 0,
        "metadata_json": {},
    }


def test_phase2_manifest_is_review_only_and_tier_queryable(tmp_path: Path) -> None:
    database = CorpusDatabase(tmp_path / "inventory.db")
    database.initialize()
    with database.connect() as connection:
        init_stage2_schema(connection)

    source = tmp_path / "game-of-thrones.epub"
    source.write_bytes(b"placeholder")
    book_id = database.upsert_book(_book_payload(source))
    with database.connect() as connection:
        connection.execute("UPDATE books SET is_canonical = 1 WHERE id = ?", (book_id,))
    database.upsert_silver(
        {
            "book_id": book_id,
            "canonical_id": book_id,
            "title": "A Game of Thrones",
            "author": "George R. R. Martin",
            "genres": json.dumps(["grrm_core", "grrm_primary_canon"]),
            "status": "curated",
        }
    )

    assert len(query_catalog(database, tier="grrm_core")) == 1
    assert query_catalog(database, tier="sff_pillars") == []
    assert audit_curation(database)["differences"] == []

    output = tmp_path / "phase2"
    result = build_manifests(database.path, output)
    assert result == {"bibliography_rows": 1, "manifest_rows": 1, "stage2_completed": 0}

    with (output / "bibliography.csv").open(encoding="utf-8", newline="") as handle:
        bibliography = list(csv.DictReader(handle))
    assert bibliography[0]["include"] == "maybe"
    assert bibliography[0]["curation_tier"] == "grrm_core"

    bibliography[0]["include"] = "yes"
    bibliography[0]["decision_basis"] = "reviewed against external bibliography"
    bibliography[0]["series"] = "ASOIAF"
    with (output / "bibliography.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=bibliography[0].keys())
        writer.writeheader()
        writer.writerows(bibliography)
    build_manifests(database.path, output)
    with (output / "bibliography.csv").open(encoding="utf-8", newline="") as handle:
        reviewed_bibliography = list(csv.DictReader(handle))
    assert reviewed_bibliography[0]["include"] == "yes"
    assert reviewed_bibliography[0]["series"] == "ASOIAF"

    with (output / "manifest.csv").open(encoding="utf-8", newline="") as handle:
        manifest = list(csv.DictReader(handle))
    assert manifest[0]["file_decision"] == "candidate"
    assert manifest[0]["source_path"] == str(source)
    gate = (output / "SELECTION_GATE.md").read_text(encoding="utf-8")
    assert "Human bibliography review has not set any work to `include=yes`." in gate


def test_curation_does_not_misclassify_alien_clay_as_a_script() -> None:
    tier, _, _ = determine_curation_tier(
        "Adrian Tchaikovsky",
        "adrian tchaikovsky",
        "Alien Clay",
        "alien clay",
    )
    assert tier == "sff_pillars"
