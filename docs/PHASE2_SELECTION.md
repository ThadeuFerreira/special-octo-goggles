# Phase 2 — Selection and Corpus Organization

Phase 2 turns the inventory into reviewable decisions. It does **not** copy,
link, extract, delete, or alter the source PDFs/EPUBs. `D:\Books\General
books` remains the read-only source library.

## Review workspace

The generator writes to `training/staging/phase2/` below `CORPUS_DATA_ROOT`:

- `bibliography.csv` — one row per locally available canonical work. It is a
  local-catalog seed, not a complete external bibliography.
- `manifest.csv` — one row per discovered file, with hash, canonical-work
  mapping, deduplication decision, curation tier, and any Stage 2 artifact.
- `SELECTION_GATE.md` — the current coverage, uniqueness, and approval gates.

```powershell
$env:CORPUS_DATA_ROOT = 'D:\Data\book-corpus-pipeline'
uv run python -m corpus_tools.phase2
```

## Decision policy

The first export deliberately assigns new canonical works `include=maybe`.
The taxonomy is a useful proposal—not a replacement for the bibliography
decision. Review and edit `bibliography.csv` using authoritative bibliographic
sources, then re-run the export; existing values for the manual decision fields
are preserved.

Use `include=yes` only for a work the project intentionally wants. Keep
ambiguous or missing-work records in review/quarantine; do not silently include
or drop them. A canonical source file becomes a `candidate` in `manifest.csv`;
duplicate editions are `superseded`, never deleted.

## Current gates

- The collection is the best available local corpus, not a complete author
  bibliography.
- Text remains staging/review data until both the bibliography decision and
  Stage 2 visual/OCR review are complete.
- No file is promoted to `training/approved` by this tool.
- Omnibus overlap still requires content-level review after extraction.

## Taxonomy audit

The catalog exposes tiers through the CLI and API. Before changing stored tags,
preview the deterministic classifier against the database:

```powershell
uv run python -m corpus_tools.curation --json
uv run python catalog_query.py --tier scripts_and_novelizations --canonical-only
```

`--apply` writes a rebuilt set of tier tags and therefore should only be used
against a writable, released data-root inventory after the audit differences
have been reviewed. It does not alter source books. The Phase 2 manifests apply
the reviewed classifier in memory, so a read-only source inventory remains
unchanged while its selection output reflects the current taxonomy.
