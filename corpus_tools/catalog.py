"""Catalog query interface for searching and inspecting books in the corpus database.

Supports filtering by:
- Author
- Title / Keyword
- Date range (e.g. 2010 to 2024)
- Page count range
- Token count range
- Format (epub, pdf)
- Canonical status
- Enriched silver status
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from corpus_tools.db import CorpusDatabase, HAS_SQLITE_VEC
from corpus_tools.paths import inventory_db_path

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.json import JSON
    HAS_RICH = True
except ImportError:
    HAS_RICH = False


def format_size(size_bytes: int) -> str:
    """Format bytes to human readable string."""
    for unit in ["B", "KB", "MB", "GB"]:
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"


def print_book_card(book: dict[str, Any], console: Console | None = None) -> None:
    """Print a detailed view of a single book record."""
    if HAS_RICH and console:
        title = book.get("title") or book.get("title_raw") or "Untitled"
        author = book.get("author") or book.get("author_raw") or "Unknown"
        is_canon = "Yes [Canonical]" if book.get("is_canonical") else "No (Alternate Edition)"
        
        info_lines = [
            f"[bold cyan]Book ID:[/bold cyan] {book.get('book_id')}",
            f"[bold cyan]Title:[/bold cyan] {title}",
            f"[bold cyan]Author:[/bold cyan] {author}",
            f"[bold cyan]Series:[/bold cyan] {book.get('series') or 'N/A'} (Book {book.get('series_order') or 'N/A'})",
            f"[bold cyan]Publish Date:[/bold cyan] {book.get('publish_date') or 'Unknown'}",
            f"[bold cyan]Publisher:[/bold cyan] {book.get('publisher') or 'Unknown'}",
            f"[bold cyan]Language:[/bold cyan] {book.get('language') or 'Unknown'}",
            f"[bold cyan]ISBN:[/bold cyan] {book.get('isbn') or 'Unknown'}",
            f"[bold cyan]Format:[/bold cyan] {str(book.get('file_format')).upper()} ({format_size(book.get('file_size', 0))})",
            f"[bold cyan]Canonical:[/bold cyan] {is_canon}",
            f"[bold cyan]Dedup Group:[/bold cyan] {book.get('dedup_group_id') or 'None'}",
            f"[bold cyan]File Path:[/bold cyan] {book.get('file_path')}",
            f"[bold cyan]File Hash (SHA256):[/bold cyan] {book.get('file_hash')}",
            "",
            "[bold yellow]--- Silver Enriched Metadata ---[/bold yellow]",
            f"[bold cyan]Silver Status:[/bold cyan] {book.get('silver_status') or 'Not yet enriched (Bronze)'}",
            f"[bold cyan]Page Count:[/bold cyan] {book.get('page_count') if book.get('page_count') is not None else 'N/A'}",
            f"[bold cyan]Token Count:[/bold cyan] {book.get('token_count') if book.get('token_count') is not None else 'N/A'}",
            f"[bold cyan]Word Count:[/bold cyan] {book.get('word_count') if book.get('word_count') is not None else 'N/A'}",
            f"[bold cyan]Chapter Count:[/bold cyan] {book.get('chapter_count') if book.get('chapter_count') is not None else 'N/A'}",
            f"[bold cyan]Quality Score:[/bold cyan] {book.get('quality_score') if book.get('quality_score') is not None else 'N/A'}",
            f"[bold cyan]Reading Level:[/bold cyan] {book.get('reading_level') or 'N/A'}",
            f"[bold cyan]OCR Applied:[/bold cyan] {'Yes' if book.get('ocr_applied') else 'No'}",
            f"[bold cyan]Description:[/bold cyan] {book.get('description') or 'N/A'}",
            f"[bold cyan]Genres/Tags:[/bold cyan] {book.get('genres') or book.get('subjects') or 'N/A'}",
        ]
        console.print(Panel("\n".join(info_lines), title=f"[bold green]Book #{book.get('book_id')}: {title}[/bold green]", expand=False))
    else:
        print("=" * 60)
        for k, v in book.items():
            print(f"{k}: {v}")
        print("=" * 60)


def print_books_table(books: list[dict[str, Any]], console: Console | None = None) -> None:
    """Print tabular overview of books."""
    if not books:
        print("No books found matching criteria.")
        return

    if HAS_RICH and console:
        table = Table(title=f"Catalog Results ({len(books)} books)", show_lines=False, header_style="bold magenta")
        table.add_column("ID", style="cyan", width=6)
        table.add_column("Format", width=6)
        table.add_column("Title", style="bold white", max_width=35, overflow="ellipsis")
        table.add_column("Author", style="green", max_width=25, overflow="ellipsis")
        table.add_column("Date", width=10)
        table.add_column("Pages", justify="right", width=7)
        table.add_column("Tokens", justify="right", width=9)
        table.add_column("Canon", justify="center", width=6)
        table.add_column("Status", width=10)

        for b in books:
            table.add_row(
                str(b.get("book_id")),
                str(b.get("file_format", "")).upper(),
                str(b.get("title") or b.get("title_raw") or "Untitled"),
                str(b.get("author") or b.get("author_raw") or "Unknown"),
                str(b.get("publish_date") or "")[:10],
                str(b.get("page_count") if b.get("page_count") is not None else "-"),
                str(f"{b.get('token_count'):,}" if b.get("token_count") is not None else "-"),
                "YES" if b.get("is_canonical") else "-",
                str(b.get("silver_status") or "bronze"),
            )
        console.print(table)
    else:
        header = f"{'ID':<6} {'FMT':<5} {'CANON':<6} {'PAGES':<6} {'TOKENS':<8} {'AUTHOR':<25} {'TITLE'}"
        print(header)
        print("-" * len(header))
        for b in books:
            title = str(b.get("title") or b.get("title_raw") or "Untitled")[:40]
            author = str(b.get("author") or b.get("author_raw") or "Unknown")[:24]
            fmt = str(b.get("file_format", "")).upper()
            canon = "YES" if b.get("is_canonical") else "NO"
            pages = str(b.get("page_count") or "-")
            tokens = str(b.get("token_count") or "-")
            print(f"{b.get('book_id', ''):<6} {fmt:<5} {canon:<6} {pages:<6} {tokens:<8} {author:<25} {title}")


def query_catalog(
    db: CorpusDatabase,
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
    is_canonical: bool | None = None,
    has_silver: bool | None = None,
    status: str | None = None,
    tier: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Query books from the database and return list of dicts."""
    rows = db.fetch_catalog(
        author=author,
        title=title,
        date_from=date_from,
        date_to=date_to,
        min_pages=min_pages,
        max_pages=max_pages,
        min_tokens=min_tokens,
        max_tokens=max_tokens,
        file_format=file_format,
        is_canonical=is_canonical,
        has_silver=has_silver,
        status=status,
        tier=tier,
        limit=limit,
        offset=offset,
    )
    return [dict(row) for row in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query and inspect books in the corpus database.")
    parser.add_argument("--db", default=str(inventory_db_path()), help="Path to SQLite database")
    parser.add_argument("--author", "-a", help="Filter by author name (partial match)")
    parser.add_argument("--title", "-t", help="Filter by title (partial match)")
    parser.add_argument("--date-from", help="Filter by publication date (>= YYYY or YYYY-MM-DD)")
    parser.add_argument("--date-to", help="Filter by publication date (<= YYYY or YYYY-MM-DD)")
    parser.add_argument("--min-pages", type=int, help="Minimum number of pages (from silver table)")
    parser.add_argument("--max-pages", type=int, help="Maximum number of pages (from silver table)")
    parser.add_argument("--min-tokens", type=int, help="Minimum number of tokens")
    parser.add_argument("--max-tokens", type=int, help="Maximum number of tokens")
    parser.add_argument("--format", choices=["pdf", "epub"], help="Filter by format")
    parser.add_argument("--canonical-only", action="store_true", help="Only show canonical editions")
    parser.add_argument("--silver-only", action="store_true", help="Only show books with silver enriched data")
    parser.add_argument(
        "--tier",
        choices=[
            "grrm_core",
            "grrm_direct_influence",
            "sff_pillars",
            "scripts_and_novelizations",
            "general_unrelated",
        ],
        help="Filter by the curation/influence tier",
    )
    parser.add_argument("--status", help="Filter by silver status (pending, extracted, enriched, etc.)")
    parser.add_argument("--info", type=int, help="Display full details for a specific book ID")
    parser.add_argument("--stats", action="store_true", help="Display overall database statistics")
    parser.add_argument("--json", action="store_true", help="Output results in JSON format")
    parser.add_argument("--limit", type=int, default=50, help="Maximum results to return (default: 50)")
    parser.add_argument("--offset", type=int, default=0, help="Offset for pagination")

    args = parser.parse_args(argv)
    db = CorpusDatabase(args.db)
    console = Console() if HAS_RICH else None

    if args.stats:
        stats = db.stats()
        stats["sqlite_vec_available"] = HAS_SQLITE_VEC
        if args.json:
            print(json.dumps(stats, indent=2))
        elif HAS_RICH and console:
            console.print(Panel(
                f"[bold green]Total Books Scanned:[/bold green] {stats['total_items']:,}\n"
                f"[bold cyan]Canonical Titles:[/bold cyan] {stats['canonical_books']:,}\n"
                f"[bold blue]EPUB Files:[/bold blue] {stats['epub_items']:,}\n"
                f"[bold red]PDF Files:[/bold red] {stats['pdf_items']:,}\n"
                f"[bold yellow]Alternate / Duplicate Editions:[/bold yellow] {stats['alternate_editions']:,}\n"
                f"[bold magenta]Pending Refinement (Stage 2):[/bold magenta] {stats['pending_refinement']:,}\n"
                f"[bold white]Silver Enriched Records:[/bold white] {stats.get('silver_records', 0):,}\n"
                f"[bold green]Vector Extension (sqlite-vec):[/bold green] {'Enabled (v0.1.9)' if HAS_SQLITE_VEC else 'Not loaded'}",
                title="[bold yellow]Corpus Database Overview[/bold yellow]",
                expand=False
            ))
        else:
            print("Corpus Database Overview:")
            for k, v in stats.items():
                print(f"  {k}: {v}")
        return 0

    if args.info is not None:
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT b.id AS book_id, b.file_path, b.file_name, b.file_size, b.file_format,
                       b.file_hash, b.author_raw, b.author_norm, b.title_raw, b.title_norm,
                       b.subtitle AS bronze_subtitle, b.series AS bronze_series,
                       b.series_order AS bronze_series_order, b.edition AS bronze_edition,
                       b.publish_date AS bronze_publish_date, b.publisher AS bronze_publisher,
                       b.language AS bronze_language, b.isbn AS bronze_isbn, b.source,
                       b.rights_notes, b.is_canonical, b.dedup_group_id, b.needs_llm_refine,
                       b.metadata_json, b.created_at AS bronze_created_at,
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
                       s.description, s.genres, s.subjects, s.table_of_contents,
                       s.page_count, s.word_count, s.token_count, s.chapter_count,
                       s.quality_score, s.reading_level, s.ocr_applied,
                       s.extracted_text_path, s.content_hash, s.status AS silver_status,
                       s.enrichment_source, s.updated_at AS silver_updated_at
                FROM books b
                LEFT JOIN books_silver s ON b.id = s.book_id
                WHERE b.id = ?
                """,
                (args.info,),
            ).fetchone()

        if not row:
            print(f"Book with ID {args.info} not found.", file=sys.stderr)
            return 1
        book_dict = dict(row)
        if args.json:
            print(json.dumps(book_dict, indent=2, default=str))
        else:
            print_book_card(book_dict, console)
        return 0

    results = query_catalog(
        db,
        author=args.author,
        title=args.title,
        date_from=args.date_from,
        date_to=args.date_to,
        min_pages=args.min_pages,
        max_pages=args.max_pages,
        min_tokens=args.min_tokens,
        max_tokens=args.max_tokens,
        file_format=args.format,
        is_canonical=True if args.canonical_only else None,
        has_silver=True if args.silver_only else None,
        status=args.status,
        tier=args.tier,
        limit=args.limit,
        offset=args.offset,
    )

    if args.json:
        print(json.dumps(results, indent=2, default=str))
    else:
        print_books_table(results, console)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
