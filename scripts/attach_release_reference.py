#!/usr/bin/env python3
"""Attach the immutable Git reference that produced a derived-data release."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def update_migration_manifest(release_dir: Path, release_manifest: Path) -> None:
    """Keep the local copy-verification record accurate after this metadata update."""
    migration_manifest = release_dir / "local-migration-manifest.json"
    if not migration_manifest.exists():
        return

    document = json.loads(migration_manifest.read_text(encoding="utf-8"))
    relative_path = str(release_manifest.relative_to(release_dir.parent.parent))
    for file_record in document.get("files", []):
        recorded_path = file_record.get("path")
        if recorded_path and (
            Path(recorded_path).resolve() == release_manifest
            or recorded_path == relative_path
        ):
            file_record["bytes"] = release_manifest.stat().st_size
            file_record["sha256"] = sha256(release_manifest)
            break
    else:
        raise ValueError(f"{relative_path} is not recorded in {migration_manifest}")

    document["metadata_updated_at"] = datetime.now(UTC).isoformat()
    migration_manifest.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_dir", type=Path)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()

    release_dir = args.release_dir.resolve()
    manifest_path = release_dir / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["git_reference"] = {
        "commit": args.commit,
        "repository": args.repository,
        "tag": args.tag,
    }
    manifest["git_reference_attached_at"] = datetime.now(UTC).isoformat()
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    update_migration_manifest(release_dir, manifest_path)
    print(f"Updated {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
