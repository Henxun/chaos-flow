"""Memory Curator —— 唯一被允许写长期记忆的角色。

规则：新记忆先以 PROPOSED 落地；只有证据核对后才升 VERIFIED；
被新技术决策取代的标 SUPERSEDED，而不是删除。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..util import now_iso
from .db import MemoryDB
from .embeddings import EmbeddingProvider, cosine


@dataclass
class ProposeResult:
    memory_id: str
    status: str
    duplicate_of: str | None = None
    similarity: float = 0.0
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "status": self.status,
            "duplicate_of": self.duplicate_of,
            "similarity": round(self.similarity, 4),
            "reason": self.reason,
        }


class MemoryCurator:
    def __init__(self, db: MemoryDB, cfg: dict, provider: EmbeddingProvider):
        self.db = db
        self.cfg = cfg
        self.provider = provider
        self.dedupe_threshold = float(cfg.get("dedupe_similarity") or 0.92)
        self.default_status = str(cfg.get("default_status") or "PROPOSED")
        self.auto_verify = bool(cfg.get("auto_verify", False))
        self.max_chars = int(cfg.get("max_content_chars") or 4000)

    def propose(
        self,
        *,
        project_id: str,
        type: str,
        title: str,
        content: str,
        confidence: float = 0.5,
        importance: int = 3,
        source_task_id: str | None = None,
        source_file: str | None = None,
        tags: list[str] | None = None,
    ) -> ProposeResult:
        title = title.strip()
        content = content.strip()
        if not title or not content:
            raise ValueError("title 和 content 都不能为空")
        if len(content) > self.max_chars:
            raise ValueError(f"content 超过 {self.max_chars} 字符，请把细节放 docs/，记忆只留结论")

        dup_id, similarity = self._find_duplicate(project_id, title, content)
        if dup_id:
            return ProposeResult(
                memory_id=dup_id,
                status="DUPLICATE",
                duplicate_of=dup_id,
                similarity=similarity,
                reason=f"与既有记忆相似度 {similarity:.3f} ≥ {self.dedupe_threshold}，未重复写入",
            )

        status = "VERIFIED" if self.auto_verify else self.default_status
        vector = self.provider.embed([f"{title}\n{content}"])[0]
        memory_id = self.db.create(
            project_id=project_id,
            type=type,
            title=title,
            content=content,
            status=status,
            confidence=confidence,
            importance=importance,
            source_task_id=source_task_id,
            source_file=source_file,
            tags=tags,
            vector=vector,
            provider=self.provider.name,
        )
        return ProposeResult(memory_id=memory_id, status=status, reason="已写入候选记忆")

    def _find_duplicate(self, project_id: str, title: str, content: str) -> tuple[str | None, float]:
        target = self.provider.embed([f"{title}\n{content}"])[0]
        best_id, best_sim = None, 0.0
        for mid, vec in self.db.all_vectors(project_id, provider=self.provider.name):
            sim = cosine(target, vec)
            if sim > best_sim:
                best_id, best_sim = mid, sim
        if best_id and best_sim >= self.dedupe_threshold:
            return best_id, best_sim
        return None, best_sim

    def verify(self, memory_id: str, *, note: str | None = None) -> dict:
        mem = self.db.update(memory_id, status="VERIFIED")
        if note:
            self.db.add_feedback(memory_id, "verify", note)
        return mem

    def supersede(self, old_id: str, *, by_id: str | None = None, reason: str | None = None) -> dict:
        old = self.db.update(old_id, status="SUPERSEDED")
        if by_id:
            self.db.relate(old_id, by_id, "superseded_by")
            self.db.relate(by_id, old_id, "supersedes")
        self.db.add_feedback(old_id, "supersede", reason)
        return old

    def invalidate(self, memory_id: str, *, reason: str | None = None) -> dict:
        mem = self.db.update(memory_id, status="INVALID")
        self.db.add_feedback(memory_id, "invalidate", reason)
        return mem

    def feedback(self, memory_id: str, action: str, reason: str | None = None) -> str:
        return self.db.add_feedback(memory_id, action, reason)

    def export_markdown(self, project_id: str, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        lines = [f"# 项目记忆导出 · {project_id}", "", f"生成时间：{now_iso()}", ""]
        for status in ("VERIFIED", "PROPOSED", "SUPERSEDED", "INVALID"):
            entries = self.db.list(project_id=project_id, status=status, limit=1000)
            if not entries:
                continue
            lines.append(f"## {status}（{len(entries)}）")
            lines.append("")
            for mem in entries:
                lines.append(f"### [{mem['type']}] {mem['title']}")
                lines.append("")
                lines.append(f"- id: `{mem['id']}`")
                lines.append(f"- 可信度: {mem['confidence']} / 重要度: {mem['importance']}")
                if mem.get("source_task_id"):
                    lines.append(f"- 来源任务: {mem['source_task_id']}")
                if mem.get("source_file"):
                    lines.append(f"- 来源文档: {mem['source_file']}")
                if mem.get("tags"):
                    lines.append(f"- 标签: {', '.join(mem['tags'])}")
                lines.append("")
                lines.append(mem["content"])
                lines.append("")
        path = out_dir / f"{project_id}-memory.md"
        path.write_text("\n".join(lines), encoding="utf-8")
        return path
