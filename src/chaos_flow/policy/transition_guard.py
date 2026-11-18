"""Transition Guard —— 把状态机、产物门禁、审批状态合成一道闸门。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ConfigBundle
from ..state_machine import StateMachine
from .approval_engine import ApprovalStore
from .artifact_validator import ArtifactValidator, Violation

APPROVAL_STATES = {"WAITING_APPROVAL"}


@dataclass
class GuardResult:
    allowed: bool
    code: str
    reasons: list[str] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "code": self.code,
            "reasons": list(self.reasons),
            "violations": [v.to_dict() for v in self.violations],
            "counters": dict(self.counters),
        }

    def explain(self) -> str:
        lines = [("通过" if self.allowed else "拒绝") + f"（{self.code}）"]
        lines.extend("  - " + r for r in self.reasons)
        lines.extend("  - " + str(v) for v in self.violations)
        return "\n".join(lines)


class TransitionGuard:
    def __init__(self, bundle: ConfigBundle, *, state_dir: Path | None = None):
        self.bundle = bundle
        self.sm = StateMachine(bundle)
        self.artifacts = ArtifactValidator(bundle)
        state_dir = state_dir or bundle.path_for("state_dir", ".workflow/state")
        self.approvals = ApprovalStore(state_dir)

    def check(
        self,
        *,
        task_id: str,
        task_type: str,
        from_state: str,
        to_state: str,
        task_dir: Path,
        counters: dict[str, int] | None = None,
    ) -> GuardResult:
        counters = dict(counters or {})
        structural = self.sm.check(from_state, to_state, task_type=task_type, counters=counters)
        if not structural.allowed:
            return GuardResult(False, structural.code, [structural.reason])

        reasons: list[str] = []
        if structural.counter:
            counters[structural.counter] = structural.counter_value
            reasons.append(structural.reason)

        # ARTIFACT-GATE: only the target state is checked. Checking the source too would
        # make a stage requirement a precondition of that same stage.
        checked: list[str] = []
        violations: list[Violation] = []
        for state in (to_state,):
            if not self.artifacts.required_for(state):
                continue
            found = self.artifacts.validate(task_dir, state)
            if found:
                checked.append(state)
                violations.extend(found)
        if violations:
            scope = "、".join(dict.fromkeys(checked))
            return GuardResult(
                False,
                "artifact_missing",
                reasons + [f"进入 {to_state} 所需的产物不齐"],
                violations=violations,
            )

        # 离开审批态必须已获批准
        if from_state in APPROVAL_STATES and self.approvals.is_pending(task_id):
            return GuardResult(False, "approval_pending", reasons + ["审批仍在等待中，不能继续"])

        return GuardResult(True, "ok", reasons or ["流转合法且产物齐备"], counters=counters)
