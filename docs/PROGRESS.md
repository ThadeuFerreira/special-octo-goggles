# Corpus Pipeline Progress

| Stage | Status | Evidence | Next gate |
| --- | --- | --- | --- |
| Stage 1 — Inventory | Complete | 1,084 files cataloged; 1,060 canonical editions selected | Preserve inventory release and use the dedicated data root |
| Stage 2 — Pilot extraction | Review pending | 24-book pilot with page-review artifacts and proper-noun candidates | Human review and explicit pilot approval |
| Stage 2 — Full batch | Blocked | Sequential, resumable extraction command is implemented | Pilot approval |
| Stage 3 — Training dataset | Not started | Training-ready lineage directories and release-manifest design established | Approved Stage 2 corpus release |
| Phase 2 — Selection & organization | In progress | Review-only bibliography and per-file manifest generator implemented | Human bibliography decisions and Stage 2 pilot approval |
| Phase 2 — Retrieval foundation | Implemented; corpus gated | SQLite exact baseline and ChromaDB persistent backend pass the fixture retrieval/filter comparison | Approved Stage 2 source records and semantic-index evaluation |

## Working rules

- `main` is the reviewed baseline. Each stage change uses a branch and pull request.
- Every merged pull request must update this file, link its issue, and pass the corpus tests.
- Derived data is released through checksummed manifests; raw source books are never committed or uploaded by this repository.

## Changelog

- 2026-08-28 — `stage2-pilot-v1` baseline was published; release metadata now records its immutable commit and tag.
- 2026-08-28 — Phase 2 review manifests added for the 1,146-file / 1,118-canonical inventory; all works remain `include=maybe` until bibliography review.
- 2026-09-01 — Added approved-only retrieval contracts, bounded Markdown chunking, and reproducible SQLite/ChromaDB backend comparison. No staging text was indexed.
