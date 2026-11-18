"""交付报告生成 —— 只汇总真实存在的内容，不编造证据。"""

from __future__ import annotations

from pathlib import Path

from .events import EventLog
from .task_manager import Task, TaskManager
from .util import now_iso


def _read(task: Task, name: str) -> str:
    path = task.dir / name
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else ""


def generate(task: Task, mgr: TaskManager) -> str:
    root = Path(mgr.root)
    events = EventLog(mgr.logs_dir / "events.jsonl").read(task.id)
    risk = task.risk
    artifacts = sorted(p.name for p in task.dir.glob("*.md"))

    lines: list[str] = [
        f"# 任务报告 · {task.id}",
        "",
        f"- 标题：{task.title}",
        f"- 类型：{task.type}",
        f"- 状态：{task.status}",
        f"- 风险：{risk.get('level')}（score {risk.get('score')}）",
        f"- 项目：{task.data['project'].get('id')}",
        f"- 生成时间：{now_iso()}",
        "",
        "## 执行轨迹",
        "",
    ]
    history = task.execution.get("history") or []
    if history:
        lines.append("| 时间 | 从 | 到 | Agent | 说明 |")
        lines.append("|---|---|---|---|---|")
        for item in history:
            lines.append(
                f"| {item.get('at')} | {item.get('from')} | {item.get('to')} | {item.get('agent') or '-'} | {item.get('reason') or '-'} |"
            )
    else:
        lines.append("（无流转记录）")
    lines += ["", "## 风险评估", "", f"- 等级：{risk.get('level')} / 得分：{risk.get('score')}"]
    factors = risk.get("factors") or {}
    if factors:
        lines.append("- 因子：" + "、".join(f"{k}={v}" for k, v in factors.items()))
    for reason in risk.get("reasons") or []:
        lines.append(f"- 依据：{reason}")
    approval = risk.get("approval") or {}
    if approval:
        lines.append(f"- 审批：{approval.get('reason')}（{approval.get('kind')}）")
    if risk.get("mitigation"):
        lines += ["", "缓解措施：", ""] + [f"- {m}" for m in risk["mitigation"]]

    lines += ["", "## 产物", ""]
    if artifacts:
        for name in artifacts:
            path = task.dir / name
            lines.append(f"- `{name}`（{len(path.read_text(encoding='utf-8', errors='replace'))} 字符）")
    else:
        lines.append("（无产物，任务尚未产生文档）")

    lines += ["", "## 事件统计", "", f"- 事件数：{len(events)}"]
    counts: dict[str, int] = {}
    for event in events:
        counts[event.get("event_type", "?")] = counts.get(event.get("event_type", "?"), 0) + 1
    for name, count in sorted(counts.items()):
        lines.append(f"- {name}: {count}")

    for section, title in (
        ("verification.md", "## 验证证据"),
        ("code-review.md", "## 审查结论"),
        ("acceptance.md", "## 验收结论"),
    ):
        body = _read(task, section)
        if body:
            lines += ["", title, "", body]

    gaps: list[str] = []
    for name in mgr.guard.artifacts.required_for(task.status):
        if not (task.dir / name).exists():
            gaps.append(name)
    if gaps:
        lines += ["", "## 缺口", ""] + [f"- 缺少 `{g}`" for g in gaps]
    if (root / ".workflow").exists():
        lines += ["", f"_任务目录：`{task.dir}`_", ""]
    return "\n".join(lines) + "\n"


def write(task: Task, mgr: TaskManager, out: Path | None = None) -> Path:
    mgr.reports_dir.mkdir(parents=True, exist_ok=True)
    path = Path(out) if out else mgr.reports_dir / f"{task.id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(generate(task, mgr), encoding="utf-8")
    return path
