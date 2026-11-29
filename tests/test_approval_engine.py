"""ApprovalDecision / ApprovalEngine 操作矩阵 / ApprovalStore 的分支覆盖。

目的：把 policy/approval_engine.py 覆盖率从 71% 提到 ≥85%，不调下限。
操作矩阵语义（config/risk-policy.yaml）：auto/True→放行、deny/False→禁止（非审批）、
其它字符串→需审批；未知操作或未知等级未登记时回退到 assessment 的审批判定。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from helpers import LOW_RISK

from chaos_flow.policy.approval_engine import ApprovalDecision, ApprovalEngine, ApprovalStore
from chaos_flow.policy.risk_engine import RiskEngine
from chaos_flow.config import load_bundle
from chaos_flow.util import ChaosError


class ApprovalDecisionTests(unittest.TestCase):
    def test_to_dict_roundtrips_all_fields(self):
        d = ApprovalDecision(True, "需要批准", kind="operation", conditions=["approve", "log"])
        self.assertEqual(
            d.to_dict(),
            {"required": True, "reason": "需要批准", "kind": "operation", "conditions": ["approve", "log"]},
        )

    def test_to_dict_snapshots_conditions_at_call_time(self):
        conditions = ["a"]
        d = ApprovalDecision(False, "x", conditions=conditions)
        snapshot = d.to_dict()
        conditions.append("b")  # 改原 list 不影响已经取到的快照
        self.assertEqual(snapshot["conditions"], ["a"])
        self.assertEqual(d.to_dict()["conditions"], ["a", "b"])


class OperationMatrixTests(unittest.TestCase):
    def setUp(self):
        self.bundle = load_bundle()
        self.engine = ApprovalEngine(self.bundle)
        self.risk = RiskEngine(self.bundle)
        self.low = self.risk.assess(factors=LOW_RISK)      # R0
        self.high = self.risk.assess(factors={k: "high" for k in LOW_RISK})  # R3

    def test_auto_operation_is_allowed_without_approval(self):
        d = self.engine.decide(self.low, operation="read_files")
        self.assertFalse(d.required)
        self.assertEqual(d.kind, "operation")
        self.assertIn("自动允许", d.reason)

    def test_denied_operation_is_forbidden_not_pending(self):
        d = self.engine.decide(self.high, operation="release")
        # R3 release=approve，R0 release=deny；用 R0 验证 deny 分支
        d0 = self.engine.decide(self.low, operation="release")
        self.assertFalse(d0.required)
        self.assertIn("被禁止", d0.reason)
        self.assertNotEqual(d.kind, "")

    def test_approve_operation_requires_human(self):
        d = self.engine.decide(self.high, operation="git_push")
        self.assertTrue(d.required)
        self.assertEqual(d.kind, "operation")
        self.assertEqual(d.conditions, ["approve"])

    def test_unknown_operation_falls_back_to_risk_decision(self):
        d = self.engine.decide(self.high, operation="no_such_operation")
        self.assertEqual(d.kind, self.engine.decide(self.high).kind)
        self.assertTrue(d.required)  # R3 本来就要审批

    def test_matrix_auto_key_is_used_when_level_absent(self):
        # edit_code 只有 auto 键，任何等级都走 auto
        d = self.engine.decide(self.high, operation="edit_code")
        self.assertFalse(d.required)
        self.assertIn("自动允许", d.reason)


class ApprovalStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ApprovalStore(Path(self._tmp.name))
        self.decision = ApprovalDecision(True, "需人工批准", kind="level")

    def tearDown(self):
        self._tmp.cleanup()

    def test_request_persists_pending_record(self):
        rec = self.store.request("T-1", self.decision, risk_level="R3", stage="REVIEWING")
        self.assertEqual(rec["status"], "PENDING")
        self.assertEqual(rec["risk_level"], "R3")
        self.assertEqual(rec["stage"], "REVIEWING")
        self.assertIsNone(rec["decided_at"])
        self.assertTrue(self.store.path("T-1").exists())

    def test_grant_and_pending_state(self):
        self.store.request("T-2", self.decision, risk_level="R3")
        self.assertTrue(self.store.is_pending("T-2"))
        self.assertFalse(self.store.is_granted("T-2"))
        rec = self.store.decide("T-2", "GRANTED", by="chief", note="ok")
        self.assertEqual(rec["decided_by"], "chief")
        self.assertEqual(rec["note"], "ok")
        self.assertTrue(self.store.is_granted("T-2"))
        self.assertFalse(self.store.is_pending("T-2"))

    def test_reject_state(self):
        self.store.request("T-3", self.decision, risk_level="R3")
        rec = self.store.decide("T-3", "REJECTED")
        self.assertEqual(rec["status"], "REJECTED")
        self.assertFalse(self.store.is_granted("T-3"))

    def test_load_missing_returns_none(self):
        self.assertIsNone(self.store.load("T-404"))
        self.assertFalse(self.store.is_pending("T-404"))
        self.assertFalse(self.store.is_granted("T-404"))

    def test_decide_missing_record_raises(self):
        with self.assertRaises(ChaosError):
            self.store.decide("T-404", "GRANTED")

    def test_decide_invalid_status_raises(self):
        self.store.request("T-4", self.decision, risk_level="R3")
        with self.assertRaises(ChaosError) as ctx:
            self.store.decide("T-4", "MAYBE")
        self.assertIn("GRANTED", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
