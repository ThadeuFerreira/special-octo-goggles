"""Conservative filename cleaning and normalization helpers.

The functions here intentionally retain the source filename elsewhere.  Their
output is only a best-effort metadata hint and is never used to rename files.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any


_ARTIFACT_RE = re.compile(
    r"\s*[\[(](?:z-?library(?:\.[\w.-]+)?|1lib(?:\.[\w.-]+)?|z-lib(?:\.[\w.-]+)?)[^\])}]*[\])}]",
    re.IGNORECASE,
)
_COPY_SUFFIX_RE = re.compile(r"\s*\((?:copy\s*)?\d+\)\s*$", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_SERIES_RE = re.compile(
    r"[\[(]\s*(?P<series>[^\[\]()]+?)\s*,\s*"
    r"(?:book|bk\.?|volume|vol\.?|#)\s*(?P<order>\d+(?:\.\d+)?)\s*[\])}]",
    re.IGNORECASE,
)
_SERIES_BARE_RE = re.compile(
    r"[\[(]\s*(?P<series>[^\[\]()]+?)\s+(?:book|bk\.?|volume|vol\.?|#)\s*"
    r"(?P<order>\d+(?:\.\d+)?)\s*[\])}]",
    re.IGNORECASE,
)
_SERIES_SUFFIX_RE = re.compile(
    r"\s*[\[(](?P<series>[^\[\]()]+?)[\s,;:-]+"
    r"(?:book|bk\.?|volume|vol\.?|#)\s*(?P<order>\d+(?:\.\d+)?)\s*[\])}]\s*$",
    re.IGNORECASE,
)
_EDGE_STOPWORDS = {"a", "an", "the"}


def clean_filename(value: str) -> str:
    """Remove common download artefacts while preserving book-identifying text."""
    value = _ARTIFACT_RE.sub("", value)
    value = _COPY_SUFFIX_RE.sub("", value)
    value = value.replace("_", " ")
    value = re.sub(r"(?<!\d)\.(?!\d)", " ", value)
    value = _SPACE_RE.sub(" ", value)
    return value.strip(" ._-\t")


def _ascii_fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _normalized_tokens(value: str) -> list[str]:
    value = _ascii_fold(value).casefold()
    value = value.replace("&", " and ")
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    tokens = [token for token in value.split() if token]
    while tokens and tokens[0] in _EDGE_STOPWORDS:
        tokens.pop(0)
    return tokens


def normalize_title(value: str | None) -> str | None:
    """Produce a stable, accent- and punctuation-insensitive title key."""
    if not value:
        return None
    normalized = " ".join(_normalized_tokens(value))
    return normalized or None


def normalize_author(value: str | None) -> str | None:
    """Produce a conservative author key, including ``Last, First`` variants."""
    if not value:
        return None
    people: list[str] = []
    for author in re.split(r"\s*(?:;|\band\b|&)\s*", value, flags=re.IGNORECASE):
        author = author.strip()
        if not author:
            continue
        if author.count(",") == 1:
            last, first = (part.strip() for part in author.split(",", 1))
            if last and first:
                author = f"{first} {last}"
        tokens = _normalized_tokens(author)
        if tokens:
            people.append(" ".join(tokens))
    return " | ".join(people) or None


def _find_series(value: str) -> tuple[str | None, float | None, tuple[int, int] | None]:
    for pattern in (_SERIES_RE, _SERIES_BARE_RE, _SERIES_SUFFIX_RE):
        match = pattern.search(value)
        if match:
            series = clean_filename(match.group("series")).strip(" ,;:-")
            try:
                order = float(match.group("order"))
            except ValueError:
                order = None
            return series or None, order, match.span()
    return None, None, None


def infer_filename_metadata(path: str | Path) -> dict[str, Any]:
    """Extract cautious title, author, and series hints from a path.

    An author is inferred only from the common ``Author - Title`` convention;
    ambiguous names are left unresolved for later refinement.
    """
    book_path = Path(path)
    stem = clean_filename(book_path.stem)
    series, order, span = _find_series(stem)
    if span:
        stem = clean_filename(f"{stem[:span[0]]} {stem[span[1]:]}")

    if not series:
        for parent in book_path.parents:
            if not parent.name:
                continue
            parent_series, parent_order, _ = _find_series(parent.name)
            if parent_series:
                series, order = parent_series, parent_order
                break

    author: str | None = None
    title = stem
    if " - " in stem:
        possible_author, possible_title = (part.strip() for part in stem.split(" - ", 1))
        # Avoid treating a short title fragment as an author.
        if len(possible_author) >= 3 and possible_title:
            author, title = possible_author, possible_title

    return {
        "title": title or None,
        "author": author,
        "series": series,
        "series_order": order,
        "clean_filename": clean_filename(book_path.stem),
    }

