# Phase 2 Retrieval Indexes

The retrieval layer is deliberately smaller than the catalog. Its job is to
return the right approved text chunk with enough provenance to inspect it; it
is not a second bibliographic database.

## Gate before indexing

The indexer never reads a source PDF or EPUB. A text artifact is eligible only
when all of the following agree:

1. Its Phase 2 bibliography row says `include=yes`.
2. Its canonical manifest row is a `candidate`, not a duplicate edition.
3. An explicit row in `training/approved/manifests/phase2_rag_sources.csv`
   says `approval_status=approved` and records the exact Stage 2 Markdown
   SHA-256.
4. The Markdown file exists and still matches that hash.
5. Its title is not an unresolved omnibus, collection, or boxed set.

This keeps the present pilot safely out of the index: its records are still
review/staging data, so the validation command reports zero approved sources.
The approval CSV is created empty on purpose:

```powershell
$env:CORPUS_DATA_ROOT = 'D:\Data\book-corpus-pipeline'
uv run python -m corpus_tools.rag init-approval-template
uv run python -m corpus_tools.rag validate
```

Only copy a row to this manifest after the bibliography decision, visual/OCR
review, and release approval are complete. The required fields are intentionally
minimal: canonical work ID, source-book ID, approval status/release, Stage 2
content hash, and language. It contains no book text.

## Chunk and metadata contract

Approved Markdown is split on headings and bounded to 1,500 characters with a
180-character continuity overlap only when a section needs a hard split. Every
chunk carries:

- `canonical_work_id`, `source_book_id`, `chunk_id`, and `chunk_index`;
- author, title, optional series/order, language, and current heading;
- source/artifact hashes and the approval release.

No publisher descriptions, ISBN fields, source-file path, PDFs/EPUBs, review
images, or raw text are committed to Git. Derived indexes and their compact
`index_manifest.json` live below `cache/rag/` in `CORPUS_DATA_ROOT`.

## SQLite and ChromaDB comparison

SQLite is the small-pilot exact-search baseline. ChromaDB uses LangChain's
persistent Chroma integration and an on-disk HNSW collection. Both accept the
same chunk IDs and metadata filters, so a backend choice does not change data
lineage.

Run the safe functional comparison before building a real index:

```powershell
uv run python -m corpus_tools.rag evaluate-backends
```

It writes only original fixture text and `backend_evaluation.json` below
`cache/rag/evaluations/latest/`. It verifies persistent writes, ranking, and
metadata filters in both backends. The hashing embedding used there is a
deterministic test fixture, **not** a semantic production embedding.

After an approved release exists, index it using a local Ollama embedding model
that is already installed (the command does not download models):

```powershell
uv run python -m corpus_tools.rag index --backend sqlite --replace
uv run python -m corpus_tools.rag index --backend chroma --replace
uv run python -m corpus_tools.rag query --backend chroma --index D:\Data\book-corpus-pipeline\cache\rag\chroma --query 'example question' --filter canonical_work_id=approved-work-id
```

Each build creates `index_manifest.json` with input hashes, chunking settings,
backend/embedding identity, counts, and the producing Git revision. Rebuild an
index rather than editing it in place when approval records or text hashes
change.
