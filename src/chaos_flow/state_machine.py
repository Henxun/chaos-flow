"""任务状态机 —— 只负责"图"和"次数预算"，不做 IO。

设计原则：状态流转必须由代码判定，Agent 不能靠改 task.yaml 宣布阶段通过。
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import ConfigBundle

#: 回退型流转 → (计数字段, 上限字段)
RETRY_EFFECTS = {
    ("REVIEWING", "IMPLEMENTING"): ("review_cycles", "max_review_cycles"),
    ("VERIFYING", "IMPLEMENTING"): ("test_retries", "max_test_retries"),
    ("NEEDS_REDESIGN", "IMPLEMENTING"): ("implementation_retries", "max_implementation_retries"),
}

#: 逃生状态：不参与流程子集，且预算耗尽后仍可进入（用来终止失控循环）
ESCAPE_STATES = {"BLOCKED", "FAILED", "CANCELLED"}

#: 审批态同样不参与流程子集：任何阶段都可挂起
OFF_FLOW_STATES = ESCAPE_STATES | {"WAITING_APPROVAL", "NEEDS_REDESIGN"}


@dataclass
class TransitionCheck:
    allowed: bool
    code: str
    reason: str
    counter: str | None = None
    counter_value: int = 0
    counter_limit: int | None = None


class StateMachine:
    def __init__(self, bundle: ConfigBundle):
        self.bundle = bundle
        self.transitions = bundle.transitions()
        self.states = bundle.states()
        self.initial = str(bundle.workflow.get("initial_state") or "CREATED")
        self.terminal = set(bundle.workflow.get("terminal_states") or [])
        self.limits = bundle.limits()
        self.flows = bundle.flows()

    # -- 图查询 --
    def is_state(self, state: str) -> bool:
        return state in self.transitions

    def is_terminal(self, state: str) -> bool:
        return state in self.terminal

    def next_states(self, state: str) -> list[str]:
        return list(self.transitions.get(state) or [])

    def is_defined(self, from_state: str, to_state: str) -> bool:
        return to_state in (self.transitions.get(from_state) or [])

    # -- 流程子集 --
    def flow_for(self, task_type: str) -> list[str]:
        return list(self.flows.get(task_type) or [])

    def in_flow(self, task_type: str, state: str) -> bool:
        flow = self.flow_for(task_type)
        return True if not flow else state in flow

    def flow_next(self, task_type: str, state: str) -> str | None:
        """按任务类型的阶段子集给出"下一步"，跳过不在子集里的阶段。"""
        flow = self.flow_for(task_type)
        if not flow or state not in flow:
            return None
        idx = flow.index(state)
        return flow[idx + 1] if idx + 1 < len(flow) else None

    # -- 重试预算 --
    def retry_effect(self, from_state: str, to_state: str, counters: dict[str, int]) -> TransitionCheck | None:
        effect = RETRY_EFFECTS.get((from_state, to_state))
        if not effect:
            return None
        if to_state in ESCAPE_STATES or from_state in ESCAPE_STATES:
            return None
        counter, limit_key = effect
        limit = self.limits.get(limit_key)
        used = int(counters.get(counter, 0) or 0)
        projected = used + 1
        if limit is not None and projected > int(limit):
            if to_state in ESCAPE_STATES:
                return TransitionCheck(True, "ok", "预算耗尽但目标是终止态")
            return TransitionCheck(
                allowed=False,
                code="limit_exceeded",
                reason=f"{counter} 已达上限 {limit}（{from_state} → {to_state}）",
                counter=counter,
                counter_value=used,
                counter_limit=int(limit),
            )
        return TransitionCheck(
            allowed=True,
            code="ok",
            reason=f"{counter} {projected}/{limit if limit is not None else '∞'}",
            counter=counter,
            counter_value=projected,
            counter_limit=int(limit) if limit is not None else None,
        )

    def check(self, from_state: str, to_state: str, *, task_type: str, counters: dict[str, int]) -> TransitionCheck:
        if not self.is_state(to_state):
            return TransitionCheck(False, "unknown_state", f"未定义状态 {to_state}")
        if self.is_terminal(from_state) and from_state != "FAILED":
            return TransitionCheck(False, "terminal", f"{from_state} 是终止态，不能再流转")
        if not self.is_defined(from_state, to_state):
            allowed = self.next_states(from_state)
            return TransitionCheck(
                False, "not_defined", f"不允许 {from_state} → {to_state}（允许：{', '.join(allowed) or '无'}）"
            )
        if to_state not in OFF_FLOW_STATES and not self.in_flow(task_type, to_state):
            return TransitionCheck(
                False, "outside_flow", f"{to_state} 不在 {task_type} 的阶段子集里"
            )
        retry = self.retry_effect(from_state, to_state, counters)
        if retry is not None and not retry.allowed:
            return retry
        if retry is not None:
            return retry
        return TransitionCheck(True, "ok", "流转合法")
