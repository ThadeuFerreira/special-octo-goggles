"""Build review-only Phase 2 bibliography and file-selection manifests.

The generator never moves, copies, links, extracts, or deletes source books.  It
records source paths and deduplication decisions so a human can make the
literary inclusion decision in ``bibliography.csv`` before any data is promoted
to the approved-training area.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .curation import determine_curation_tier
from .paths import inventory_db_path, phase2_root


BIBLIOGRAPHY_FIELDS = [
    "work_id",
    "source_book_id",
    "author",
    "title",
    "series",
    "series_order",
    "year",
    "genre",
    "include",
    "decision_basis",
    "curation_tier",
    "curation_tag",
    "available_file_count",
    "stage2_text_status",
    "notes",
]

MANIFEST_FIELDS = [
    "file_id",
    "canonical_book_id",
    "work_id",
    "source_path",
    "file_format",
    "file_size",
    "sha256",
    "is_canonical",
    "dedup_group_id",
    "file_decision",
    "include",
    "curation_tier",
    "curation_tag",
    "silver_status",
    "stage2_status",
    "stage2_markdown_path",
    "stage2_content_hash",
    "review_status",
    "notes",
]

DEFAULT_DECISION_BASIS = "local catalog seed; requires bibliography review"


def _slug(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return value or "unidentified"


def _parse_curation(genres: str | None) -> tuple[str, str]:
    if not genres:
        return "unclassified", ""
    try:
        values = json.loads(genres)
    except json.JSONDecodeError:
        return "unclassified", genres
    if isinstance(values, list) and values:
        return str(values[0]), str(values[1]) if len(values) > 1 else ""
    return "unclassified", ""


def _year(value: str | None) -> str:
    match = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", value or "")
    return match.group(1) if match else ""


def _load_existing_bibliography(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as handle:
        return {row["source_book_id"]: row for row in csv.DictReader(handle) if row.get("source_book_id")}


def _query_rows(database: Path) -> list[dict[str, Any]]:
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT
                b.id AS book_id, b.file_path, b.file_format, b.file_size,
                b.file_hash, b.author_raw, b.author_norm, b.title_raw, b.title_norm, b.series,
                b.series_order, b.publish_date, b.is_canonical,
                b.dedup_group_id,
                s.genres, s.status AS silver_status,
                r.status AS stage2_status, r.markdown_path AS stage2_markdown_path,
                r.output_hash AS stage2_content_hash
            FROM books AS b
            LEFT JOIN books_silver AS s ON s.book_id = b.id
            LEFT JOIN stage2_runs AS r ON r.book_id = b.id
            ORDER BY b.id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def build_manifests(database: Path, output_dir: Path) -> dict[str, int]:
    """Write deterministic Phase 2 review manifests from one inventory snapshot."""
    rows = _query_rows(database)
    output_dir.mkdir(parents=True, exist_ok=True)
    bibliography_path = output_dir / "bibliography.csv"
    existing = _load_existing_bibliography(bibliography_path)

    canonical_by_group: dict[str, int] = {}
    files_per_group: Counter[str] = Counter()
    for row in rows:
        group = row.get("dedup_group_id") or f"book-{row['book_id']}"
        files_per_group[group] += 1
        if row["is_canonical"]:
            canonical_by_group[group] = row["book_id"]

    bibliography_rows: list[dict[str, str]] = []
    bibliographies: dict[int, dict[str, str]] = {}
    for row in rows:
        if not row["is_canonical"]:
            continue
        # Apply the reviewed classifier in-memory.  The source inventory is
        # intentionally read-only; its stored tags may lag a taxonomy fix.
        tier, tag, _ = determine_curation_tier(
            row.get("author_raw"),
            row.get("author_norm"),
            row.get("title_raw"),
            row.get("title_norm"),
            row.get("file_path"),
        )
        source_id = str(row["book_id"])
        prior = existing.get(source_id, {})
        generated = {
            "work_id": f"{_slug(tier)}-{row['book_id']}",
            "source_book_id": source_id,
            "author": row.get("author_raw") or "Unknown",
            "title": row.get("title_raw") or "Untitled",
            "series": row.get("series") or "",
            "series_order": str(row.get("series_order") or ""),
            "year": _year(row.get("publish_date")),
            "genre": tag,
            # No catalog tag is a substitute for the human bibliography decision.
            "include": "maybe",
            "decision_basis": DEFAULT_DECISION_BASIS,
            "curation_tier": tier,
            "curation_tag": tag,
            "available_file_count": str(files_per_group[row.get("dedup_group_id") or f"book-{row['book_id']}"]),
            "stage2_text_status": row.get("stage2_status") or "not_extracted",
            "notes": "Do not promote until include=yes is manually confirmed.",
        }
        # Always preserve the explicit yes/no/maybe decision.  Preserve the
        # remaining editorial metadata only after a reviewer replaces the
        # generated decision basis; otherwise a re-run refreshes it from the
        # current catalog and classifier.
        if prior.get("include"):
            generated["include"] = prior["include"]
        if prior.get("decision_basis") and prior["decision_basis"] != DEFAULT_DECISION_BASIS:
            for key in (
                "work_id",
                "author",
                "title",
                "series",
                "series_order",
                "year",
                "genre",
                "decision_basis",
                "notes",
            ):
                if prior.get(key):
                    generated[key] = prior[key]
        bibliography_rows.append(generated)
        bibliographies[row["book_id"]] = generated

    bibliography_rows.sort(key=lambda row: (row["author"].casefold(), row["title"].casefold(), row["work_id"]))
    with bibliography_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=BIBLIOGRAPHY_FIELDS)
        writer.writeheader()
        writer.writerows(bibliography_rows)

    manifest_rows: list[dict[str, str]] = []
    stage2_count = 0
    for row in rows:
        group = row.get("dedup_group_id") or f"book-{row['book_id']}"
        canonical_id = canonical_by_group.get(group, row["book_id"])
        bibliography = bibliographies.get(canonical_id)
        tier, tag, _ = determine_curation_tier(
            row.get("author_raw"),
            row.get("author_norm"),
            row.get("title_raw"),
            row.get("title_norm"),
            row.get("file_path"),
        )
        is_canonical = bool(row["is_canonical"])
        stage2_status = row.get("stage2_status") or "not_extracted"
        if row.get("stage2_markdown_path"):
            stage2_count += 1
        manifest_rows.append(
            {
                "file_id": str(row["book_id"]),
                "canonical_book_id": str(canonical_id),
                "work_id": bibliography["work_id"] if bibliography else "",
                "source_path": row.get("file_path") or "",
                "file_format": row.get("file_format") or "",
                "file_size": str(row.get("file_size") or ""),
                "sha256": row.get("file_hash") or "",
                "is_canonical": "yes" if is_canonical else "no",
                "dedup_group_id": row.get("dedup_group_id") or "",
                "file_decision": "candidate" if is_canonical else "superseded",
                "include": bibliography["include"] if bibliography else "maybe",
                "curation_tier": tier,
                "curation_tag": tag,
                "silver_status": row.get("silver_status") or "",
                "stage2_status": stage2_status,
                "stage2_markdown_path": row.get("stage2_markdown_path") or "",
                "stage2_content_hash": row.get("stage2_content_hash") or "",
                "review_status": "needs_bibliography_review" if is_canonical else "dedup_resolved",
                "notes": "Source file remains read-only; no raw files were copied or linked.",
            }
        )

    manifest_path = output_dir / "manifest.csv"
    with manifest_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(manifest_rows)

    tier_counts = Counter(row["curation_tier"] for row in bibliography_rows)
    include_counts = Counter(row["include"] for row in bibliography_rows)
    report = [
        "# Phase 2 Selection Gate",
        "",
        f"- Inventory snapshot: `{database}`",
        f"- Files with manifest rows: **{len(manifest_rows)}**",
        f"- Canonical work candidates: **{len(bibliography_rows)}**",
        f"- Stage 2 text artifacts referenced: **{stage2_count}** (still subject to review)",
        "- Source books were neither moved, copied, linked, nor modified.",
        "",
        "## Decision state",
        "",
        "The generated bibliography is a local-catalog seed, not an authoritative bibliography. "
        "Every new canonical work is `include=maybe` until manually confirmed against the project bibliography. "
        "Nothing from this workspace is approved for training.",
        "",
        "## Canonical candidates by curation tier",
        "",
        "| Tier | Canonical candidates |",
        "| --- | ---: |",
    ]
    report.extend(f"| {tier} | {count} |" for tier, count in sorted(tier_counts.items()))
    report.extend([
        "",
        "## Bibliography decisions",
        "",
        "| Decision | Works |",
        "| --- | ---: |",
    ])
    report.extend(f"| {decision} | {count} |" for decision, count in sorted(include_counts.items()))
    report.extend([
        "",
        "## Blocking gates",
        "",
        "- Human bibliography review has not set any work to `include=yes`.",
        "- Stage 2 pilot review remains required before any text is eligible for approval.",
        "- Omnibus overlap and scanned-text QA must be resolved per selected work.",
    ])
    (output_dir / "SELECTION_GATE.md").write_text("\n".join(report) + "\n", encoding="utf-8")

    return {
        "bibliography_rows": len(bibliography_rows),
        "manifest_rows": len(manifest_rows),
        "stage2_completed": stage2_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=inventory_db_path())
    parser.add_argument("--output", type=Path, default=phase2_root())
    args = parser.parse_args(argv)
    result = build_manifests(args.db.resolve(), args.output.resolve())
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
