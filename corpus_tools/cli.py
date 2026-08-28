"""Command line management interface for the corpus inventory."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from .db import CorpusDatabase
from .dedup import resolve_duplicates
from .inventory import scan_directory
from .paths import inventory_db_path


def _json_print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _rows(database: CorpusDatabase, canonical_only: bool) -> list[dict[str, Any]]:
    query = "is_canonical = 1" if canonical_only else ""
    return [dict(row) for row in database.fetch_books(query)]


def _export(database: CorpusDatabase, out: Path, output_format: str, canonical_only: bool) -> int:
    rows = _rows(database, canonical_only)
    out = out.expanduser().resolve()
    database.assert_outside_library_roots(out)
    if output_format == "csv":
        fieldnames = list(rows[0]) if rows else ["id", "file_path", "file_name"]
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    else:
        with out.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read-only PDF/EPUB corpus inventory")
    parser.add_argument("--db", default=str(inventory_db_path()), help="SQLite database path (outside scanned library)")
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="scan a directory and update inventory")
    scan.add_argument("--dir", required=True, dest="directory", help="read-only source library directory")
    subparsers.add_parser("dedup", help="recompute duplicate groups and canonical editions")
    subparsers.add_parser("stats", help="show inventory counts")
    export = subparsers.add_parser("export", help="export inventory as CSV or JSONL")
    export.add_argument("--out", required=True, help="destination file outside any scanned source library")
    export.add_argument("--format", choices=("csv", "jsonl"), help="defaults from --out suffix")
    export.add_argument("--canonical-only", action="store_true", help="export only selected canonical editions")
    pending = subparsers.add_parser("list-pending", help="list Stage 2 metadata/refinement candidates")
    pending.add_argument("--limit", type=int, default=100, help="maximum rows to show")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    database = CorpusDatabase(args.db)
    if args.command == "scan":
        result = scan_directory(args.directory, database, progress=lambda path: print(f"Scanning: {path}", file=sys.stderr))
        _json_print(result.as_dict())
        return 0
    if args.command == "dedup":
        _json_print(resolve_duplicates(database))
        return 0
    if args.command == "stats":
        _json_print(database.stats())
        return 0
    if args.command == "export":
        out = Path(args.out)
        output_format = args.format or ("jsonl" if out.suffix.casefold() == ".jsonl" else "csv")
        count = _export(database, out, output_format, args.canonical_only)
        _json_print({"exported": count, "path": str(out.resolve()), "format": output_format})
        return 0
    if args.command == "list-pending":
        rows = database.fetch_books("needs_llm_refine = 1")[: max(args.limit, 0)]
        _json_print([dict(row) for row in rows])
        return 0
    parser.error(f"Unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
