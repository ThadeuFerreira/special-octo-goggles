"""Read-only inventory tooling for local PDF and EPUB book collections."""

from .db import CorpusDatabase
from .inventory import scan_directory

__all__ = ["CorpusDatabase", "scan_directory"]

