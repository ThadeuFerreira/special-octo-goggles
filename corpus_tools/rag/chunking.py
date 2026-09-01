"""Structure-aware Markdown chunking with bounded, traceable chunks."""

from __future__ import annotations

import re
from dataclasses import dataclass


HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
WHITESPACE_RE = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class ChunkingConfig:
    """Character bounds chosen to keep cited context readable and inspectable."""

    max_chars: int = 1_500
    overlap_chars: int = 180

    def __post_init__(self) -> None:
        if self.max_chars < 200:
            raise ValueError("max_chars must be at least 200")
        if not 0 <= self.overlap_chars < self.max_chars // 2:
            raise ValueError("overlap_chars must be non-negative and less than half max_chars")


@dataclass(frozen=True)
class MarkdownChunk:
    text: str
    heading: str


def _clean(text: str) -> str:
    return WHITESPACE_RE.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _split_text(text: str, capacity: int, overlap: int) -> list[str]:
    """Split at whitespace where possible, preserving a small continuity tail."""
    cleaned = _clean(text)
    if not cleaned:
        return []
    result: list[str] = []
    start = 0
    while start < len(cleaned):
        stop = min(start + capacity, len(cleaned))
        if stop < len(cleaned):
            lower_bound = start + max(capacity // 2, 1)
            candidate = cleaned.rfind(" ", lower_bound, stop + 1)
            if candidate > start:
                stop = candidate
        piece = cleaned[start:stop].strip()
        if piece:
            result.append(piece)
        if stop >= len(cleaned):
            break
        next_start = max(stop - overlap, start + 1)
        while next_start < len(cleaned) and cleaned[next_start].isspace():
            next_start += 1
        start = next_start
    return result


def chunk_markdown(markdown: str, config: ChunkingConfig | None = None) -> list[MarkdownChunk]:
    """Create bounded chunks and carry the most recent Markdown heading as context."""
    config = config or ChunkingConfig()
    heading = ""
    sections: list[tuple[str, list[str]]] = []
    body: list[str] = []

    def flush() -> None:
        nonlocal body
        if body:
            sections.append((heading, body))
            body = []

    for raw_line in markdown.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        match = HEADING_RE.match(raw_line)
        if match:
            flush()
            heading = _clean(match.group(2))
            continue
        if raw_line.strip() == "---":
            flush()
            continue
        body.append(raw_line)
    flush()

    chunks: list[MarkdownChunk] = []
    for section_heading, lines in sections:
        section_text = "\n".join(lines)
        prefix = f"{section_heading}\n\n" if section_heading else ""
        capacity = config.max_chars - len(prefix)
        if capacity < 80:
            # An implausibly long heading is metadata, not a reason to permit
            # an oversized chunk.  Truncate only the repeated text prefix.
            prefix = prefix[: config.max_chars - 80].rstrip() + "\n\n"
            capacity = config.max_chars - len(prefix)
        for piece in _split_text(section_text, capacity, config.overlap_chars):
            text = f"{prefix}{piece}".strip()
            if text:
                chunks.append(MarkdownChunk(text=text, heading=section_heading))
    return chunks
