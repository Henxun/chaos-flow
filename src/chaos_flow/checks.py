"""质量门禁的实际检查逻辑。

每个 check 返回 CheckResult。其中 advisory=True 的检查只报告不拦截
（例如"变更是否与本任务无关"需要判断业务语义，代码只能给信号）。
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import ConfigBundle
from .policy.artifact_validator import HEADING_RE, ArtifactValidator, normalize_heading
from .task_manager import Task, TaskManager

REJECT_WORDS = ("reject", "rejected", "changes requested", "blocked", "不通过", "驳回", "需返工")


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    advisory: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "passed": self.passed, "detail": self.detail, "advisory": self.advisory}


def _section(text: str, title: str) -> str:
    """取出某个标题下的正文，容忍「## 1. Title」这类带编号的标题。"""
    want = normalize_heading(title)
    lines = text.splitlines(keepends=True)
    start: int | None = None
    pos = 0
    for line in lines:
        m = HEADING_RE.match(line.rstrip("\n"))
        if m:
            if start is None and normalize_heading(m.group(2)) == want:
                start = pos + len(line)
            elif start is not None:
                return text[start:pos].strip()
        pos += len(line)
    return text[start:].strip() if start is not None else ""


def _read(task: Task, name: str) -> str:
    path = task.dir / name
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def check_design_schema(task: Task, mgr: TaskManager) -> CheckResult:
    violations = ArtifactValidator(mgr.bundle).validate(task.dir, "DESIGNING")
    if violations:
        return CheckResult("design_schema", False, "; ".join(str(v) for v in violations))
    return CheckResult("design_schema", True, "design.md 结构完整")


def check_risk_assessment(task: Task, mgr: TaskManager) -> CheckResult:
    risk = task.risk
    if not risk.get("level") or "score" not in risk:
        return CheckResult("risk_assessment", False, "task.yaml 里没有风险评估结果")
    if risk.get("level") in ("R2", "R3"):
        design = _read(task, "design.md")
        missing = []
        if not _section(design, "Migration Strategy"):
            missing.append("Migration Strategy")
        if not _section(design, "Rollback Strategy"):
            missing.append("Rollback Strategy")
        if missing:
            return CheckResult("risk_assessment", False, f"{risk['level']} 需在设计里补：{', '.join(missing)}")
        if not risk.get("mitigation"):
            return CheckResult("risk_assessment", False, "R2/R3 需在 task.yaml risk.mitigation 里列出缓解措施")
    return CheckResult("risk_assessment", True, f"{risk['level']} score={risk['score']}")


def check_architecture_consistency(task: Task, mgr: TaskManager) -> CheckResult:
    design = _read(task, "design.md")
    existing = _section(design, "Existing Architecture")
    proposed = _section(design, "Proposed Architecture")
    if len(existing) < 40:
        return CheckResult("architecture_consistency", False, "Existing Architecture 过于简略，无法证明读过现状")
    if not proposed:
        return CheckResult("architecture_consistency", False, "缺少 Proposed Architecture")
    return CheckResult("architecture_consistency", True, "现状与方案两节都有实质内容")


def check_design_conformance(task: Task, mgr: TaskManager) -> CheckResult:
    impl = _read(task, "implementation.md")
    if len(impl.strip()) < 40:
        return CheckResult(
            "design_conformance", False, "implementation.md 缺失或过短：需要记录实际改动与偏离设计之处", advisory=True
        )
    return CheckResult("design_conformance", True, "implementation.md 已记录", advisory=True)


def _git_status(root: Path) -> list[str] | None:
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return [line for line in out.stdout.splitlines() if line.strip()]


def check_no_unrelated_changes(task: Task, mgr: TaskManager) -> CheckResult:
    root = Path(mgr.root)
    lines = _git_status(root)
    if lines is None:
        return CheckResult("no_unrelated_changes", True, "非 git 仓库，跳过", advisory=True)
    touches = [line for line in lines if ".workflow/" not in line]
    return CheckResult(
        "no_unrelated_changes",
        True,
        f"工作区变更 {len(touches)} 个文件；需人工确认是否都与本任务相关",
        advisory=True,
    )


def check_static_analysis(task: Task, mgr: TaskManager) -> CheckResult:
    verify = _read(task, "verification.md")
    results = _section(verify, "Results")
    if any(word in results.lower() for word in ("fmt", "lint", "clippy", "ruff", "basedpyright", "mypy")):
        return CheckResult("static_analysis", True, "verification.md 记录了静态检查结果", advisory=True)
    return CheckResult("static_analysis", True, "verification.md 未提及静态检查，建议补充", advisory=True)


def check_review_result_ok(task: Task, mgr: TaskManager) -> CheckResult:
    review = _read(task, "code-review.md")
    result = _section(review, "Review Result") or review[-400:]
    if not result.strip():
        return CheckResult("review_result_ok", False, "code-review.md 缺少 Review Result 结论")
    low = result.lower()
    hits = [w for w in REJECT_WORDS if w in low]
    if hits:
        return CheckResult("review_result_ok", False, f"审查结论未通过（命中 {hits}）")
    return CheckResult("review_result_ok", True, "审查结论通过")


def check_tests_executed(task: Task, mgr: TaskManager) -> CheckResult:
    verify = _read(task, "verification.md")
    cmds = _section(verify, "Commands")
    results = _section(verify, "Results")
    if not cmds:
        return CheckResult("tests_executed", False, "verification.md 的 Commands 为空：没有执行记录")
    if not results:
        return CheckResult("tests_executed", False, "verification.md 的 Results 为空：没有结果")
    return CheckResult("tests_executed", True, "有命令与结果记录")


def check_evidence_present(task: Task, mgr: TaskManager) -> CheckResult:
    evidence = _section(_read(task, "verification.md"), "Evidence")
    if len(evidence) < 20:
        return CheckResult("evidence_present", False, "Evidence 段缺失或过短：需要真实输出、截图或日志")
    return CheckResult("evidence_present", True, f"Evidence 长度 {len(evidence)}")


def check_acceptance_criteria_closed(task: Task, mgr: TaskManager) -> CheckResult:
    criteria = list(task.data["request"].get("acceptance_criteria") or [])
    coverage = _section(_read(task, "acceptance.md"), "Requirement Coverage")
    if not coverage:
        return CheckResult("acceptance_criteria_closed", False, "acceptance.md 缺少 Requirement Coverage")
    if not criteria:
        return CheckResult("acceptance_criteria_closed", True, "任务未声明验收条件，仅检查章节存在", advisory=True)
    def squash(text: str) -> str:
        # 比较时忽略空白与常见标点差异：表格里 "延迟 <16ms" 与登记项 "延迟<16ms" 视为同一条
        return re.sub(r"[\s`*_|:：，,。;；]+", "", text).lower()

    haystack = squash(coverage)
    missing = [c for c in criteria if squash(c) and squash(c)[:40] not in haystack]
    if missing:
        return CheckResult("acceptance_criteria_closed", False, f"未覆盖：{missing}")
    return CheckResult("acceptance_criteria_closed", True, f"覆盖 {len(criteria)} 条验收条件")


def check_residual_risks_listed(task: Task, mgr: TaskManager) -> CheckResult:
    risks = _section(_read(task, "acceptance.md"), "Residual Risks")
    if not risks:
        return CheckResult("residual_risks_listed", False, "acceptance.md 缺少 Residual Risks")
    return CheckResult("residual_risks_listed", True, f"已列出（{len(risks)} 字符）")


CHECKS: dict[str, Callable[[Task, TaskManager], CheckResult]] = {
    "design_schema": check_design_schema,
    "risk_assessment": check_risk_assessment,
    "architecture_consistency": check_architecture_consistency,
    "design_conformance": check_design_conformance,
    "no_unrelated_changes": check_no_unrelated_changes,
    "static_analysis": check_static_analysis,
    "review_result_ok": check_review_result_ok,
    "tests_executed": check_tests_executed,
    "evidence_present": check_evidence_present,
    "acceptance_criteria_closed": check_acceptance_criteria_closed,
    "residual_risks_listed": check_residual_risks_listed,
}


def run_gate(task: Task, mgr: TaskManager, gate_name: str) -> tuple[bool, list[CheckResult]]:
    bundle: ConfigBundle = mgr.bundle
    gates = bundle.workflow.get("gates") or {}
    gate = gates.get(gate_name)
    if gate is None:
        raise KeyError(f"未定义门禁 {gate_name}（可选：{', '.join(gates)}）")
    results: list[CheckResult] = []
    for name in gate.get("checks") or []:
        fn = CHECKS.get(name)
        if fn is None:
            results.append(CheckResult(name, False, "检查项未实现"))
            continue
        results.append(fn(task, mgr))
    passed = all(r.passed or r.advisory for r in results)
    return passed, results
