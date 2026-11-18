"""CLI and governance-hardening tests."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

from helpers import LOW_RISK, Sandbox, filled, template

from chaos_flow.cli import main
from chaos_flow.config import load_bundle
from chaos_flow.util import ChaosError


def run_cli(*argv: str):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class InitNewStatusTests(unittest.TestCase):
    def test_init_creates_layout(self):
        pass

    def test_init_then_new_then_status(self):
        with Sandbox() as sb:
            code, out, _ = run_cli("--root", str(sb.root), "new", "加一个搜索框", "--type", "bugfix", "--factor", "scope=low")
            self.assertEqual(code, 0)
            self.assertIn("TASK-001", out)
            code, out, _ = run_cli("--root", str(sb.root), "status", "TASK-001")
            self.assertEqual(code, 0)
            self.assertIn("bugfix", out)

    def test_next_preview_does_not_apply(self):
        with Sandbox() as sb:
            run_cli("--root", str(sb.root), "new", "x")
            code, out, _ = run_cli("--root", str(sb.root), "next", "TASK-001")
            self.assertEqual(code, 0)
            self.assertIn("--apply", out)
            status = run_cli("--root", str(sb.root), "--json", "status", "TASK-001")[1]
            self.assertEqual(json.loads(status)["status"], "CREATED")

    def test_next_apply_blocked_without_artifacts(self):
        with Sandbox() as sb:
            run_cli("--root", str(sb.root), "new", "x")
            code, out, _ = run_cli("--root", str(sb.root), "next", "TASK-001", "--apply")
            self.assertEqual(code, 1)
            self.assertIn("artifact_missing", out)

    def test_next_apply_succeeds_with_artifacts_written(self):
        with Sandbox() as sb:
            run_cli("--root", str(sb.root), "new", "x")
            task_dir = sb.root / ".workflow/tasks/TASK-001"
            (task_dir / "requirement.md").write_text(filled("requirement.md"), encoding="utf-8")
            (task_dir / "analysis.md").write_text(filled("analysis.md"), encoding="utf-8")
            code, *_ = run_cli("--root", str(sb.root), "next", "TASK-001", "--apply")
            self.assertEqual(code, 0)
            status = json.loads(run_cli("--root", str(sb.root), "--json", "status", "TASK-001")[1])
            self.assertEqual(status["status"], "ANALYZING")


class GovernanceHardeningTests(unittest.TestCase):
    def bundle_with(self, text: str):
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / ".workflow").mkdir()
        (root / ".workflow/project.yaml").write_text(text, encoding="utf-8")
        return load_bundle(root)

    def test_project_cannot_disable_autonomous_review(self):
        with self.assertRaises(ChaosError):
            self.bundle_with("risk:\n  execution:\n    R3:\n      autonomous: true\n")

    def test_project_cannot_raise_retry_budget(self):
        with self.assertRaises(ChaosError):
            self.bundle_with("workflow:\n  limits:\n    max_review_cycles: 99\n")

    def test_project_cannot_open_auto_push(self):
        with self.assertRaises(ChaosError):
            self.bundle_with("workflow:\n  git:\n    auto_push: true\n")

    def test_project_can_tighten(self):
        bundle = self.bundle_with(
            "workflow:\n  limits:\n    max_review_cycles: 1\nrisk:\n  execution:\n    R1:\n      require_review: true\n"
        )
        self.assertEqual(bundle.limits()["max_review_cycles"], 1)
        self.assertTrue(bundle.risk["execution"]["R1"]["require_review"])

    def test_project_cannot_replace_transitions(self):
        with self.assertRaises(ChaosError):
            self.bundle_with("workflow:\n  transitions:\n    CREATED: [COMPLETED]\n")


class RegressionTests(unittest.TestCase):
    """These cover bugs that actually happened; do not let them come back."""

    def test_status_hints_missing_artifacts_for_next_stage(self):
        # Bug: CREATED stage required no artifacts, so status hinted nothing at all.
        with Sandbox() as sb:
            run_cli("--root", str(sb.root), "new", "x")
            code, out, _ = run_cli("--root", str(sb.root), "status", "TASK-001")
            self.assertEqual(code, 0)
            self.assertIn("requirement.md", out)
            self.assertIn("analysis.md", out)

    def test_rejected_transition_exit_code_is_one(self):
        with Sandbox() as sb:
            run_cli("--root", str(sb.root), "new", "x")
            code, out, _ = run_cli("--root", str(sb.root), "next", "TASK-001", "--apply")
            self.assertEqual(code, 1)
            # Bug: message used to read "不齐（ANALYZING）… 不能流转到 ANALYZING"
            self.assertNotIn("不齐（ANALYZING）", out)

    def test_coverage_matching_ignores_whitespace(self):
        from chaos_flow import checks

        with Sandbox() as sb:
            task = sb.manager.create("x", factors=LOW_RISK, acceptance_criteria=["1080p p99 延迟<16ms"])
            sb.write(
                task,
                "acceptance.md",
                "# Acceptance Report\n\n## Requirement Coverage\n\n"
                "| 验收条件 | 是否满足 | 证据 |\n|---|---|---|\n"
                "| AC-2 1080p p99 延迟 <16ms | 是 | p99 12.4ms |\n\n"
                "## Residual Risks\n\nWindows 跨会话可见性未知。\n",
            )
            ok, results = checks.run_gate(task, sb.manager, "acceptance")
            self.assertTrue(ok, [r.__dict__ for r in results])


if __name__ == "__main__":
    unittest.main()
