"""Turning text into vectors. The real model is BGE-M3 (D-005); tests use a fake."""

import hashlib
import math
from collections.abc import Sequence
from typing import Any, Protocol

from legal_document_intelligence_platform.core.config import LocalModel
from legal_document_intelligence_platform.core.text import simple_tokens

EMBEDDING_DIMENSIONS = 1024  # must match the chunks.embedding column


class Embedder(Protocol):
    model_name: str
    dimensions: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One unit-length vector per text, in the same order."""
        ...


class BgeM3Embedder:
    """BAAI/bge-m3 through sentence-transformers, on the CPU.

    The model (~2.3 GB) loads on first use, so importing this module is cheap and the
    API process, which never embeds, never pays for it.
    """

    dimensions = EMBEDDING_DIMENSIONS

    def __init__(self, settings: LocalModel, device: str = "cpu") -> None:
        self.model_name = settings.model
        self._batch_size = settings.batch_size
        self._max_seq_length = settings.max_seq_length
        self._device = device
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device=self._device)
            self._model.max_seq_length = self._max_seq_length
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._load().encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,  # unit length, so cosine similarity is a dot product
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        result: list[list[float]] = vectors.tolist()
        return result


class FakeEmbedder:
    """Deterministic stand-in: hashes each word to one of 1024 slots (a bag of words).

    Texts that share words get similar vectors, which is enough to test search plumbing.
    It knows nothing about meaning, and cannot match Hindi to English.
    """

    model_name = "fake-hash-embedder"
    dimensions = EMBEDDING_DIMENSIONS

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in simple_tokens(text) or ["<empty>"]:
            slot = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
            vector[slot % self.dimensions] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two unit-length vectors (so just their dot product)."""
    return sum(x * y for x, y in zip(a, b, strict=True))
