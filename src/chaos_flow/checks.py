"""质量门禁的实际检查逻辑。

每个 check 返回 CheckResult。advisory=True 的检查只报告不拦截（例如
"变更是否与本任务无关"需要判断业务语义，代码只能给信号），它们只出现在
配置里的 report_checks 中；gates.*.checks 里不允许出现 advisory 项。
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import ConfigBundle
from .policy.artifact_validator import ArtifactValidator, SectionResult, extract_section
from .task_manager import Task, TaskManager

REJECT_WORDS = ("reject", "rejected", "changes requested", "blocked", "不通过", "驳回", "需返工")
#: 结论列"未满足"判定。中文按子串（"否/未满足/未达成"），英文按 token 整词，
#: 避免 "no" 子串误伤 "nonblocking"/"notes attached" 这类合法英文结论。
UNMET_ZH_SUBSTR = ("否", "未满足", "未达成")
UNMET_EN_WORDS = ("no",)
DEFAULT_TEST_PATTERNS = ("unittest", "pytest", "coverage run")


def _verdict_unmet(verdict: str) -> bool:
    low = verdict.lower()
    if any(w in low for w in UNMET_ZH_SUBSTR):
        return True
    toks = [t for t in re.split(r"[^a-z]+", low) if t]
    if any(t in UNMET_EN_WORDS for t in toks):
        return True
    # "not met" 相邻两词也算未满足（等价 "no"）
    return any(a == "not" and b == "met" for a, b in zip(toks, toks[1:]))


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    advisory: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "passed": self.passed, "detail": self.detail, "advisory": self.advisory}


def _section(text: str, title: str) -> str:
    """薄包装：只取正文，兼容旧的「不关心 reason code」调用。"""
    return extract_section(text, title).text


def _section_detail(text: str, title: str) -> SectionResult:
    """需要理由码的检查走这里，拿到结构化 code。"""
    return extract_section(text, title)


def _reason(code: str, title: str) -> str:
    """把 section code 变成 CheckResult.detail 里的稳定理由码。"""
    if code == "ok":
        return ""
    return f"{code}:{title}"


def _tokens(line: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", line.lower()) if t]


def _exit_zero_recorded(text: str, tool: str) -> bool:
    """同一行出现工具名且出现独立 token 0 → 记为一条 exit-zero 记录。"""
    want = tool.lower()
    for line in text.splitlines():
        toks = _tokens(line)
        if want in toks and "0" in toks:
            return True
    return False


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
    if len(re.sub(r"\s+", "", impl)) < 40:
        return CheckResult("design_conformance", False, "short_section:implementation.md")
    return CheckResult("design_conformance", True, "implementation.md 已记录")


def _git_status(root: Path) -> list[str] | None:
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=20,
            # 文件名可能含非 ASCII（中文路径）。不指定编码按 locale 解码：
            # Windows cp1252 会在 subprocess 读线程里抛 UnicodeDecodeError。
            # 与 quality.py 的工具执行器同一修复模式（CI Windows 实测过崩溃机理）。
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return [line for line in out.stdout.splitlines() if line.strip()]


def check_no_unrelated_changes(task: Task, mgr: TaskManager) -> CheckResult:
    """报告项（不拦截）：变更是否都与本任务相关需要语义判断。"""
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


def _workflow_quality(mgr: TaskManager) -> dict:
    return (mgr.bundle.workflow.get("quality") or {})


def check_static_analysis(task: Task, mgr: TaskManager) -> CheckResult:
    """先查 verification.md 的 Results 证据，证据齐了再真跑 ruff/mypy。

    证据优先：缺 ruff 记录 → evidence_missing:exit_zero:ruff；缺 mypy →
    evidence_missing:exit_zero:mypy；证据齐全但工具不可用/失败 → reason code。
    """
    verify = _read(task, "verification.md")
    results = _section_detail(verify, "Results")
    if results.code != "ok":
        return CheckResult("static_analysis", False, _reason(results.code, "Results"))
    if not _exit_zero_recorded(results.text, "ruff"):
        return CheckResult("static_analysis", False, "evidence_missing:exit_zero:ruff")
    if not _exit_zero_recorded(results.text, "mypy"):
        return CheckResult("static_analysis", False, "evidence_missing:exit_zero:mypy")

    from .quality import reason, run_tool

    quality = _workflow_quality(mgr)
    cwd = Path(mgr.root) if getattr(mgr, "root", None) else Path.cwd()
    for name in ("lint", "type"):
        run = run_tool(name, quality, cwd=cwd)
        if not run.available or run.returncode != 0:
            return CheckResult("static_analysis", False, f"static_analysis_missing:{reason(run)}")
    return CheckResult("static_analysis", True, "ruff 与 mypy 均有 exit-zero 记录且实跑通过")


def check_review_result_ok(task: Task, mgr: TaskManager) -> CheckResult:
    review = _read(task, "code-review.md")
    sec = _section_detail(review, "Review Result")
    if sec.code != "ok":
        return CheckResult("review_result_ok", False, _reason(sec.code, "Review Result"))
    low = sec.text.lower()
    hits = [w for w in REJECT_WORDS if w in low]
    if hits:
        return CheckResult("review_result_ok", False, "review_rejected")
    return CheckResult("review_result_ok", True, "审查结论通过")


def check_tests_executed(task: Task, mgr: TaskManager) -> CheckResult:
    verify = _read(task, "verification.md")
    cmds = _section_detail(verify, "Commands")
    results = _section_detail(verify, "Results")
    if cmds.code != "ok" or results.code != "ok":
        title = "Commands" if cmds.code != "ok" else "Results"
        bad = cmds if cmds.code != "ok" else results
        return CheckResult("tests_executed", False, _reason(bad.code, title))
    evidence = _workflow_quality(mgr).get("evidence") or {}
    patterns = [str(p).lower() for p in (evidence.get("test_command_patterns") or DEFAULT_TEST_PATTERNS)]
    cmd_low = cmds.text.lower()
    if not any(p in cmd_low for p in patterns):
        return CheckResult("tests_executed", False, "no_test_command")
    res_low = results.text.lower()
    has_ran_ok = bool(re.search(r"ran\s+\d+\s+tests", res_low)) and "ok" in res_low
    if not (has_ran_ok or _exit_zero_recorded(results.text, "tests")):
        return CheckResult("tests_executed", False, "evidence_missing:exit_zero:tests")
    return CheckResult("tests_executed", True, "有真实测试命令与通过记录")


def check_evidence_present(task: Task, mgr: TaskManager) -> CheckResult:
    sec = _section_detail(_read(task, "verification.md"), "Evidence")
    if sec.code != "ok":
        return CheckResult("evidence_present", False, _reason(sec.code, "Evidence"))
    real = bool(re.search(r"ran\s+\d+\s+tests", sec.text.lower())) or bool(re.search(r"\bok\b", sec.text.lower()))
    if len(sec.text) < 20 or not real:
        return CheckResult("evidence_present", False, "evidence_missing:test_output")
    return CheckResult("evidence_present", True, f"Evidence 长度 {len(sec.text)}")


def check_acceptance_criteria_closed(task: Task, mgr: TaskManager) -> CheckResult:
    criteria = list(task.data["request"].get("acceptance_criteria") or [])
    coverage = _section_detail(_read(task, "acceptance.md"), "Requirement Coverage")
    if coverage.code != "ok":
        return CheckResult("acceptance_criteria_closed", False, _reason(coverage.code, "Requirement Coverage"))
    if not criteria:
        # 无 criteria 时沿用旧行为（只看章节存在），但不再 advisory。
        return CheckResult("acceptance_criteria_closed", True, "任务未声明验收条件，仅检查章节存在")

    def squash(text: str) -> str:
        # 比较时忽略空白与常见标点差异：表格里 "延迟 <16ms" 与登记项 "延迟<16ms" 视为同一条
        return re.sub(r"[\s`*_|:：，,。;；]+", "", text).lower()

    haystack = squash(coverage.text)
    missing = [c for c in criteria if squash(c) and squash(c)[:40] not in haystack]
    if missing:
        return CheckResult("acceptance_criteria_closed", False, f"missing:{missing}")

    # 结论列：Requirement Coverage 表格里对应行的第二列写"否/未满足/未达成/no/not met"即 FAIL
    for line in coverage.text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 3:
            continue
        verdict = cells[2].lower()
        if not _verdict_unmet(verdict):
            continue
        row = squash(line)
        for c in criteria:
            key = squash(c)[:40]
            if key and key in row:
                return CheckResult("acceptance_criteria_closed", False, f"criteria_unmet:{key}")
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
    """签名与返回不变；内部先跑 checks，再跑 report_checks（advisory=True）。"""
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
    for name in gate.get("report_checks") or []:
        fn = CHECKS.get(name)
        if fn is None:
            results.append(CheckResult(name, True, "报告项未实现", advisory=True))
            continue
        r = fn(task, mgr)
        results.append(CheckResult(r.name, r.passed, r.detail, advisory=True))
    passed = all(r.passed or r.advisory for r in results)
    return passed, results
