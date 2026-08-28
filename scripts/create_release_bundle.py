"""Create a reproducible, checksummed backup bundle for corpus pipeline data.

The bundle deliberately excludes model caches and source books.  It is suitable
for a private Drive release and records every file that was included in the
Stage 2 archive.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path


INCLUDED_STAGE2_DIRECTORIES = ("books", "pilot", "manifests")
CHUNK_SIZE = 1024 * 1024


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def stage2_files(stage2_root: Path) -> list[Path]:
    files: list[Path] = []
    for directory in INCLUDED_STAGE2_DIRECTORIES:
        root = stage2_root / directory
        if not root.exists():
            continue
        files.extend(path for path in root.rglob("*") if path.is_file())
    return sorted(files, key=lambda path: path.as_posix().casefold())


def build_bundle(
    *,
    database: Path,
    stage2_root: Path,
    output_dir: Path,
    release_name: str,
    repository: str,
    git_reference: str,
) -> dict[str, str]:
    if not database.is_file():
        raise FileNotFoundError(f"Inventory database does not exist: {database}")
    if not stage2_root.is_dir():
        raise NotADirectoryError(f"Stage 2 directory does not exist: {stage2_root}")

    output_dir.mkdir(parents=True, exist_ok=True)
    database_copy = output_dir / "corpus_inventory.db"
    archive_path = output_dir / "stage2-artifacts.zip"
    stage2_manifest_path = output_dir / "stage2-artifacts-manifest.json"
    checksums_path = output_dir / "checksums.sha256"
    release_manifest_path = output_dir / "release-manifest.json"
    restore_path = output_dir / "RESTORE.md"

    shutil.copy2(database, database_copy)

    artifact_records: list[dict[str, object]] = []
    files = stage2_files(stage2_root)
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file_path in files:
            relative_path = file_path.relative_to(stage2_root)
            archive.write(file_path, Path("stage2") / relative_path)
            artifact_records.append(
                {
                    "path": str(relative_path).replace("\\", "/"),
                    "bytes": file_path.stat().st_size,
                    "sha256": sha256(file_path),
                }
            )

    stage2_manifest = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "stage2_root": str(stage2_root),
        "included_directories": list(INCLUDED_STAGE2_DIRECTORIES),
        "excluded": ["cache", ".gpu_concurrency.lock"],
        "file_count": len(artifact_records),
        "files": artifact_records,
    }
    stage2_manifest_path.write_text(json.dumps(stage2_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    payload_files = (database_copy, archive_path, stage2_manifest_path)
    checksum_lines = [f"{sha256(path)}  {path.name}" for path in payload_files]
    checksums_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    release_manifest = {
        "schema_version": 1,
        "release_name": release_name,
        "created_at": datetime.now(UTC).isoformat(),
        "repository": repository,
        "git_reference": git_reference,
        "database": {
            "file": database_copy.name,
            "bytes": database_copy.stat().st_size,
            "sha256": sha256(database_copy),
        },
        "stage2_archive": {
            "file": archive_path.name,
            "bytes": archive_path.stat().st_size,
            "sha256": sha256(archive_path),
            "included_file_count": len(artifact_records),
        },
        "artifact_manifest": {
            "file": stage2_manifest_path.name,
            "sha256": sha256(stage2_manifest_path),
        },
        "checksums": checksums_path.name,
        "notes": "No source PDFs/EPUBs, model caches, or unrelated Ollama files are included.",
    }
    release_manifest_path.write_text(json.dumps(release_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    restore_path.write_text(
        "# Restore the Stage 2 pilot release\n\n"
        "1. Verify the listed SHA-256 values in `checksums.sha256`.\n"
        "2. Copy `corpus_inventory.db` to the pipeline data root's `inventory/` directory.\n"
        "3. Extract `stage2-artifacts.zip` into the pipeline data root; it restores the `stage2/` tree.\n"
        "4. Compare the restored Stage 2 files with `stage2-artifacts-manifest.json`.\n"
        "5. Check the repository and Git reference in `release-manifest.json` before running tools.\n",
        encoding="utf-8",
    )

    return {
        "database": str(database_copy),
        "archive": str(archive_path),
        "artifact_manifest": str(stage2_manifest_path),
        "checksums": str(checksums_path),
        "release_manifest": str(release_manifest_path),
        "restore_instructions": str(restore_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a checksummed corpus-data release bundle")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--stage2-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--release-name", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--git-reference", default="pending-baseline-tag")
    args = parser.parse_args()

    result = build_bundle(
        database=args.database.resolve(),
        stage2_root=args.stage2_root.resolve(),
        output_dir=args.output_dir.resolve(),
        release_name=args.release_name,
        repository=args.repository,
        git_reference=args.git_reference,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
