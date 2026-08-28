"""EPUB OPF/Dublin Core metadata extraction using only the standard library."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(element: ET.Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    value = " ".join(element.text.split())
    return value or None


def _first(values: list[str]) -> str | None:
    return values[0] if values else None


def _isbn_from_identifier(values: list[str]) -> str | None:
    for value in values:
        compact = re.sub(r"[^0-9Xx]", "", value)
        if len(compact) in (10, 13):
            return compact.upper()
    return None


def extract_epub_metadata(path: str | Path) -> dict[str, Any]:
    """Read an EPUB's package metadata without extracting or altering it.

    Raises ``ValueError`` for malformed EPUBs and lets ``OSError``/``BadZipFile``
    propagate so callers can store a useful scan error.
    """
    epub_path = Path(path)
    with zipfile.ZipFile(epub_path, "r") as archive:
        try:
            container_root = ET.fromstring(archive.read("META-INF/container.xml"))
        except KeyError as exc:
            raise ValueError("EPUB is missing META-INF/container.xml") from exc

        rootfile: str | None = None
        for element in container_root.iter():
            if _local_name(element.tag) == "rootfile":
                rootfile = element.attrib.get("full-path")
                if rootfile:
                    break
        if not rootfile:
            raise ValueError("EPUB container has no package rootfile")

        package_root = ET.fromstring(archive.read(rootfile))

    titles: list[str] = []
    creators: list[str] = []
    dates: list[str] = []
    languages: list[str] = []
    publishers: list[str] = []
    identifiers: list[str] = []
    metadata: dict[str, Any] = {}
    series: str | None = None
    series_order: float | None = None
    edition: str | None = None

    for element in package_root.iter():
        name = _local_name(element.tag)
        value = _text(element)
        if name == "title" and value:
            titles.append(value)
        elif name == "creator" and value:
            creators.append(value)
        elif name == "date" and value:
            dates.append(value)
        elif name == "language" and value:
            languages.append(value)
        elif name == "publisher" and value:
            publishers.append(value)
        elif name == "identifier" and value:
            identifiers.append(value)
        elif name == "meta":
            meta_name = element.attrib.get("name", "").casefold()
            meta_property = element.attrib.get("property", "").casefold()
            # Calibre writes these values in ``content``; EPUB 3 commonly uses
            # element text.  Support both forms.
            value = value or element.attrib.get("content")
            if meta_name in {"calibre:series", "series"} or meta_property == "belongs-to-collection":
                series = value or series
            elif meta_name in {"calibre:series_index", "series_index"} or meta_property == "group-position":
                if value:
                    try:
                        series_order = float(value)
                    except ValueError:
                        metadata["series_order_raw"] = value
            elif meta_name in {"edition", "calibre:edition"} or meta_property == "edition":
                edition = value or edition

    metadata.update(
        {
            "extractor": "epub-opf",
            "package_path": rootfile,
            "titles": titles,
            "creators": creators,
            "dates": dates,
            "languages": languages,
            "publishers": publishers,
            "identifiers": identifiers,
        }
    )
    return {
        "title": _first(titles),
        "author": "; ".join(creators) or None,
        "publish_date": _first(dates),
        "language": _first(languages),
        "publisher": _first(publishers),
        "isbn": _isbn_from_identifier(identifiers),
        "series": series,
        "series_order": series_order,
        "edition": edition,
        "raw": metadata,
    }
