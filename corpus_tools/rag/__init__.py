"""Gated, reproducible retrieval indexes for approved corpus text only.

The module deliberately does not open EPUB/PDF source books.  It accepts only
approved Stage 2 Markdown artifacts whose hashes are recorded in the Phase 2
approval manifest.
"""

from .models import ChunkRecord, RetrievalResult

__all__ = ["ChunkRecord", "RetrievalResult"]
