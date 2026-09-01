"""Load only Phase 2 records that have an explicit text-approval record.

The Phase 2 bibliography answers *which work* is wanted.  The separate,
release-scoped approval manifest answers *which extracted text* was visually
reviewed and approved.  Keeping those decisions separate prevents a useful
catalog tag from accidentally becoming permission to index unreviewed text.
"""

from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path
from typing import Iterable

from corpus_tools.paths import approved_training_root, phase2_root

from .models import ApprovedSource, SourceLoadResult


APPROVAL_FIELDS = (
    "canonical_work_id",
    "source_book_id",
    "approval_status",
    "approval_release",
    "approved_at",
    "stage2_content_hash",
    "language",
    "notes",
)

# Collections and boxed sets need component-level splitting or an explicit
# overlap decision before they can be a training/retrieval source.
OMNIBUS_PATTERN = re.compile(
    r"\b(omnibus|boxed? set|box set|complete works|collected works|anthology|collection)\b",
    re.IGNORECASE,
)


def default_approval_manifest() -> Path:
    return approved_training_root() / "manifests" / "phase2_rag_sources.csv"


def approval_manifest_template() -> str:
    """Return an empty CSV template; creating it does not approve anything."""
    return ",".join(APPROVAL_FIELDS) + "\n"


def _read_csv(path: Path, label: str) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"{label} not found: {path}")
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _non_empty(value: str | None) -> str:
    return (value or "").strip()


def _reject(rejected: list[str], source_id: str, reason: str) -> None:
    rejected.append(f"{source_id}: {reason}")


def load_approved_sources(
    *,
    phase2_dir: Path | None = None,
    approvals_path: Path | None = None,
) -> SourceLoadResult:
    """Validate and load approved Markdown artifacts without touching source books.

    A row is accepted only when all of these agree: bibliography `include=yes`,
    canonical manifest candidate, approval status, Stage 2 artifact hash, and
    a local Markdown file.  An empty result is an expected safe state before
    the pilot is approved.
    """
    phase2_dir = (phase2_dir or phase2_root()).resolve()
    approvals_path = (approvals_path or default_approval_manifest()).resolve()
    bibliography = _read_csv(phase2_dir / "bibliography.csv", "Phase 2 bibliography")
    manifest = _read_csv(phase2_dir / "manifest.csv", "Phase 2 file manifest")

    if not approvals_path.exists():
        return SourceLoadResult(
            sources=(),
            rejected=(f"approval manifest not found: {approvals_path}",),
        )

    approvals = _read_csv(approvals_path, "approved-source manifest")
    bibliography_by_source = {str(row.get("source_book_id", "")).strip(): row for row in bibliography}
    manifest_by_source = {
        str(row.get("file_id", "")).strip(): row
        for row in manifest
        if _non_empty(row.get("is_canonical")).lower() == "yes"
    }

    sources: list[ApprovedSource] = []
    rejected: list[str] = []
    seen_work_ids: set[str] = set()
    for approval in approvals:
        work_id = _non_empty(approval.get("canonical_work_id"))
        source_id = _non_empty(approval.get("source_book_id"))
        identity = work_id or source_id or "<missing work id>"
        if _non_empty(approval.get("approval_status")).lower() != "approved":
            _reject(rejected, identity, "approval_status is not approved")
            continue
        if not work_id or not source_id:
            _reject(rejected, identity, "canonical_work_id and source_book_id are required")
            continue
        if work_id in seen_work_ids:
            _reject(rejected, identity, "duplicate canonical_work_id in approval manifest")
            continue

        bibliography_row = bibliography_by_source.get(source_id)
        manifest_row = manifest_by_source.get(source_id)
        if not bibliography_row or bibliography_row.get("work_id") != work_id:
            _reject(rejected, identity, "does not match a Phase 2 bibliography work")
            continue
        if _non_empty(bibliography_row.get("include")).lower() != "yes":
            _reject(rejected, identity, "bibliography include decision is not yes")
            continue
        if not manifest_row:
            _reject(rejected, identity, "does not match a canonical manifest file")
            continue
        if _non_empty(manifest_row.get("file_decision")).lower() != "candidate":
            _reject(rejected, identity, "canonical manifest row is not a candidate")
            continue
        if _non_empty(manifest_row.get("work_id")) != work_id:
            _reject(rejected, identity, "manifest work_id does not match approval")
            continue
        if _non_empty(manifest_row.get("stage2_status")).lower() in {"", "failed", "rejected", "not_extracted"}:
            _reject(rejected, identity, "manifest has no usable Stage 2 extraction result")
            continue
        title = _non_empty(bibliography_row.get("title"))
        if OMNIBUS_PATTERN.search(title):
            _reject(rejected, identity, "possible omnibus/collection requires component review")
            continue

        expected_hash = _non_empty(approval.get("stage2_content_hash"))
        manifest_hash = _non_empty(manifest_row.get("stage2_content_hash"))
        artifact_path = Path(_non_empty(manifest_row.get("stage2_markdown_path"))).expanduser()
        if not _non_empty(approval.get("approval_release")):
            _reject(rejected, identity, "approval_release is required for reproducible lineage")
            continue
        if not _non_empty(manifest_row.get("sha256")):
            _reject(rejected, identity, "source SHA-256 is missing from manifest")
            continue
        if not expected_hash or expected_hash != manifest_hash:
            _reject(rejected, identity, "approved Stage 2 content hash does not match manifest")
            continue
        if not artifact_path.is_file():
            _reject(rejected, identity, f"approved Markdown artifact is unavailable: {artifact_path}")
            continue
        if _sha256(artifact_path) != expected_hash:
            _reject(rejected, identity, "Markdown artifact hash does not match approved hash")
            continue

        sources.append(
            ApprovedSource(
                canonical_work_id=work_id,
                source_book_id=source_id,
                author=_non_empty(bibliography_row.get("author")) or "Unknown",
                title=title or "Untitled",
                series=_non_empty(bibliography_row.get("series")),
                series_order=_non_empty(bibliography_row.get("series_order")),
                language=_non_empty(approval.get("language")) or "und",
                source_hash=_non_empty(manifest_row.get("sha256")),
                artifact_hash=expected_hash,
                approval_release=_non_empty(approval.get("approval_release")),
                artifact_path=artifact_path.resolve(),
            )
        )
        seen_work_ids.add(work_id)

    return SourceLoadResult(sources=tuple(sources), rejected=tuple(rejected))


def write_approval_template(path: Path) -> None:
    """Create an empty manual-approval template if one does not already exist."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(approval_manifest_template(), encoding="utf-8")
