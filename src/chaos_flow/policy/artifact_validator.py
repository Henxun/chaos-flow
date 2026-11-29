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
    """把「## 2.1 Results」/「(2.1) Results」/「## Results」归一到 results。

    剥 1..N 级数字编号（含括号形式），但不误剥「3D Rendering」这类以数字
    开头、后接非编号字符的标题。
    """
    stripped = re.sub(r"^\s*\(?\d+(?:\.\d+)*(?:[\.\)]\s+|\s+)", "", text)
    return re.sub(r"[\s`*_]+", " ", stripped).strip().lower()


_normalize = normalize_heading


@dataclass(frozen=True)
class SectionResult:
    text: str
    code: str     # ok / section_not_found / duplicate_section / empty_section
    title: str


def extract_section(text: str, title: str, *, min_chars: int = 1) -> SectionResult:
    """按「规范化后精确相等」取某标题下的正文，并返回结构化结果码。

    - 找不到标题 → section_not_found
    - ≥2 个标题归一到同一 title → duplicate_section（text 为空，宁可 FAIL 不误判）
    - 正文 strip 后长度 < min_chars → empty_section
    - 否则 ok
    """
    want = normalize_heading(title)
    lines = text.splitlines(keepends=True)
    found = 0
    start_body = 0
    pos = 0
    for line in lines:
        m = HEADING_RE.match(line.rstrip("\n"))
        if m and normalize_heading(m.group(2)) == want:
            found += 1
            if found == 1:
                start_body = pos + len(line)
        pos += len(line)
    if found == 0:
        return SectionResult("", "section_not_found", title)
    if found >= 2:
        return SectionResult("", "duplicate_section", title)
    body = text[start_body:].strip()
    if len(body) < min_chars:
        return SectionResult("", "empty_section", title)
    return SectionResult(body, "ok", title)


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
