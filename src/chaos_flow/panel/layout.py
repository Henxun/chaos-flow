"""状态机流程图布局：14 态固定坐标表 + 未知状态网格兜底。

坐标是 SVG viewBox "0 0 980 900" 的节点中心。分层（主流程自上而下）：
L0 CREATED / L1 ANALYZING / L2 DESIGNING+BLOCKED / L3 TEST_PLANNING+NEEDS_REDESIGN /
L4 TDD / L5 IMPLEMENTING+WAITING_APPROVAL / L6 REVIEWING / L7 VERIFYING /
L8 COMPLETED；FAILED、CANCELLED 侧挂在右下。
"""

from __future__ import annotations

FLOW_LAYOUT: dict[str, tuple[int, int]] = {
    "CREATED": (170, 70),
    "ANALYZING": (170, 170),
    "DESIGNING": (170, 270),
    "BLOCKED": (530, 270),
    "TEST_PLANNING": (170, 370),
    "NEEDS_REDESIGN": (530, 370),
    "TDD": (170, 470),
    "IMPLEMENTING": (170, 570),
    "WAITING_APPROVAL": (530, 570),
    "REVIEWING": (170, 670),
    "VERIFYING": (170, 770),
    "COMPLETED": (170, 870),
    "FAILED": (790, 770),
    "CANCELLED": (790, 870),
}

LAYER_INDEX: dict[str, int] = {
    "CREATED": 0,
    "ANALYZING": 1,
    "DESIGNING": 2,
    "BLOCKED": 2,
    "TEST_PLANNING": 3,
    "NEEDS_REDESIGN": 3,
    "TDD": 4,
    "IMPLEMENTING": 5,
    "WAITING_APPROVAL": 5,
    "REVIEWING": 6,
    "VERIFYING": 7,
    "COMPLETED": 8,
    "FAILED": 8,
    "CANCELLED": 8,
}

ABNORMAL_STATES = frozenset({"WAITING_APPROVAL", "NEEDS_REDESIGN", "BLOCKED"})
TERMINAL_STATES = frozenset({"COMPLETED", "CANCELLED", "FAILED"})


def node_kind(state: str) -> str:
    if state in TERMINAL_STATES:
        return "terminal"
    if state in ABNORMAL_STATES:
        return "abnormal"
    return "normal"


def autosuggest_layout(
    states: list[str], transitions: dict[str, list[str]], *, base: dict[str, tuple[int, int]] | None = None
) -> dict[str, tuple[int, int]]:
    """未知状态兜底：保持既有坐标不变，未知状态按出现顺序追加到右侧网格。"""
    known = dict(FLOW_LAYOUT if base is None else base)
    unknown = [s for s in states if s not in known]
    for i, state in enumerate(unknown):
        col, row = divmod(i, 4)
        known[state] = (790 + col * 220, 70 + row * 100)
    return known


def resolve_layout(states: list[str], transitions: dict[str, list[str]]) -> dict[str, tuple[int, int]]:
    if all(s in FLOW_LAYOUT for s in states):
        return dict(FLOW_LAYOUT)
    return autosuggest_layout(states, transitions)
