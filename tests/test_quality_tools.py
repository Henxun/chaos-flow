"""Q1/Q2/Q3④: 工具接入、覆盖率下限、门禁不得含 advisory 检查。

这些用例锁治理基线：工具命令单一来源在 config/workflow.yaml，下限不可下调，
gates.checks 里不允许出现「只报告不拦截」的项——否则门禁会静默失效。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from helpers import ROOT, Sandbox

from chaos_flow.config import FORBIDDEN_OVERRIDES, load_bundle


class QualityToolConfigTests(unittest.TestCase):
    def test_tool_commands_have_single_source_in_workflow_config(self):
        q = load_bundle().workflow.get("quality") or {}
        tools = q.get("tools") or {}
        self.assertIn("lint", tools)
        self.assertIn("type", tools)
        self.assertIn("ruff", tools["lint"]["argv"])
        self.assertIn("mypy", tools["type"]["argv"])

    def test_coverage_floors_are_not_lowered(self):
        q = load_bundle().workflow.get("quality") or {}
        cov = q.get("coverage") or {}
        self.assertGreaterEqual(cov.get("total_floor", 0), 60)
        self.assertGreaterEqual(cov.get("gate_floor", 0), 85)

    def test_quality_block_is_not_project_overridable(self):
        self.assertIn(("workflow", "quality"), [tuple(p) for p in FORBIDDEN_OVERRIDES])


class QualityRunnerTests(unittest.TestCase):
    def test_missing_tool_is_reported_unavailable_not_crash(self):
        from chaos_flow.quality import run_tool

        cfg = {"tools": {"ghost": {"argv": ["chaos-flow-no-such-tool-9f3a"], "timeout": 5}}}
        run = run_tool("ghost", cfg, cwd=Path(ROOT))
        self.assertFalse(run.available)
        self.assertEqual(run.returncode, 127)
        self.assertEqual(run.tool, "ghost")

    def test_reason_codes_for_unavailable_and_failed_tool(self):
        from chaos_flow.quality import ToolRun, reason

        unavailable = ToolRun("ruff", ("ruff",), 127, "", "", False)
        self.assertEqual(reason(unavailable), "tool_unavailable:ruff")
        failed = ToolRun("mypy", ("mypy",), 2, "", "boom", True)
        self.assertEqual(reason(failed), "tool_failed:mypy:rc=2")


class GateNoAdvisoryTests(unittest.TestCase):
    def test_no_gate_lists_an_advisory_check(self):
        # 设计 §5.1: gates.*.checks 中任何检查都不得返回 advisory=True
        from chaos_flow import checks

        bundle = load_bundle()
        gates = bundle.workflow.get("gates") or {}
        for gate_name, gate in gates.items():
            for check_name in gate.get("checks") or []:
                fn = checks.CHECKS.get(check_name)
                if fn is None:
                    continue
                with Sandbox() as sb:
                    task = sb.manager.create("x", task_type="feature", factors={})
                    result = fn(task, sb.manager)
                    with self.subTest(gate=gate_name, check=check_name):
                        self.assertFalse(result.advisory, f"{gate_name}.checks 含 advisory 项 {check_name}")

    def test_unrelated_changes_is_report_item_not_blocker(self):
        from chaos_flow.checks import CHECKS

        bundle = load_bundle()
        impl = (bundle.workflow.get("gates") or {}).get("implementation") or {}
        self.assertNotIn("no_unrelated_changes", impl.get("checks") or [])
        self.assertIn("no_unrelated_changes", impl.get("report_checks") or [])
        self.assertIn("no_unrelated_changes", CHECKS)  # 函数保留


if __name__ == "__main__":
    unittest.main()
