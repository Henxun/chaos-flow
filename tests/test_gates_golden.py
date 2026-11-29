"""Golden cases: a broken artifact must make its gate FAIL, never pass silently.

分两组：
  - BrokenArtifactGateTests：回归锁，坏 task.yaml / 缺章节 design.md / 残留占位符 /
    R2 缺回滚方案，当前实现下就必须 FAIL；另有一条完整产物 PASS 的正对照，
    证明失败是坏输入造成的，不是测试脚手架本身坏了。
  - SectionExtractionGoldenTests / GateFailReasonTests：按设计文档锁新增契约，
    依赖 FlowDev 的 extract_section / reason code / 去 advisory 改造。
"""
from __future__ import annotations

import unittest
from unittest import mock

from helpers import FILLER, LOW_RISK, Sandbox, filled, template

from chaos_flow.checks import run_gate

IMPL_BODY = (
    "实现记录：把章节抽取从 checks 迁到 artifact_validator，用结构化 code 取代隐式回退；"
    "命令与输出均在 verification.md 留痕。与设计文档无偏差。"
)

DESIGN_SECTIONS = [
    "Background",
    "Existing Architecture",
    "Proposed Architecture",
    "Module Responsibilities",
    "Interface Definitions",
    "Data Flow",
    "Thread and Process Model",
    "Resource Ownership",
    "Error Handling",
    "Cross-platform Compatibility",
    "Migration Strategy",
    "Rollback Strategy",
    "Risks",
]

VERIFY_GOOD = (
    "# Verification\n\n## Environment\n\nPython 3.12, macOS, PyYAML。\n\n"
    "## Commands\n\npython3 -m unittest discover -s tests -q\n\n"
    "## Results\n\nRan 56 tests in 0.562s\n\nOK\n\n"
    "## Evidence\n\nRan 56 tests in 0.562s\n\nOK\n"
)
VERIFY_FAKE_CMD = (
    "# Verification\n\n## Environment\n\nlocal\n\n"
    "## Commands\n\necho hello\n\n## Results\n\nok\n\n"
    "## Evidence\n\nRan 56 tests in 0.562s\n\nOK\n"
)
VERIFY_EMPTY_EVIDENCE = (
    "# Verification\n\n## Environment\n\nlocal\n\n"
    "## Commands\n\npython3 -m unittest discover -s tests -q\n\n"
    "## Results\n\nRan 56 tests in 0.562s\n\nOK\n\n"
    "## Evidence\n\n" + "证" * 20 + "\n"
)
REVIEW_BOLD_ONLY = (
    "# Code Review\n\n## Summary\n\n改动范围清楚。\n\n## Findings\n\n无。\n\n"
    "**Review Result**\n\nAPPROVED\n"
)
ACC_UNMET = (
    "# Acceptance Report\n\n## Requirement Coverage\n\n"
    "| 验收条件 | 是否满足 | 证据 |\n|---|---|---|\n"
    "| 必须支持 1080p | 未满足 | 无 |\n\n"
    "## Test Results\n\nRan 56 tests\nOK\n\n"
    "## Known Limitations\n\n无\n\n"
    "## Residual Risks\n\n无已知残留风险。\n\n"
    "## Final Decision\n\nACCEPTED WITH KNOWN LIMITATIONS\n"
)
ACC_NO_RESIDUAL = (
    "# Acceptance Report\n\n## Requirement Coverage\n\n全部覆盖\n\n"
    "## Test Results\n\nRan 56 tests\nOK\n\n"
    "## Known Limitations\n\n无\n\n"
    "## Final Decision\n\nACCEPTED\n"
)


def design_body(drop: str | None = None) -> str:
    """构造一份除 drop 外章节齐全、无占位符的 design.md。"""
    lines = ["# Technical Design", ""]
    for section in DESIGN_SECTIONS:
        if section == drop:
            continue
        lines += [f"## {section}", FILLER.strip(), ""]
    return "\n".join(lines)


class BrokenArtifactGateTests(unittest.TestCase):
    """坏输入必须拦截——这四条是本次 golden case 的核心回归锁。"""

    def test_complete_design_passes_design_gate(self):
        # 正对照：脚手架本身能产出一份通过门禁的 design.md
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "design.md", design_body())
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "design")
            self.assertTrue(passed, [r.__dict__ for r in results])

    def test_bad_task_yaml_without_risk_result_fails_design_gate(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "design.md", design_body())  # 只让 risk_assessment 失败
            sb.write(
                task,
                "task.yaml",
                "id: TASK-001\ntitle: x\nstatus: DESIGNING\ntype: feature\n"
                "request:\n  acceptance_criteria: []\nrisk: {}\n",
            )
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "design")
            self.assertFalse(passed, [r.__dict__ for r in results])
            risk = [r for r in results if r.name == "risk_assessment"][0]
            self.assertFalse(risk.passed)
            self.assertIn("风险评估", risk.detail)

    def test_design_with_missing_section_fails_design_gate(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "design.md", design_body(drop="Proposed Architecture"))
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "design")
            self.assertFalse(passed, [r.__dict__ for r in results])
            schema = [r for r in results if r.name == "design_schema"][0]
            self.assertFalse(schema.passed)
            self.assertIn("missing_section", schema.detail)
            self.assertIn("Proposed Architecture", schema.detail)

    def test_design_with_unfilled_placeholder_fails_design_gate(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "design.md", template("design.md"))
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "design")
            self.assertFalse(passed, [r.__dict__ for r in results])
            schema = [r for r in results if r.name == "design_schema"][0]
            self.assertFalse(schema.passed)
            self.assertIn("placeholder_left", schema.detail)
            self.assertIn("<<FILL>>", schema.detail)

    def test_r2_design_without_rollback_strategy_fails_design_gate(self):
        with Sandbox() as sb:
            task = sb.manager.create(
                "x",
                task_type="feature",
                factors=LOW_RISK,
                tags=["ipc_protocol_change"],
                mitigation=["回滚到旧协议版本"],
            )
            self.assertEqual(task.risk["level"], "R2")
            sb.write(task, "design.md", design_body(drop="Rollback Strategy"))
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "design")
            self.assertFalse(passed, [r.__dict__ for r in results])
            risk = [r for r in results if r.name == "risk_assessment"][0]
            self.assertFalse(risk.passed)
            self.assertIn("Rollback Strategy", risk.detail)


class SectionExtractionGoldenTests(unittest.TestCase):
    """Q4：章节匹配语义统一，extract_section 必须给出结构化 code。"""

    # (doc, title, min_chars, expect_code) —— 前四条命中、后四条不命中
    SECTION_CASES = [
        ("## Results\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "ok"),
        ("## 1. Results\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "ok"),
        ("## 2.1 Results\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "ok"),
        ("## 2.1.3 Results\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "ok"),
        ("**Results**\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "section_not_found"),
        ("##Results\n\nRan 56 tests in 0.562s\n\nOK\n", "Results", 1, "section_not_found"),
        ("## Results\n\nfirst body\n\n## 2. Results\n\nsecond body\n", "Results", 1, "duplicate_section"),
        ("## Results\n\nshort\n", "Results", 20, "empty_section"),
    ]

    def test_section_matching_returns_structured_code(self):
        from chaos_flow.policy.artifact_validator import extract_section

        for doc, title, min_chars, expect_code in self.SECTION_CASES:
            with self.subTest(expect=expect_code, heading=doc.splitlines()[0]):
                result = extract_section(doc, title, min_chars=min_chars)
                self.assertEqual(result.code, expect_code)
                self.assertEqual(result.title, title)
                if expect_code != "ok":
                    self.assertEqual(result.text, "")

    def test_numeric_prefix_stripping_does_not_eat_3d_rendering(self):
        from chaos_flow.policy.artifact_validator import extract_section

        result = extract_section("## 3D Rendering\n\nGPU 渲染路径。\n", "3D Rendering")
        self.assertEqual(result.code, "ok")

    def test_review_result_heading_missing_fails_gate_without_tail_fallback(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "code-review.md", REVIEW_BOLD_ONLY)
            passed, results = run_gate(sb.manager.load(task.id), sb.manager, "review")
            self.assertFalse(passed, [r.__dict__ for r in results])
            review = [r for r in results if r.name == "review_result_ok"][0]
            self.assertFalse(review.passed)
            self.assertIn("section_not_found:Review Result", review.detail)


class GateFailReasonTests(unittest.TestCase):
    """Q3/Q5：每条门禁检查都要有可定位的失败理由码，不能靠 advisory 蒙混过关。"""

    # Q5_CASES = fake_command / empty_talk / criteria_unmet 三行，已并入本表
    GATE_FAIL_CASES = [
        ("design", "design_schema", "design_missing_section", {}, "missing_section"),
        ("design", "risk_assessment", "task_bad", {}, "风险评估"),
        ("design", "risk_assessment", "r2_no_rollback", {"r2": True}, "Rollback Strategy"),
        ("design", "architecture_consistency", "design_no_existing", {}, "Existing Architecture"),
        ("implementation", "design_conformance", "impl_short", {}, "short_section:implementation.md"),
        ("implementation", "static_analysis", "no_static_tools", {}, "evidence_missing:exit_zero:ruff"),
        ("review", "review_result_ok", "review_bold_only", {}, "section_not_found:Review Result"),
        ("verification", "tests_executed", "fake_command", {}, "no_test_command"),
        ("verification", "evidence_present", "empty_talk", {}, "evidence_missing:test_output"),
        ("acceptance", "acceptance_criteria_closed", "criteria_unmet", {"criteria": ["必须支持 1080p"]}, "criteria_unmet"),
        ("acceptance", "residual_risks_listed", "no_residual", {}, None),
    ]

    def _build(self, sb, break_kind: str, kw: dict):
        r2 = kw.get("r2", False)
        task = sb.manager.create(
            "x",
            task_type="feature",
            factors=LOW_RISK,
            tags=["ipc_protocol_change"] if r2 else [],
            acceptance_criteria=kw.get("criteria", []),
            mitigation=["回滚到旧协议版本"] if r2 else None,
        )
        for name in (
            "requirement.md",
            "analysis.md",
            "design.md",
            "test-plan.md",
            "code-review.md",
            "verification.md",
            "acceptance.md",
        ):
            sb.write(task, name, filled(name))
        sb.write(task, "implementation.md", IMPL_BODY)

        writers = {
            "design_missing_section": ("design.md", design_body(drop="Proposed Architecture")),
            "task_bad": (
                "task.yaml",
                "id: TASK-001\ntitle: x\nstatus: DESIGNING\ntype: feature\n"
                "request:\n  acceptance_criteria: []\nrisk: {}\n",
            ),
            "r2_no_rollback": ("design.md", design_body(drop="Rollback Strategy")),
            "design_no_existing": ("design.md", design_body(drop="Existing Architecture")),
            "impl_short": ("implementation.md", "short"),
            "no_static_tools": ("verification.md", filled("verification.md")),
            "review_bold_only": ("code-review.md", REVIEW_BOLD_ONLY),
            "fake_command": ("verification.md", VERIFY_FAKE_CMD),
            "empty_talk": ("verification.md", VERIFY_EMPTY_EVIDENCE),
            "criteria_unmet": ("acceptance.md", ACC_UNMET),
            "no_residual": ("acceptance.md", ACC_NO_RESIDUAL),
        }
        name, text = writers[break_kind]
        sb.write(task, name, text)
        return task

    def test_each_broken_artifact_fails_its_gate(self):
        for gate, check, break_kind, kw, expect_code in self.GATE_FAIL_CASES:
            with self.subTest(gate=gate, check=check, broken=break_kind):
                with Sandbox() as sb:
                    task = self._build(sb, break_kind, kw)
                    passed, results = run_gate(sb.manager.load(task.id), sb.manager, gate)
                    self.assertFalse(passed, [r.__dict__ for r in results])
                    hit = [r for r in results if r.name == check]
                    self.assertTrue(hit, f"门禁 {gate} 没有运行检查 {check}")
                    self.assertFalse(hit[0].passed, hit[0].__dict__)
                    if expect_code:
                        self.assertIn(expect_code, hit[0].detail)


# Results 段含合法的 ruff/mypy exit-zero 记录，让 check_static_analysis 走到"真跑工具"分支。
VERIFY_TOOL_EVIDENCE_OK = (
    "# Verification\n\n## Environment\n\nPython 3.12\n\n"
    "## Commands\n\nruff check src tests; mypy src/chaos_flow\n\n"
    "## Results\n\n| 工具 | 退出码 |\n|---|---|\n"
    "| ruff check src tests | 0 |\n| mypy src/chaos_flow | 0 |\n\n"
    "## Evidence\n\nRan 56 tests in 0.562s\nOK\n"
)


class StaticAnalysisToolRunTests(unittest.TestCase):
    """回归锁 Finding 1：证据齐全时仍必须真跑工具，工具不可用/失败都要 FAIL。

    若把 check_static_analysis 的真跑逻辑替换成"永远 PASS"，这两条必然变红。
    用 monkeypatch 注入假 run_tool，不依赖机器上是否装了 ruff/mypy。
    """

    def _task_with_valid_evidence(self, sb):
        task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
        sb.write(task, "implementation.md", IMPL_BODY)
        sb.write(task, "verification.md", VERIFY_TOOL_EVIDENCE_OK)
        return task

    @staticmethod
    def _fake_run(*, available: bool, returncode: int):
        from chaos_flow.quality import ToolRun

        tool = "ruff"
        return lambda name, cfg, cwd: ToolRun(tool, ("ruff",), returncode, "", "", available)

    def test_tool_unavailable_with_valid_evidence_fails_gate(self):
        from chaos_flow.checks import check_static_analysis

        with Sandbox() as sb:
            task = sb.manager.load(self._task_with_valid_evidence(sb).id)
            with mock.patch("chaos_flow.quality.run_tool", self._fake_run(available=False, returncode=127)):
                result = check_static_analysis(task, sb.manager)
            self.assertFalse(result.passed, result.__dict__)
            self.assertIn("static_analysis_missing:tool_unavailable:ruff", result.detail)

    def test_tool_failed_with_valid_evidence_fails_gate(self):
        from chaos_flow.checks import check_static_analysis

        with Sandbox() as sb:
            task = sb.manager.load(self._task_with_valid_evidence(sb).id)
            with mock.patch("chaos_flow.quality.run_tool", self._fake_run(available=True, returncode=1)):
                result = check_static_analysis(task, sb.manager)
            self.assertFalse(result.passed, result.__dict__)
            self.assertIn("static_analysis_missing:tool_failed:ruff:rc=1", result.detail)

    def test_gate_fails_when_tool_run_is_forced_to_pass_but_returns_fail_state(self):
        # 走完整 run_gate 路径，证明 implementation 门禁确实拦截，而非只单测 check 函数
        with Sandbox() as sb:
            task = sb.manager.load(self._task_with_valid_evidence(sb).id)
            with mock.patch("chaos_flow.quality.run_tool", self._fake_run(available=False, returncode=127)):
                passed, results = run_gate(task, sb.manager, "implementation")
            self.assertFalse(passed, [r.__dict__ for r in results])
            hit = [r for r in results if r.name == "static_analysis"][0]
            self.assertFalse(hit.passed)
            self.assertIn("static_analysis_missing:tool_unavailable:ruff", hit.detail)


class VerdictEnglishWordBoundaryTests(unittest.TestCase):
    """回归锁 Finding 2：英文 "no" 只按整词/相邻词判定，不误伤含 no 子串的合法词。"""

    def _result_for_verdict(self, sb, verdict: str):
        from chaos_flow.checks import check_acceptance_criteria_closed

        task = sb.manager.create("x", task_type="feature", factors=LOW_RISK, acceptance_criteria=["必须支持 1080p"])
        sb.write(
            task,
            "acceptance.md",
            "# Acceptance Report\n\n## Requirement Coverage\n\n"
            "| 验收条件 | 是否满足 | 证据 |\n|---|---|---|\n"
            f"| 必须支持 1080p | {verdict} | 实测 12.4ms |\n\n"
            "## Residual Risks\n\n无\n",
        )
        return check_acceptance_criteria_closed(sb.manager.load(task.id), sb.manager)

    def test_english_words_containing_no_are_not_unmet(self):
        for verdict in ("nonblocking", "notes attached"):
            with self.subTest(verdict=verdict), Sandbox() as sb:
                result = self._result_for_verdict(sb, verdict)
                self.assertTrue(result.passed, f"{verdict} 被误判为未满足：{result.detail}")

    def test_explicit_unmet_verdicts_still_fail(self):
        for verdict in ("否", "未满足", "not met", "no"):
            with self.subTest(verdict=verdict), Sandbox() as sb:
                result = self._result_for_verdict(sb, verdict)
                self.assertFalse(result.passed, f"{verdict} 应判未满足却通过：{result.detail}")
                self.assertIn("criteria_unmet", result.detail)


if __name__ == "__main__":
    unittest.main()
