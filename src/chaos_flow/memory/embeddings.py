"""Embedding provider。默认是确定性哈希向量：离线、零依赖、跨机器可复现。

它不是语义模型，只做词形近似。要真正的语义检索，把 provider 换成外部模型
（memory.yaml 里 embedding.external = "module:callable"）。
"""

from __future__ import annotations

import hashlib
import importlib
import math
import re
from typing import Callable, Protocol, Sequence

_CJK = r"\u4e00-\u9fff"
_TOKEN_RE = re.compile(rf"[{_CJK}]|[a-zA-Z0-9_]+")


class EmbeddingProvider(Protocol):
    dim: int
    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def _tokens(text: str) -> list[str]:
    base = [t.lower() for t in _TOKEN_RE.findall(text)]
    grams: list[str] = list(base)
    for n in (2, 3):
        for i in range(len(base) - n + 1):
            grams.append("".join(base[i : i + n]))
    return grams


class HashEmbedding:
    """Signed feature hashing over characters/words + 2/3-gram。"""

    name = "hash"

    def __init__(self, dim: int = 256):
        self.dim = int(dim)

    def _bucket(self, token: str) -> tuple[int, float]:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        idx = value % self.dim
        sign = 1.0 if (value >> 63) & 1 == 0 else -1.0
        return idx, sign

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _tokens(text)
        if not tokens:
            return vec
        for token in tokens:
            idx, sign = self._bucket(token)
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class ExternalEmbedding:
    name = "external"

    def __init__(self, target: str, dim: int = 256):
        module_name, _, attr = target.partition(":")
        if not attr:
            raise ValueError(f"embedding.external 需要 'module:callable' 形式，收到 {target!r}")
        module = importlib.import_module(module_name)
        self._fn: Callable[[Sequence[str]], list[list[float]]] = getattr(module, attr)
        self.dim = int(dim)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._fn(list(texts))
        if vectors and len(vectors[0]) != self.dim:
            self.dim = len(vectors[0])
        return [list(map(float, v)) for v in vectors]


def build_provider(cfg: dict) -> EmbeddingProvider:
    kind = str(cfg.get("provider") or "hash").lower()
    dim = int(cfg.get("dim") or 256)
    if kind == "external":
        target = cfg.get("external")
        if not target:
            raise ValueError("embedding.provider=external 但没有配置 embedding.external")
        return ExternalEmbedding(str(target), dim=dim)
    return HashEmbedding(dim=dim)
