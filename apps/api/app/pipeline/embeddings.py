import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FastEmbedder:
    """Local ONNX embeddings (bge-small, 384-d). No API key, ~30 ms per chunk on CPU."""

    def __init__(self, model: str, dim: int):
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model)
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._model.embed(texts, batch_size=32)]


class HashingEmbedder:
    """Deterministic bag-of-words hashing. Used in tests and when embeddings are disabled."""

    def __init__(self, dim: int):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            bucket = (
                int.from_bytes(hashlib.blake2b(token.encode(), digest_size=4).digest()) % self.dim
            )
            vec[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= size:
        return [text] if text else []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Break at the last newline or space so words aren't split.
            cut = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
            if cut > start + size // 2:
                end = cut
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        start = end - overlap
    return [c for c in chunks if c]


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embeddings_enabled:
        return FastEmbedder(s.embedding_model, s.embedding_dim)
    return HashingEmbedder(s.embedding_dim)
