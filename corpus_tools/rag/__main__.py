"""Command line for validated Phase 2 retrieval indexes and backend comparison."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from corpus_tools.paths import phase2_root, rag_root

from .chroma_backend import ChromaVectorBackend
from .chunking import ChunkingConfig
from .embeddings import create_embeddings
from .evaluation import run_backend_evaluation
from .pipeline import build_chunks, write_index_manifest
from .sources import default_approval_manifest, load_approved_sources, write_approval_template
from .sqlite_backend import SQLiteVectorBackend


def _paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--phase2-dir", type=Path, default=phase2_root())
    parser.add_argument("--approvals", type=Path, default=default_approval_manifest())


def _source_summary(result: object) -> dict[str, object]:
    return {"approved_sources": len(result.sources), "rejected": list(result.rejected)}


def _parse_filters(values: list[str]) -> dict[str, str]:
    filters: dict[str, str] = {}
    for value in values:
        key, separator, item = value.partition("=")
        if not separator or not key or not item:
            raise ValueError(f"filter must use KEY=VALUE: {value}")
        filters[key] = item
    return filters


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate_parser = subparsers.add_parser("validate", help="show approval gates without indexing text")
    _paths(validate_parser)
    template_parser = subparsers.add_parser("init-approval-template", help="create a blank manual approval manifest")
    template_parser.add_argument("--approvals", type=Path, default=default_approval_manifest())
    evaluate_parser = subparsers.add_parser("evaluate-backends", help="compare SQLite and Chroma with safe fixture text")
    evaluate_parser.add_argument("--output", type=Path, default=rag_root() / "evaluations" / "latest")
    index_parser = subparsers.add_parser("index", help="index approved Stage 2 Markdown only")
    _paths(index_parser)
    index_parser.add_argument("--backend", choices=("sqlite", "chroma"), required=True)
    index_parser.add_argument("--output", type=Path)
    index_parser.add_argument("--embedding", choices=("ollama", "hashing"), default="ollama")
    index_parser.add_argument("--embedding-model", default="nomic-embed-text")
    index_parser.add_argument("--max-chars", type=int, default=1_500)
    index_parser.add_argument("--overlap-chars", type=int, default=180)
    index_parser.add_argument("--replace", action="store_true")
    query_parser = subparsers.add_parser("query", help="retrieve from an existing approved index")
    query_parser.add_argument("--backend", choices=("sqlite", "chroma"), required=True)
    query_parser.add_argument("--index", type=Path, required=True)
    query_parser.add_argument("--query", required=True)
    query_parser.add_argument("--k", type=int, default=5)
    query_parser.add_argument("--filter", action="append", default=[])
    query_parser.add_argument("--embedding", choices=("ollama", "hashing"), default="ollama")
    query_parser.add_argument("--embedding-model", default="nomic-embed-text")
    args = parser.parse_args(argv)

    if args.command == "init-approval-template":
        write_approval_template(args.approvals.resolve())
        print(json.dumps({"approval_template": str(args.approvals.resolve())}, indent=2))
        return 0
    if args.command == "evaluate-backends":
        report = run_backend_evaluation(args.output)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["passed"] else 1
    if args.command == "validate":
        result = load_approved_sources(phase2_dir=args.phase2_dir, approvals_path=args.approvals)
        print(json.dumps(_source_summary(result), indent=2, sort_keys=True))
        return 0 if result.sources else 2

    embeddings = create_embeddings(args.embedding, model=args.embedding_model)
    if args.command == "query":
        backend = (
            SQLiteVectorBackend(args.index / "rag.sqlite3", embeddings)
            if args.backend == "sqlite"
            else ChromaVectorBackend(args.index, embeddings)
        )
        backend.initialize()
        hits = backend.search(args.query, k=args.k, filters=_parse_filters(args.filter))
        print(json.dumps([{"chunk_id": hit.chunk_id, "score": hit.score, "metadata": hit.metadata, "text": hit.text} for hit in hits], indent=2, ensure_ascii=False))
        return 0

    result = load_approved_sources(phase2_dir=args.phase2_dir, approvals_path=args.approvals)
    if not result.sources:
        print(json.dumps(_source_summary(result), indent=2, sort_keys=True))
        return 2
    config = ChunkingConfig(max_chars=args.max_chars, overlap_chars=args.overlap_chars)
    chunks = build_chunks(result.sources, config)
    output = args.output or rag_root() / args.backend
    backend = (
        SQLiteVectorBackend(output / "rag.sqlite3", embeddings)
        if args.backend == "sqlite"
        else ChromaVectorBackend(output, embeddings)
    )
    backend.initialize(replace=args.replace)
    backend.index(chunks)
    manifest = write_index_manifest(
        directory=output,
        backend=backend.backend_name,
        embedding_name=getattr(embeddings, "name", args.embedding_model),
        sources=result.sources,
        chunks=chunks,
        config=config,
    )
    print(json.dumps({"backend": backend.backend_name, "chunks": backend.count(), "index": str(output.resolve()), "manifest": str(manifest)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
