"""面板聚合层：summary / flow / timeline 三视图的唯一业务口径。

口径与 docs/panel-architecture.md §4.1 对齐：
- 全局 = 各任务聚合结果之和（拒绝计数相加、分布相加、停留相加），无第二套口径。
- A 形状拒绝边：事件级 stage → details.attempted（stage 取事件级，不看 details）。
- B 形状：details.gate → workflow.gates[gate].after 得节点，边未知（to=None）。
- 阶段停留：进入 = 上一次 to==S 的 transition 时间（首次用 created_at）；离开 =
  下一次 from==S 的 transition；多次进入分段求和；终态用 updated_at 收口；
  同秒连续流转记 0；gate.failed 不改变停留。
- 时间线优先 events 源（data_source="events"），无 transition 事件降级 history。
- 未知 event_type → kind="other" 不报错；risk_level=None 单计 "null" 桶。
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..util import now_iso, parse_iso
from .layout import LAYER_INDEX, node_kind, resolve_layout
from .source import PanelSource

_KIND_MAP = {
    "task.created": "created",
    "risk.assessed": "risk_assessed",
    "task.transitioned": "transition",
    "gate.failed": "gate_failed",
    "gate.passed": "gate_passed",
    "task.completed": "completed",
}

#: stay segments 里每个状态的字段：total_seconds / entries / parts_seconds
_StayTable = dict[str, dict[str, Any]]


def _int_seconds(delta: float) -> int:
    return int(round(delta))


class Aggregator:
    def __init__(self, source: PanelSource, workflow: dict[str, Any]):
        self.source = source
        self.workflow = workflow
        self.states = [str(s) for s in (workflow.get("states") or [])]
        self.transitions = {
            str(k): [str(t) for t in (v or [])] for k, v in (workflow.get("transitions") or {}).items()
        }
        self.flows = {str(k): [str(s) for s in (v or [])] for k, v in (workflow.get("flows") or {}).items()}
        self.gates = {str(k): dict(v or {}) for k, v in (workflow.get("gates") or {}).items()}
        self.gates_after = {name: str(g.get("after")) for name, g in self.gates.items()}
        self.terminal_states = {str(s) for s in (workflow.get("terminal_states") or [])}

    # ---------------------------------------------------------------- 基础
    def meta(self) -> dict[str, Any]:
        return {
            "source": self.source.label,
            "tasks": self.source.task_ids(),
            "skipped_tasks": self.source.skipped_tasks(),  # 坏 task.yaml 的任务：跳过不静默
            "generated_at": now_iso(),
            "data_timezone": "UTC",
        }

    def flow(self) -> dict[str, Any]:
        layout = resolve_layout(self.states, self.transitions)
        per_task = self._per_task_stats()
        # 口径契约（设计 §4.1）：全局 = 各任务之和。分类基于各任务的 cls 合并，
        # 孤儿事件（引用不存在任务目录）不属于任何任务，不计入全局。
        cls = self._merge_cls([st["cls"] for st in per_task.values()])
        visited_by: dict[str, list[str]] = {}
        for st in per_task.values():
            for state in st["visited"]:
                visited_by.setdefault(state, []).append(st["task_id"])
        nodes = [
            {
                "id": s,
                "x": layout[s][0],
                "y": layout[s][1],
                "layer": LAYER_INDEX.get(s, 99),
                "kind": node_kind(s),
                "entered_by": visited_by.get(s, []),
            }
            for s in self.states
        ]
        edges: list[dict[str, Any]] = []
        for frm, targets in self.transitions.items():
            for to in targets:
                n = cls["reject_a"].get((frm, to), 0)
                edges.append(
                    {
                        "from": frm,
                        "to": to,
                        "reject_count": n,
                        "reject_kind": "artifact" if n else None,
                        "event_ids": cls["reject_a_ids"].get((frm, to), []),
                    }
                )
        node_rejections = [
            {
                "state": state,
                "gate": gate,
                "kind": "check",
                "count": n,
                "event_ids": cls["reject_b_ids"][(state, gate)],
            }
            for (state, gate), n in cls["reject_b"].items()
        ]
        return {"nodes": nodes, "edges": edges, "node_rejections": node_rejections, "gates_after": self.gates_after}

    def summary(self) -> dict[str, Any]:
        per_task = self._per_task_stats()
        # 口径契约（设计 §4.1）：全局 = 各任务之和，不存在第二套全局口径。
        cls = self._merge_cls([st["cls"] for st in per_task.values()])
        events_total = sum(int(st["events_count"]) for st in per_task.values())
        per_stage_total: Counter = Counter()
        task_levels: Counter = Counter()
        backward_total: Counter = Counter()
        for st in per_task.values():
            for state, seg in st["stay"].items():
                per_stage_total[state] += seg["total_seconds"]
            for lvl in st["task_levels"]:
                task_levels[lvl] += 1
            backward_total.update(st["backward"])
        rework = {
            "review_cycles": sum(int(st["review_cycles"]) for st in per_task.values()),
            "implementation_retries": sum(int(st["implementation_retries"]) for st in per_task.values()),
            "test_retries": sum(int(st["test_retries"]) for st in per_task.values()),
            "backward_transitions": [
                {"from": frm, "to": to, "count": n} for (frm, to), n in sorted(backward_total.items())
            ],
        }
        return {
            "meta": self.meta(),
            "totals": {
                "events": events_total,
                "tasks": len(per_task),
                "gate_passed": cls["gate_passed"],
                "gate_failed": cls["gate_failed"],
                "risk_null_events": cls["risk_events"].get("null", 0),
            },
            "stage_rejections": dict(cls["stage_rejections"]),
            "rejection_reasons": {
                "codes": dict(cls["codes"]),
                "violation_kinds": dict(cls["violation_kinds"]),
                "failed_checks": dict(cls["failed_checks"]),
            },
            "risk_distribution": {
                "task_levels": dict(task_levels),
                "event_levels": dict(cls["risk_events"]),
            },
            "stage_stay": {
                "per_task": {tid: {s: seg["total_seconds"] for s, seg in st["stay"].items()} for tid, st in per_task.items()},
                "per_stage_total": dict(per_stage_total),
            },
            "rework": rework,
            "rejection_edges": self._rejection_edges(cls),
            "tasks": [st["card"] for st in per_task.values()],
        }

    def timeline(self, task_id: str) -> dict[str, Any] | None:
        task = self.source.task(task_id)
        if task is None:
            return None
        events = self.source.events(task_id)
        has_transition = any(e.get("event_type") == "task.transitioned" for e in events)
        history = (task.get("execution") or {}).get("history") or []
        data_source = "events" if has_transition else ("history" if history else "events")
        steps = self._steps(task, events, data_source)
        stay = self._stay_table(task, steps)
        st = self._task_stats(task_id, task, events, steps, stay)

        lanes: list[dict[str, Any]] = []
        seen_agents: set[str] = set()
        has_gate_lane = False
        for e in events:
            agent = e.get("agent")
            if agent is None:
                has_gate_lane = True
            elif agent not in seen_agents:
                seen_agents.add(agent)
                lanes.append({"agent": agent})
        if has_gate_lane:
            lanes.append({"agent": None, "label": "门禁"})

        points: list[dict[str, Any]] = []
        if data_source == "history":
            # 降级：无 events 文件，points 从 task.yaml history 生成（仅 transition）。
            for i, (frm, to, ts) in enumerate(steps):
                match: Any = next(
                    (h for h in history if str(h.get("from")) == frm and str(h.get("to")) == to and str(h.get("at")) == ts),
                    {},
                )
                points.append(
                    {
                        "event_id": f"history-{i + 1}",
                        "ts": ts,
                        "kind": "transition",
                        "agent": match.get("agent"),
                        "from": frm,
                        "to": to,
                        "reason": match.get("reason"),
                    }
                )
        else:
            for e in events:
                points.append(self._point(e))
        # 按首次进入顺序排列（dict 保序），供前端停留带状图按时间序直绘
        segments = [
            {"state": state, "total_seconds": seg["total_seconds"], "entries": seg["entries"], "parts_seconds": seg["parts_seconds"]}
            for state, seg in stay.items()
        ]
        status = str(task.get("status") or "")
        return {
            "task": st["card"],
            "data_source": data_source,
            "report_markdown": self.source.report_markdown(task_id),
            "lanes": lanes,
            "points": points,
            "stay": {"segments": segments, "total_seconds": sum(seg["total_seconds"] for seg in stay.values())},
            "created_at": task.get("created_at"),
            "completed_at": task.get("updated_at") if status in self.terminal_states else None,
        }

    # ---------------------------------------------------------------- 内部
    @staticmethod
    def _merge_cls(parts: list[dict[str, Any]]) -> dict[str, Any]:
        """合并多个任务的分类结果：全局口径 = 各任务之和（设计 §4.1）。"""
        merged: dict[str, Any] = {
            "reject_a": {},
            "reject_a_ids": {},
            "reject_b": {},
            "reject_b_ids": {},
            "codes": {},
            "violation_kinds": {},
            "failed_checks": {},
            "stage_rejections": {},
            "risk_events": {},
            "gate_passed": 0,
            "gate_failed": 0,
        }
        for cls in parts:
            for key, n in cls["reject_a"].items():
                merged["reject_a"][key] = merged["reject_a"].get(key, 0) + n
            for key, ids in cls["reject_a_ids"].items():
                merged["reject_a_ids"].setdefault(key, []).extend(ids)
            for key, n in cls["reject_b"].items():
                merged["reject_b"][key] = merged["reject_b"].get(key, 0) + n
            for key, ids in cls["reject_b_ids"].items():
                merged["reject_b_ids"].setdefault(key, []).extend(ids)
            for field in ("codes", "violation_kinds", "failed_checks", "stage_rejections", "risk_events"):
                for key, n in cls[field].items():
                    merged[field][key] = merged[field].get(key, 0) + n
            merged["gate_passed"] += cls["gate_passed"]
            merged["gate_failed"] += cls["gate_failed"]
        return merged

    def _steps(self, task: dict, events: list[dict], data_source: str) -> list[tuple[str, str, str]]:
        if data_source == "events":
            ordered = sorted(
                (e for e in events if e.get("event_type") == "task.transitioned"),
                key=lambda e: str(e.get("timestamp")),
            )
            raw = [
                (str((e.get("details") or {}).get("from")), str((e.get("details") or {}).get("to")), str(e.get("timestamp")))
                for e in ordered
            ]
        else:
            raw = [
                (str(h.get("from")), str(h.get("to")), str(h.get("at")))
                for h in (task.get("execution") or {}).get("history") or []
            ]
        # 缺/坏时间戳的流转不参与停留计算（JSONL 被截断或手改的降级路径），
        # 避免单个坏事件让 summary/timeline 全 500。
        out: list[tuple[str, str, str]] = []
        for frm, to, ts in raw:
            try:
                parse_iso(ts)
            except (ValueError, TypeError):
                continue
            out.append((frm, to, ts))
        return out

    def _stay_table(self, task: dict, steps: list[tuple[str, str, str]]) -> _StayTable:
        segs: dict[str, list[tuple[Any, Any]]] = {}

        def enter(state: str, t: Any) -> None:
            segs.setdefault(state, []).append((t, None))

        def leave(state: str, t: Any) -> None:
            for i in range(len(segs.get(state, [])) - 1, -1, -1):
                if segs[state][i][1] is None:
                    segs[state][i] = (segs[state][i][0], t)
                    return

        created_at = task.get("created_at")
        created_t: Any = None
        if created_at:
            try:
                created_t = parse_iso(str(created_at))
            except ValueError:
                created_t = None
        if steps and created_t is not None:
            enter(steps[0][0], created_t)
        for frm, to, ts in steps:
            t = parse_iso(ts)
            leave(frm, t)
            enter(to, t)
        updated_at = task.get("updated_at")
        end: Any = None
        if updated_at:
            try:
                end = parse_iso(str(updated_at))
            except ValueError:
                end = None
        if end is not None:
            for state, lst in segs.items():
                for i, (s, e_) in enumerate(lst):
                    if e_ is None and state in self.terminal_states:
                        lst[i] = (s, end)
        table: _StayTable = {}
        for state, lst in segs.items():
            parts = [_int_seconds((e_ - s).total_seconds()) for s, e_ in lst if e_ is not None]
            table[state] = {
                "total_seconds": sum(parts),
                "entries": len(lst),
                "parts_seconds": parts,
            }
        return table

    def _classify(self, events: list[dict]) -> dict[str, Any]:
        """对一组事件做门禁/风险/拒绝分类（全局与单任务共用同一函数）。"""
        reject_a: dict[tuple[str, str], int] = {}
        reject_a_ids: dict[tuple[str, str], list[str]] = {}
        reject_b: dict[tuple[str, str], int] = {}
        reject_b_ids: dict[tuple[str, str], list[str]] = {}
        codes: Counter = Counter()
        violation_kinds: Counter = Counter()
        failed_checks: Counter = Counter()
        stage_rejections: Counter = Counter()
        risk_events: Counter = Counter()
        gate_passed = 0
        gate_failed = 0
        for e in events:
            et = e.get("event_type")
            if et == "gate.failed":
                gate_failed += 1
                stage = str(e.get("stage"))
                d = e.get("details") or {}
                if d.get("attempted"):
                    key = (stage, str(d["attempted"]))
                    reject_a[key] = reject_a.get(key, 0) + 1
                    reject_a_ids.setdefault(key, []).append(str(e.get("event_id")))
                    codes[str(d.get("code"))] += 1
                    for v in d.get("violations") or []:
                        violation_kinds[str(v.get("kind"))] += 1
                elif d.get("gate"):
                    state = self.gates_after.get(str(d["gate"]), stage)
                    key = (state, str(d["gate"]))
                    reject_b[key] = reject_b.get(key, 0) + 1
                    reject_b_ids.setdefault(key, []).append(str(e.get("event_id")))
                    for c in d.get("checks") or []:
                        if not c.get("passed"):
                            failed_checks[str(c.get("name"))] += 1
                stage_rejections[stage] += 1
            elif et == "gate.passed":
                gate_passed += 1
            rl = e.get("risk_level")
            risk_events[str(rl) if rl else "null"] += 1
        return {
            "reject_a": reject_a,
            "reject_a_ids": reject_a_ids,
            "reject_b": reject_b,
            "reject_b_ids": reject_b_ids,
            "codes": codes,
            "violation_kinds": violation_kinds,
            "failed_checks": failed_checks,
            "stage_rejections": stage_rejections,
            "risk_events": risk_events,
            "gate_passed": gate_passed,
            "gate_failed": gate_failed,
        }

    def _rejection_edges(self, cls: dict[str, Any]) -> list[dict[str, Any]]:
        edges: list[dict[str, Any]] = [
            {
                "from": frm,
                "to": to,
                "kind": "artifact",
                "count": n,
                "event_ids": cls["reject_a_ids"][(frm, to)],
            }
            for (frm, to), n in cls["reject_a"].items()
        ]
        edges += [
            {
                "from": state,
                "to": None,
                "kind": "check",
                "gate": gate,
                "count": n,
                "event_ids": cls["reject_b_ids"][(state, gate)],
            }
            for (state, gate), n in cls["reject_b"].items()
        ]
        return edges

    def _per_task_stats(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for task_id in self.source.task_ids():
            task = self.source.task(task_id)
            if task is None:
                continue
            events = self.source.events(task_id)
            has_transition = any(e.get("event_type") == "task.transitioned" for e in events)
            data_source = "events" if has_transition else "history"
            steps = self._steps(task, events, data_source)
            stay = self._stay_table(task, steps)
            out[task_id] = self._task_stats(task_id, task, events, steps, stay)
        return out

    def _task_stats(
        self, task_id: str, task: dict, events: list[dict], steps: list[tuple[str, str, str]], stay: _StayTable
    ) -> dict[str, Any]:
        cls = self._classify(events)
        flow_seq = self.flows.get(str(task.get("type"))) or []
        backward: Counter = Counter()
        for frm, to, _ts in steps:
            if frm in flow_seq and to in flow_seq and flow_seq.index(to) < flow_seq.index(frm):
                backward[(frm, to)] += 1
        visited = {frm for frm, _to, _ts in steps} | {to for _frm, to, _ts in steps}
        risk = task.get("risk") or {}
        req = task.get("request") or {}
        ex = task.get("execution") or {}
        card = {
            "id": str(task.get("id") or task_id),
            "title": str(task.get("title") or ""),
            "status": str(task.get("status") or ""),
            "type": str(task.get("type") or ""),
            "risk_level": risk.get("level"),
            "risk_score": risk.get("score"),
            "tags": [str(t) for t in (req.get("tags") or [])],
            "risk_factors": dict(risk.get("factors") or {}),
            "risk_reasons": [str(r) for r in (risk.get("reasons") or [])],
            "acceptance_criteria_count": len(req.get("acceptance_criteria") or []),
            "approval_required": bool(risk.get("approval_required")),
            "autonomous": bool(ex.get("autonomous")),
            "current_agent": ex.get("current_agent"),
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
            "gate_passed": cls["gate_passed"],
            "gate_failed": cls["gate_failed"],
            "has_backward_transition": bool(backward),
            "stages_visited": len(visited),
        }
        return {
            "task_id": task_id,
            "card": card,
            "stay": stay,
            "visited": sorted(visited),
            "backward": backward,
            "events_count": len(events),
            "review_cycles": int(ex.get("review_cycles") or 0),
            "implementation_retries": int(ex.get("implementation_retries") or 0),
            "test_retries": int(ex.get("test_retries") or 0),
            "task_levels": {str(risk.get("level"))} if risk.get("level") else set(),
            "cls": cls,
        }

    def _point(self, e: dict) -> dict[str, Any]:
        et = str(e.get("event_type"))
        kind = _KIND_MAP.get(et, "other")
        d = e.get("details") or {}
        p: dict[str, Any] = {
            "event_id": str(e.get("event_id")),
            "ts": e.get("timestamp"),
            "kind": kind,
            "agent": e.get("agent"),
        }
        if kind == "created":
            p["stage"] = e.get("stage")
            p["risk_level"] = e.get("risk_level")
        elif kind == "risk_assessed":
            p["details"] = d
        elif kind == "transition":
            p["from"] = d.get("from")
            p["to"] = d.get("to")
            p["reason"] = d.get("reason")
        elif kind == "gate_failed":
            if d.get("attempted"):
                p["from"] = e.get("stage")
                p["to"] = d.get("attempted")
                p["edge_kind"] = "artifact"
                p["code"] = d.get("code")
                p["reasons"] = [str(r) for r in (d.get("reasons") or [])]
                p["violations"] = list(d.get("violations") or [])
            else:
                p["state"] = self.gates_after.get(str(d.get("gate")), e.get("stage"))
                p["gate"] = d.get("gate")
                p["edge_kind"] = "check"
                p["checks"] = list(d.get("checks") or [])
        elif kind == "gate_passed":
            p["gate"] = d.get("gate")
            p["stage"] = e.get("stage")
        elif kind == "completed":
            p["history_len"] = d.get("history_len")
        else:
            p["event_type"] = et
        return p
