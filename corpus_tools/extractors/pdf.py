"""Read-only PDF Info dictionary and XMP metadata extraction."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


_INFO_KEY_RE = re.compile(
    rb"/(Title|Author|Subject|Creator|Producer|CreationDate|ModDate)\s*"
    rb"(\((?:\\.|[^\\)])*\)|<[^>]*>)",
    re.DOTALL,
)
_XMP_RE = re.compile(rb"<x:xmpmeta\b[\s\S]*?</x:xmpmeta\s*>", re.IGNORECASE)
_FALLBACK_WINDOW_BYTES = 8 * 1024 * 1024


def _pdf_string(value: bytes) -> str:
    if value.startswith(b"<") and value.endswith(b">"):
        try:
            value = bytes.fromhex(re.sub(rb"\s+", b"", value[1:-1]).decode("ascii"))
        except (ValueError, UnicodeDecodeError):
            return ""
    elif value.startswith(b"(") and value.endswith(b")"):
        value = value[1:-1]
        value = re.sub(rb"\\([nrtbf()\\])", lambda m: {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(m.group(1), m.group(1)), value)
        value = re.sub(rb"\\([0-7]{1,3})", lambda m: bytes([int(m.group(1), 8)]), value)
    if value.startswith((b"\xfe\xff", b"\xff\xfe")):
        try:
            return value.decode("utf-16")
        except UnicodeDecodeError:
            pass
    return value.decode("latin-1", errors="replace").strip()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].casefold()


def _xmp_values(data: bytes) -> dict[str, str]:
    match = _XMP_RE.search(data)
    if not match:
        return {}
    try:
        root = ET.fromstring(match.group(0))
    except ET.ParseError:
        return {"xmp_parse_error": "invalid XMP XML"}

    wanted = {
        "title": "title",
        "creator": "author",
        "createdate": "publish_date",
        "metadatadate": "modified_date",
        "description": "subject",
        "keywords": "keywords",
    }
    results: dict[str, str] = {}
    for element in root.iter():
        key = wanted.get(_local_name(element.tag))
        if not key:
            continue
        value = " ".join("".join(element.itertext()).split())
        if value and key not in results:
            results[key] = value
    return results


def _extract_with_pypdf(path: Path) -> dict[str, Any] | None:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        reader = PdfReader(str(path), strict=False)
        info = reader.metadata or {}
        raw = {str(key): str(value) for key, value in info.items() if value is not None}
        return {
            "title": str(info.get("/Title")) if info.get("/Title") else None,
            "author": str(info.get("/Author")) if info.get("/Author") else None,
            "publish_date": str(info.get("/CreationDate")) if info.get("/CreationDate") else None,
            "raw": {"extractor": "pypdf", "info": raw},
        }
    except Exception as exc:  # corrupt/encrypted PDFs should not halt an inventory run
        return {"raw": {"extractor": "pypdf", "error": f"{type(exc).__name__}: {exc}"}}


def _metadata_window(path: Path) -> bytes:
    """Read only the useful ends of a PDF when a full parser is unavailable.

    PDF Info dictionaries tend to be near the trailer and XMP is normally near
    either end.  Keeping this bounded prevents a malformed giant PDF from
    becoming an inventory-memory problem.
    """
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size <= _FALLBACK_WINDOW_BYTES * 2:
            return handle.read()
        head = handle.read(_FALLBACK_WINDOW_BYTES)
        handle.seek(-_FALLBACK_WINDOW_BYTES, 2)
        return head + b"\n<!-- corpus_tools window break -->\n" + handle.read(_FALLBACK_WINDOW_BYTES)


def extract_pdf_metadata(path: str | Path, *, fallback_data: bytes | None = None) -> dict[str, Any]:
    """Read native metadata without rendering, OCRing, or changing the PDF."""
    pdf_path = Path(path)
    pypdf_result = _extract_with_pypdf(pdf_path)
    # The fallback is also used to supplement pypdf with simple embedded XMP.
    data = fallback_data if fallback_data is not None else _metadata_window(pdf_path)
    info: dict[str, str] = {}
    for key, value in _INFO_KEY_RE.findall(data):
        decoded = _pdf_string(value)
        if decoded:
            info[key.decode("ascii").casefold()] = decoded
    xmp = _xmp_values(data)

    result = pypdf_result or {}
    raw = result.setdefault("raw", {})
    raw.setdefault("extractor", "pdf-fallback")
    raw["info"] = info
    if xmp:
        raw["xmp"] = xmp
    result["title"] = result.get("title") or xmp.get("title") or info.get("title")
    result["author"] = result.get("author") or xmp.get("author") or info.get("author")
    result["publish_date"] = result.get("publish_date") or xmp.get("publish_date") or info.get("creationdate")
    result["publisher"] = result.get("publisher") or None
    result["language"] = result.get("language") or None
    result["isbn"] = result.get("isbn") or None
    result["series"] = result.get("series") or None
    result["series_order"] = result.get("series_order") or None
    result["edition"] = result.get("edition") or None
    return result
