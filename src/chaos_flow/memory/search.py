"""混合检索：语义 + 关键词 + 重要度 + 可信度 + 时新性。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..util import parse_iso, now
from .db import MemoryDB
from .embeddings import EmbeddingProvider, cosine

DEFAULT_WEIGHTS = {
    "semantic": 0.35,
    "keyword": 0.25,
    "importance": 0.15,
    "confidence": 0.15,
    "recency": 0.10,
}


@dataclass
class SearchHit:
    memory: dict[str, Any]
    score: float
    parts: dict[str, float] = field(default_factory=dict)

    def to_dict(self, *, with_content: bool = True) -> dict[str, Any]:
        mem = dict(self.memory)
        if not with_content:
            mem.pop("content", None)
        return {"memory": mem, "score": round(self.score, 4), "parts": {k: round(v, 4) for k, v in self.parts.items()}}


class MemorySearch:
    def __init__(self, db: MemoryDB, cfg: dict, provider: EmbeddingProvider):
        self.db = db
        self.cfg = cfg
        self.provider = provider
        weights = dict(DEFAULT_WEIGHTS)
        weights.update({k: float(v) for k, v in (cfg.get("weights") or {}).items()})
        self.weights = weights
        self.limit = int(cfg.get("limit") or 8)
        self.min_score = float(cfg.get("min_score") or 0.0)
        self.include_statuses = list(cfg.get("include_statuses") or ["PROPOSED", "VERIFIED"])
        self.exclude_statuses = list(cfg.get("exclude_statuses") or ["INVALID", "SUPERSEDED"])
        self.half_life = float(cfg.get("recency_half_life_days") or 180)

    def search(
        self,
        project_id: str,
        query: str,
        *,
        limit: int | None = None,
        types: list[str] | None = None,
        include_superseded: bool = False,
        min_score: float | None = None,
    ) -> list[SearchHit]:
        limit = int(limit or self.limit)
        min_score = self.min_score if min_score is None else float(min_score)
        exclude = list(self.exclude_statuses)
        if include_superseded:
            exclude = [s for s in exclude if s != "SUPERSEDED"]

        candidates = [
            m
            for m in self.db.list(project_id=project_id, limit=1000)
            if m["status"] not in exclude and (not types or m["type"] in types)
        ]
        if not candidates:
            return []
        by_id = {m["id"]: m for m in candidates}

        # 语义分量
        semantic: dict[str, float] = {}
        query_vec = self.provider.embed([query])[0]
        vectors = self.db.all_vectors(project_id, provider=self.provider.name)
        if vectors:
            raw = {mid: cosine(query_vec, vec) for mid, vec in vectors if mid in by_id}
            if raw:
                lo, hi = min(raw.values()), max(raw.values())
                span = hi - lo
                for mid, value in raw.items():
                    semantic[mid] = (value - lo) / span if span > 1e-9 else 1.0

        # 关键词分量
        keyword = {mid: score for mid, score in self.db.keyword_hits(project_id, query) if mid in by_id}

        current = now()
        hits: list[SearchHit] = []
        for mid, mem in by_id.items():
            sem = semantic.get(mid, 0.0)
            kw = keyword.get(mid, 0.0)
            importance = min(1.0, max(0.0, float(mem.get("importance") or 3) / 5.0))
            confidence = min(1.0, max(0.0, float(mem.get("confidence") or 0.5)))
            try:
                age_days = max(0.0, (current - parse_iso(mem["created_at"])).total_seconds() / 86400.0)
            except (KeyError, ValueError):
                age_days = self.half_life
            recency = 0.5 ** (age_days / self.half_life) if self.half_life > 0 else 1.0

            parts = {
                "semantic": sem,
                "keyword": kw,
                "importance": importance,
                "confidence": confidence,
                "recency": recency,
            }
            score = sum(self.weights.get(k, 0.0) * v for k, v in parts.items())
            if score >= min_score:
                hits.append(SearchHit(memory=mem, score=score, parts=parts))

        hits.sort(key=lambda h: (-h.score, -float(h.memory.get("importance") or 0)))
        return hits[:limit]
