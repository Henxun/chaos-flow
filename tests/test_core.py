"""Core engine tests: risk, state machine, gates, approvals, events, report."""

from __future__ import annotations

import json
import unittest

from helpers import LOW_RISK, Sandbox, filled, template

from chaos_flow.config import level_for_score, load_bundle
from chaos_flow.events import EventLog
from chaos_flow.policy.approval_engine import ApprovalEngine
from chaos_flow.policy.risk_engine import RiskEngine
from chaos_flow.policy.transition_guard import TransitionGuard
from chaos_flow.report import generate
from chaos_flow.state_machine import StateMachine
from chaos_flow.task_manager import TaskManager, TransitionRefused
from chaos_flow.checks import run_gate
from chaos_flow.util import ChaosError


class RiskEngineTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.engine = RiskEngine(self.bundle)

    def test_threshold_boundaries(self):
        cfg = self.bundle.risk
        cases = (
            (0, "R0"), (19, "R0"),
            (20, "R1"), (39, "R1"),
            (40, "R2"), (69, "R2"),
            (70, "R3"), (100, "R3"),
        )
        for score, level in cases:
            with self.subTest(score=score):
                self.assertEqual(level_for_score(cfg, score), level)

    def test_weights_sum_to_100(self):
        self.assertEqual(sum(self.bundle.risk["weights"].values()), 100)

    def test_all_low_is_r0(self):
        result = self.engine.assess(factors=LOW_RISK)
        self.assertEqual(result.level, "R0")
        self.assertEqual(result.score, 0.0)
        self.assertFalse(result.approval_required)

    def test_all_high_is_r3_with_approval(self):
        factors = {k: "high" for k in LOW_RISK}
        result = self.engine.assess(factors=factors)
        self.assertEqual(result.level, "R3")
        self.assertEqual(result.score, 100.0)
        self.assertTrue(result.approval_required)


class HardRuleTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.engine = RiskEngine(self.bundle)

    def test_single_token_is_r3(self):
        result = self.engine.assess(factors=LOW_RISK, tags=["secret_or_signing_key"])
        self.assertEqual(result.level, "R3")
        self.assertEqual(result.score_before_hard_rules, 0.0)
        self.assertEqual([r["match"] for r in result.hard_rules], ["secret_or_signing_key"])
        self.assertTrue(result.approval_required)
        self.assertEqual(result.approval["kind"], "level")

    def test_ipc_change_raises_level_but_keeps_score(self):
        # 得分不因硬规则被改写，但等级被抬到 R2
        result = self.engine.assess(factors=LOW_RISK, tags=["ipc_protocol_change"])
        self.assertEqual(result.score, 0.0)
        self.assertEqual(result.level, "R2")
        self.assertEqual([r["match"] for r in result.hard_rules], ["ipc_protocol_change"])


    def test_hard_rule_cannot_lower_level(self):
        # ipc_protocol_change 最低 R2，但分数已到 R3 时不能被降回去
        factors = {k: "high" for k in LOW_RISK}
        result = self.engine.assess(factors=factors, tags=["ipc_protocol_change"])
        self.assertEqual(result.level, "R3")

    def test_r2_conditional_approval(self):
        engine = RiskEngine(self.bundle)
        factors = {
            "data_safety": "low",
            "architecture_impact": "high",
            "security": "medium",
            "compatibility": "medium",
            "reversibility": "medium",
            "scope": "high",
        }
        plain = engine.assess(factors=factors)
        self.assertEqual(plain.level, "R2")
        self.assertFalse(plain.approval_required)
        self.assertEqual(plain.approval["kind"], "none")

        gated = engine.assess(factors=factors, tags=["breaking_compatibility"])
        self.assertEqual(gated.level, "R2")
        self.assertTrue(gated.approval_required)
        self.assertEqual(gated.approval["kind"], "conditional")
        self.assertIn("breaking_compatibility", gated.approval["conditions"])


class ApprovalEngineTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.engine = ApprovalEngine(self.bundle)
        self.risk = RiskEngine(self.bundle)

    def test_r0_r1_need_no_approval(self):
        light = dict(LOW_RISK)
        light["scope"] = "medium"
        for factors in (LOW_RISK, light):
            assessment = self.risk.assess(factors=factors)
            self.assertIn(assessment.level, ("R0", "R1"))
            self.assertFalse(self.engine.decide(assessment).required)

    def test_r3_requires_explicit_approval(self):
        assessment = self.risk.assess(factors={k: "high" for k in LOW_RISK})
        decision = self.engine.decide(assessment)
        self.assertTrue(decision.required)
        self.assertEqual(decision.kind, "level")

    def test_operation_matrix_denies_release_for_low_risk(self):
        assessment = self.risk.assess(factors=LOW_RISK)
        decision = self.engine.decide(assessment, operation="release")
        self.assertFalse(decision.required)
        self.assertEqual(decision.kind, "operation")
        self.assertIn("被禁止", decision.reason)

    def test_git_push_always_needs_approval(self):
        assessment = self.risk.assess(factors=LOW_RISK)
        decision = self.engine.decide(assessment, operation="git_push")
        self.assertTrue(decision.required)


class StateMachineTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.sm = StateMachine(self.bundle)

    def check(self, src, dst, task_type="feature", counters=None):
        return self.sm.check(src, dst, task_type=task_type, counters=counters or {})

    def test_training_flow_is_linear(self):
        self.assertEqual(self.sm.flow_next("feature", "CREATED"), "ANALYZING")
        self.assertEqual(self.sm.flow_next("feature", "VERIFYING"), "COMPLETED")

    def test_bugfix_skips_design(self):
        self.assertEqual(self.sm.flow_next("bugfix", "ANALYZING"), "TDD")

    def test_undefined_transition_rejected(self):
        result = self.check("CREATED", "COMPLETED")
        self.assertFalse(result.allowed)
        self.assertEqual(result.code, "not_defined")

    def test_unknown_state_rejected(self):
        result = self.check("CREATED", "DONE")
        self.assertFalse(result.allowed)
        self.assertEqual(result.code, "unknown_state")

    def test_state_outside_flow_rejected(self):
        result = self.check("ANALYZING", "DESIGNING", task_type="bugfix")
        self.assertFalse(result.allowed)
        self.assertEqual(result.code, "outside_flow")

    def test_completed_is_terminal(self):
        result = self.check("COMPLETED", "ANALYZING")
        self.assertFalse(result.allowed)
        self.assertEqual(result.code, "terminal")

    def test_review_loop_budget(self):
        limit = self.sm.limits["max_review_cycles"]
        self.assertTrue(self.check("REVIEWING", "IMPLEMENTING", counters={"review_cycles": limit - 1}).allowed)
        result = self.check("REVIEWING", "IMPLEMENTING", counters={"review_cycles": limit})
        self.assertFalse(result.allowed)
        self.assertEqual(result.code, "limit_exceeded")

    def test_budget_exhausted_can_still_escape(self):
        limit = self.sm.limits["max_review_cycles"]
        result = self.check("REVIEWING", "BLOCKED", counters={"review_cycles": limit})
        self.assertTrue(result.allowed)

    def test_every_state_has_transition_entry(self):
        for state in self.sm.states:
            self.assertIn(state, self.bundle.workflow["transitions"])


class ArtifactGateTests(unittest.TestCase):
    def test_unfilled_template_is_rejected(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.write(task, "requirement.md", template("requirement.md"))
            sb.write(task, "analysis.md", template("analysis.md"))
            with self.assertRaises(TransitionRefused) as ctx:
                sb.manager.transition(task.id, "ANALYZING")
            kinds = {v.kind for v in ctx.exception.result.violations}
            self.assertIn("placeholder_left", kinds)

    def test_missing_file_is_rejected(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            with self.assertRaises(TransitionRefused) as ctx:
                sb.manager.transition(task.id, "ANALYZING")
            self.assertEqual(ctx.exception.result.code, "artifact_missing")
            self.assertIn("requirement.md", " ".join(str(v) for v in ctx.exception.result.violations))

    def test_filled_artifacts_pass(self):
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.fill(task, "requirement.md", "analysis.md")
            sb.manager.transition(task.id, "ANALYZING")
            self.assertEqual(sb.manager.load(task.id).status, "ANALYZING")

    def test_empty_review_report_blocks_verifying(self):
        # REVIEWING 的产物就是审查结论：空文件不能带进 VERIFYING
        with Sandbox() as sb:
            task = sb.manager.create("x", task_type="feature", factors=LOW_RISK)
            sb.fill(task, "requirement.md", "analysis.md", "design.md", "test-plan.md")
            for state in ("ANALYZING", "DESIGNING", "TEST_PLANNING", "TDD", "IMPLEMENTING"):
                sb.manager.transition(task.id, state)
            sb.write(task, "code-review.md", "")
            with self.assertRaises(TransitionRefused) as ctx:
                sb.manager.transition(task.id, "REVIEWING")
            self.assertEqual(ctx.exception.result.code, "artifact_missing")
            kinds = {v.kind for v in ctx.exception.result.violations}
            self.assertIn("empty_file", kinds)


class ReviewGateTests(unittest.TestCase):
    def setUp(self):
        self.sandbox = Sandbox()
        self.sb = self.sandbox
        self.sb.__enter__()
        self.task = self.sb.manager.create("x", task_type="feature", factors=LOW_RISK)
        self.sb.fill(self.task, "requirement.md", "analysis.md")
        self.sb.manager.transition(self.task.id, "ANALYZING")

    def tearDown(self):
        self.sandbox.__exit__(None, None, None)

    def review(self, result):
        body = template("code-review.md").replace("<<FILL>>", "见 findings 表。")
        body = body.replace("必须给出明确结论：`APPROVED` 或 `CHANGES REQUESTED`（附最少必须修的项）。", result)
        self.sb.write(self.task, "code-review.md", body)

    def test_changes_requested_fails_gate(self):
        self.review("CHANGES REQUESTED")
        passed, results = run_gate(self.sb.manager.load(self.task.id), self.sb.manager, "review")
        self.assertFalse(passed)
        self.assertFalse([r for r in results if r.name == "review_result_ok"][0].passed)

    def test_approved_passes_gate(self):
        self.review("APPROVED")
        passed, _ = run_gate(self.sb.manager.load(self.task.id), self.sb.manager, "review")
        self.assertTrue(passed)


if __name__ == "__main__":
    unittest.main()
