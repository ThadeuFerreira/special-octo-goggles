"""Embedding adapters; deterministic hashing is test-only, Ollama is production-ready."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol


TOKEN_RE = re.compile(r"[\w']+", re.UNICODE)


class Embeddings(Protocol):
    """The LangChain embedding surface used by both vector backends."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashingEmbeddings:
    """Deterministic lexical vectors for backend parity tests, never semantic search."""

    name = "hashing-test-v1"

    def __init__(self, dimensions: int = 384) -> None:
        if dimensions < 32:
            raise ValueError("dimensions must be at least 32")
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        tokens = TOKEN_RE.findall(text.casefold())
        vector = [0.0] * self.dimensions
        features = tokens + [f"{left}::{right}" for left, right in zip(tokens, tokens[1:])]
        for feature in features:
            raw = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            number = int.from_bytes(raw, "big")
            index = number % self.dimensions
            vector[index] += -1.0 if number & 1 else 1.0
        magnitude = math.sqrt(sum(value * value for value in vector))
        return [value / magnitude for value in vector] if magnitude else vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


def create_embeddings(kind: str, *, model: str = "nomic-embed-text", dimensions: int = 384) -> Embeddings:
    """Create a named embedding provider without silently downloading a model."""
    if kind == "hashing":
        return HashingEmbeddings(dimensions=dimensions)
    if kind == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(model=model)
    raise ValueError("embedding kind must be 'ollama' or the test-only 'hashing'")
