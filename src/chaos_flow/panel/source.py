"""面板数据源解析：project / examples 两种模式，全程只读。

examples 模式数据根 = FRAMEWORK_HOME/examples（仓库 examples/）；
project 模式按 .workflow/ 布局。任务加载用 util.read_yaml 轻量读取，
不构造 TaskManager（对 examples 布局过重且可能因目录缺失报错）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import FRAMEWORK_HOME
from ..events import EventLog
from ..util import ChaosError, read_yaml

_TASK_ID_RE = re.compile(r"^TASK-[A-Za-z0-9-]+$")


@dataclass(frozen=True)
class PanelSource:
    label: str                          # "project" | "examples"
    events_path: Path
    tasks_dir: Path                     # 其下每个 TASK-*/ 含 task.yaml
    reports: dict[str, Path] = field(default_factory=dict)  # task_id -> report.md 路径

    def task_ids(self) -> list[str]:
        """列出可解析 task.yaml 的任务目录（坏 yaml 排除，见 skipped_tasks()）。"""
        return [name for name, _ok in self._task_dirs() if _ok]

    def skipped_tasks(self) -> list[dict[str, str]]:
        """task.yaml 存在但不可解析的任务（说明性字段，不含本机路径）。

        面板消费方据此提示"少了哪些任务、为什么"，跳过不静默。
        """
        reason_label = "task.yaml 无法解析，已跳过"
        return [{"task_id": name, "reason": reason_label} for name, ok in self._task_dirs() if not ok]

    def _task_dirs(self) -> list[tuple[str, bool]]:
        """返回 (目录名, task.yaml 是否可用)；坏 yaml 按不可用降级，不拖垮聚合。"""
        out: list[tuple[str, bool]] = []
        if self.tasks_dir.is_dir():
            for child in sorted(self.tasks_dir.iterdir()):
                if not (child.is_dir() and _TASK_ID_RE.match(child.name)):
                    continue
                if not (child / "task.yaml").exists():
                    continue
                out.append((child.name, self.task(child.name) is not None))
        return out

    def task(self, task_id: str) -> dict | None:
        path = self.tasks_dir / task_id / "task.yaml"
        if not path.exists():
            return None
        try:
            data = read_yaml(path)
        except (yaml.YAMLError, OSError):
            # 单个坏 task.yaml（语法错误/不可读）：降级为"任务不存在"，
            # 让其余任务照常聚合；错误细节不进 API 响应（避免本机路径泄漏）。
            return None
        return data if isinstance(data, dict) else {}

    def events(self, task_id: str | None = None) -> list[dict]:
        return EventLog(self.events_path).read(task_id)

    def report_markdown(self, task_id: str) -> str | None:
        path = self.reports.get(task_id)
        if path is None or not path.exists():
            return None
        return path.read_text(encoding="utf-8", errors="replace")


def resolve_source(*, examples: bool, root: Path | None) -> PanelSource:
    """`--examples` 优先；否则按 project 模式解析 `<root>/.workflow/`。"""
    if examples:
        data_root = FRAMEWORK_HOME / "examples"
        if not data_root.is_dir():
            raise ChaosError(f"examples 数据目录不存在：{data_root}")
        reports = {
            p.name[: -len(".report.md")]: p for p in sorted(data_root.glob("TASK-*.report.md"))
        }
        return PanelSource("examples", data_root / "events.jsonl", data_root, reports)

    base = Path(root) if root is not None else Path.cwd()
    reports_dir = base / ".workflow" / "reports"
    reports = {p.name[: -len(".md")]: p for p in sorted(reports_dir.glob("TASK-*.md"))} if reports_dir.is_dir() else {}
    return PanelSource(
        "project",
        base / ".workflow" / "logs" / "events.jsonl",
        base / ".workflow" / "tasks",
        reports,
    )
