"""Approval Engine —— R2 有条件审批 / R3 强制审批，以及审批记录的持久化。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ConfigBundle
from ..util import ChaosError, now_iso, read_json, read_yaml, write_json
from .risk_engine import RiskAssessment


@dataclass
class ApprovalDecision:
    required: bool
    reason: str
    kind: str = "none"
    conditions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "required": self.required,
            "reason": self.reason,
            "kind": self.kind,
            "conditions": list(self.conditions),
        }


class ApprovalEngine:
    def __init__(self, bundle: ConfigBundle):
        self.bundle = bundle
        self.cfg = bundle.risk

    def decide(self, assessment: RiskAssessment, *, operation: str | None = None) -> ApprovalDecision:
        if operation:
            op_decision = self._operation_decision(assessment.level, operation, assessment)
            if op_decision is not None:
                return op_decision
        info = assessment.approval or {}
        return ApprovalDecision(
            required=bool(info.get("required", assessment.approval_required)),
            reason=str(info.get("reason") or "按风险引擎判定"),
            kind=str(info.get("kind") or "level"),
            conditions=list(info.get("conditions") or []),
        )

    def _operation_decision(self, level: str, operation: str, assessment: RiskAssessment) -> ApprovalDecision | None:
        matrix = (self.cfg.get("operations") or {}).get(operation)
        if not isinstance(matrix, dict):
            return None
        verdict = matrix.get(level, matrix.get("auto"))
        if verdict is None:
            return None
        if verdict is True or verdict == "auto":
            return ApprovalDecision(required=False, reason=f"操作 {operation} 在 {level} 下自动允许", kind="operation")
        if verdict is False or verdict == "deny":
            return ApprovalDecision(
                required=False,
                reason=f"操作 {operation} 在 {level} 下被禁止（不是等待审批，而是不允许执行）",
                kind="operation",
            )
        return ApprovalDecision(
            required=True,
            reason=f"操作 {operation} 在 {level} 下需要人工批准（策略：{verdict}）",
            kind="operation",
            conditions=[str(verdict)],
        )


class ApprovalStore:
    """审批记录落 .workflow/state/approvals/<TASK-ID>.json。"""

    def __init__(self, state_dir: Path):
        self.dir = Path(state_dir) / "approvals"

    def path(self, task_id: str) -> Path:
        return self.dir / f"{task_id}.json"

    def load(self, task_id: str) -> dict | None:
        path = self.path(task_id)
        return read_json(path) if path.exists() else None

    def request(self, task_id: str, decision: ApprovalDecision, *, risk_level: str, stage: str | None = None) -> dict:
        record = {
            "task_id": task_id,
            "status": "PENDING",
            "risk_level": risk_level,
            "reason": decision.reason,
            "kind": decision.kind,
            "stage": stage,
            "requested_at": now_iso(),
            "decided_at": None,
            "decided_by": None,
            "note": None,
        }
        write_json(self.path(task_id), record)
        return record

    def decide(self, task_id: str, status: str, *, by: str = "user", note: str | None = None) -> dict:
        record = self.load(task_id)
        if record is None:
            raise ChaosError(f"{task_id} 没有待处理的审批请求")
        if status not in ("GRANTED", "REJECTED"):
            raise ChaosError(f"未知审批结果：{status}（只接受 GRANTED / REJECTED）")
        record.update({"status": status, "decided_at": now_iso(), "decided_by": by, "note": note})
        write_json(self.path(task_id), record)
        return record

    def is_granted(self, task_id: str) -> bool:
        record = self.load(task_id)
        return bool(record and record.get("status") == "GRANTED")

    def is_pending(self, task_id: str) -> bool:
        record = self.load(task_id)
        return bool(record and record.get("status") == "PENDING")
