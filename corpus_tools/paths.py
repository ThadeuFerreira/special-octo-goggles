"""Stable paths for derived corpus data, independent of the code checkout."""

from __future__ import annotations

import os
from pathlib import Path


DEFAULT_DATA_ROOT = Path("D:/Data/book-corpus-pipeline")


def data_root() -> Path:
    """Return the configurable root for non-versioned corpus data."""
    return Path(os.environ.get("CORPUS_DATA_ROOT", DEFAULT_DATA_ROOT)).expanduser().resolve()


def inventory_db_path() -> Path:
    """Return the canonical location of the inventory database."""
    return data_root() / "inventory" / "corpus_inventory.db"


def stage2_root() -> Path:
    """Return the canonical location of Stage 2 outputs and caches."""
    return data_root() / "stage2"


def phase2_root() -> Path:
    """Return the review-only workspace used by Phase 2 curation."""
    return data_root() / "training" / "staging" / "phase2"


def approved_training_root() -> Path:
    """Return the human-approved training-data area (never populated implicitly)."""
    return data_root() / "training" / "approved"


def rag_root() -> Path:
    """Return the non-versioned location for derived retrieval indexes and reports."""
    return data_root() / "cache" / "rag"
