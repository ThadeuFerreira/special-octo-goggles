"""Copy verified derived corpus state into its stable training-data root.

This script never touches the source-book library. It copies data first and
verifies every copied file before the old working locations are eligible for
cleanup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path


CHUNK_SIZE = 1024 * 1024
STAGE2_DIRECTORIES = ("books", "pilot", "manifests")
TRAINING_DIRECTORIES = ("staging", "approved", "splits", "manifests")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def copy_file_verified(source: Path, destination: Path) -> dict[str, object]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    source_hash = sha256(source)
    destination_hash = sha256(destination)
    if source_hash != destination_hash:
        raise RuntimeError(f"Checksum mismatch while copying {source}")
    return {
        "path": str(destination),
        "bytes": destination.stat().st_size,
        "sha256": destination_hash,
    }


def migrate(
    *,
    source_database: Path,
    source_stage2: Path,
    source_release: Path,
    data_root: Path,
) -> dict[str, object]:
    if not source_database.is_file():
        raise FileNotFoundError(source_database)
    if not source_stage2.is_dir():
        raise NotADirectoryError(source_stage2)
    if not source_release.is_dir():
        raise NotADirectoryError(source_release)
    if data_root.exists() and any(data_root.iterdir()):
        raise FileExistsError(f"Destination must be empty: {data_root}")

    inventory_root = data_root / "inventory"
    stage2_root = data_root / "stage2"
    releases_root = data_root / "releases"
    training_root = data_root / "training"
    cache_root = data_root / "cache"
    for directory in (inventory_root, stage2_root, releases_root, training_root, cache_root):
        directory.mkdir(parents=True, exist_ok=True)
    for directory in TRAINING_DIRECTORIES:
        (training_root / directory).mkdir(exist_ok=True)

    copied: list[dict[str, object]] = []
    copied.append(copy_file_verified(source_database, inventory_root / "corpus_inventory.db"))

    for directory in STAGE2_DIRECTORIES:
        source_dir = source_stage2 / directory
        if not source_dir.exists():
            continue
        for source_file in sorted((path for path in source_dir.rglob("*") if path.is_file()), key=lambda path: path.as_posix()):
            copied.append(copy_file_verified(source_file, stage2_root / directory / source_file.relative_to(source_dir)))

    release_name = source_release.name
    for source_file in sorted((path for path in source_release.rglob("*") if path.is_file()), key=lambda path: path.as_posix()):
        copied.append(copy_file_verified(source_file, releases_root / release_name / source_file.relative_to(source_release)))

    training_readme = training_root / "README.md"
    training_readme.write_text(
        "# Training data lifecycle\n\n"
        "`staging/` is for unapproved extraction outputs. `approved/` receives only immutable, reviewed dataset releases. "
        "`splits/` stores deterministic split manifests, and `manifests/` stores release lineage.\n",
        encoding="utf-8",
    )
    copied.append({"path": str(training_readme), "bytes": training_readme.stat().st_size, "sha256": sha256(training_readme)})

    result = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "source_database": str(source_database),
        "source_stage2": str(source_stage2),
        "source_release": str(source_release),
        "data_root": str(data_root),
        "copied_file_count": len(copied),
        "files": copied,
        "notes": "Source books and model caches were not copied or modified.",
    }
    manifest = releases_root / release_name / "local-migration-manifest.json"
    manifest.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate verified derived corpus state into a stable data root")
    parser.add_argument("--source-database", type=Path, required=True)
    parser.add_argument("--source-stage2", type=Path, required=True)
    parser.add_argument("--source-release", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(migrate(
        source_database=args.source_database.resolve(),
        source_stage2=args.source_stage2.resolve(),
        source_release=args.source_release.resolve(),
        data_root=args.data_root.resolve(),
    ), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
