"""Artifact Gate —— 产物存在性 + 必备章节检查。

只检查"文档里有没有这一节"，不评价内容质量：内容质量由 Reviewer 与人工验收负责。
这样门禁是确定性的，不会因为模型措辞变化而误判。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import ConfigBundle

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


@dataclass
class Violation:
    artifact: str
    kind: str  # missing_file / empty_file / missing_section / too_short
    detail: str

    def __str__(self) -> str:
        return f"[{self.kind}] {self.artifact}: {self.detail}"

    def to_dict(self) -> dict[str, Any]:
        return {"artifact": self.artifact, "kind": self.kind, "detail": self.detail}


def _headings(text: str) -> list[str]:
    found = []
    for line in text.splitlines():
        m = HEADING_RE.match(line)
        if m:
            found.append(m.group(2).strip())
    return found


def normalize_heading(text: str) -> str:
    """把「## 1. Existing Architecture」与「## Existing Architecture」视作同一节。"""
    stripped = re.sub(r"^\s*\(?\d+[\.\)]\s*", "", text)
    return re.sub(r"[\s`*_]+", " ", stripped).strip().lower()


_normalize = normalize_heading


class ArtifactValidator:
    def __init__(self, bundle: ConfigBundle):
        self.bundle = bundle
        self.required = bundle.artifact_requirements()
        self.sections = {k: [str(s) for s in v] for k, v in bundle.artifact_sections().items()}
        art_cfg = bundle.workflow.get("artifacts") or {}
        self.min_chars = int(art_cfg.get("min_chars") or 0)
        self.placeholders = [str(t) for t in (art_cfg.get("placeholder_tokens") or [])]

    def required_for(self, state: str) -> list[str]:
        return list(self.required.get(state) or [])

    def validate(self, task_dir: Path, state: str) -> list[Violation]:
        out: list[Violation] = []
        for name in self.required_for(state):
            path = Path(task_dir) / name
            if not path.exists():
                out.append(Violation(name, "missing_file", f"进入 {state} 前必须存在"))
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            body = text.strip()
            if not body:
                out.append(Violation(name, "empty_file", "文件为空"))
                continue
            if self.min_chars and len(body) < self.min_chars:
                out.append(Violation(name, "too_short", f"仅 {len(body)} 字符，阈值 {self.min_chars}"))
            leftovers = [tok for tok in self.placeholders if tok in text]
            if leftovers:
                out.append(
                    Violation(name, "placeholder_left", "还留着占位符：" + "、".join(leftovers) + "（说明内容没填）")
                )
                continue

            needed = self.sections.get(name) or []
            if needed:
                have = {_normalize(h) for h in _headings(text)}
                missing = [s for s in needed if _normalize(s) not in have]
                if missing:
                    out.append(Violation(name, "missing_section", "缺少章节：" + "、".join(missing)))
        return out

    def gates_for(self, state: str) -> list[dict]:
        gates = (self.bundle.workflow.get("gates") or {})
        return [dict(g, name=name) for name, g in gates.items() if g.get("after") == state]
