# Book Corpus Pipeline

Reproducible, read-only tooling for building a high-quality book corpus from a private PDF/EPUB library.

## Repository boundaries

- This repository contains code, tests, API source, and data contracts.
- It never stores source books, extracted text, review images, SQLite databases, model weights, caches, or credentials.
- Derived data lives under `CORPUS_DATA_ROOT`, defaulting to `D:\\Data\\book-corpus-pipeline`.

## Layout

- `corpus_tools/` — Stage 1 inventory, Stage 2 extraction/quality-gate, and approved-only retrieval tooling.
- `api/` — optional local catalog API. Set `CORPUS_DATA_ROOT` or `CORPUS_DB` before starting it.
- `scripts/` — release-bundle and data-root migration tools.
- `docs/` — progress and data-lineage contracts.

## Typical workflow

```powershell
# Inventory and Stage 2 use the configured derived-data root by default.
uv run python -m corpus_tools.cli stats
uv run python -m corpus_tools.stage2.cli pilot-report
uv run python -m corpus_tools.rag evaluate-backends

# Run tests from the repository root.
uv run pytest
```

Stage 2 output is review/staging data until the pilot gate has been explicitly approved. Retrieval indexes accept only separately approved, hash-pinned Stage 2 Markdown; see [docs/RAG_RETRIEVAL.md](docs/RAG_RETRIEVAL.md), [docs/PROGRESS.md](docs/PROGRESS.md), and [docs/DATA_LINEAGE.md](docs/DATA_LINEAGE.md).
