"""Deterministic exact and work-level deduplication for inventory records."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .db import CorpusDatabase
from .extractors.heuristics import clean_filename


class _DisjointSet:
    def __init__(self, values: list[int]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: int) -> int:
        if self.parent[value] != value:
            self.parent[value] = self.find(self.parent[value])
        return self.parent[value]

    def union(self, left: int, right: int) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root != right_root:
            self.parent[max(left_root, right_root)] = min(left_root, right_root)


def _canonical_score(book: Any) -> tuple[int, ...]:
    """Higher score wins; id is negated later to make ties deterministic."""
    metadata = book["metadata_json"] or "{}"
    file_name = Path(book["file_name"])
    clean_name = clean_filename(file_name.stem)
    is_clean_filename = clean_name == file_name.stem
    rich_fields = sum(bool(book[field]) for field in ("title_raw", "author_raw", "publish_date", "publisher", "language", "isbn", "series", "edition"))
    return (
        int(book["file_format"] == "epub"),
        rich_fields,
        int("error" not in metadata),
        int(is_clean_filename),
        int(bool(book["title_raw"] and book["author_raw"])),
        int(book["file_size"] > 0),
    )


def resolve_duplicates(database: CorpusDatabase) -> dict[str, int]:
    """Group byte-identical files and matching normalized works, then choose one."""
    books = database.fetch_books()
    if not books:
        return {"groups": 0, "canonical_books": 0, "alternate_editions": 0}

    sets = _DisjointSet([int(book["id"]) for book in books])
    by_hash: dict[str, list[int]] = defaultdict(list)
    by_work: dict[tuple[str, str], list[int]] = defaultdict(list)
    for book in books:
        book_id = int(book["id"])
        if book["file_hash"]:
            by_hash[book["file_hash"]].append(book_id)
        if book["title_norm"] and book["author_norm"]:
            by_work[(book["title_norm"], book["author_norm"])].append(book_id)
    for matches in [*by_hash.values(), *by_work.values()]:
        for match in matches[1:]:
            sets.union(matches[0], match)

    grouped: dict[int, list[Any]] = defaultdict(list)
    for book in books:
        grouped[sets.find(int(book["id"]))].append(book)

    assignments: dict[int, tuple[str, bool]] = {}
    for members in grouped.values():
        members.sort(key=lambda book: int(book["id"]))
        group_id = f"work-{int(members[0]['id']):08d}"
        winner = max(members, key=lambda book: (_canonical_score(book), -int(book["id"])))
        winner_id = int(winner["id"])
        for member in members:
            assignments[int(member["id"])] = (group_id, int(member["id"]) == winner_id)
    database.update_dedup(assignments)
    return {
        "groups": len(grouped),
        "canonical_books": len(grouped),
        "alternate_editions": len(books) - len(grouped),
    }
