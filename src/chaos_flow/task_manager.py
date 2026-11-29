"""Task Manager —— 任务生命周期、产物目录、状态流转与索引。"""

from __future__ import annotations

import builtins
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import ConfigBundle
from .events import EventLog
from .policy.approval_engine import ApprovalDecision, ApprovalStore
from .policy.risk_engine import RiskEngine
from .policy.transition_guard import GuardResult, TransitionGuard
from .schema_check import validate as validate_schema
from .state_machine import StateMachine
from .util import (
    ChaosError,
    format_task_id,
    now_iso,
    read_yaml,
    safe_join,
    write_yaml,
)

TASK_FILE = "task.yaml"


class TransitionRefused(ChaosError):
    def __init__(self, task_id: str, result: GuardResult):
        self.task_id = task_id
        self.result = result
        super().__init__(f"{task_id} 流转被拒绝：\n{result.explain()}")


@dataclass
class Task:
    data: dict[str, Any]
    dir: Path

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def title(self) -> str:
        return str(self.data.get("title") or "")

    @property
    def status(self) -> str:
        return str(self.data.get("status"))

    @status.setter
    def status(self, value: str) -> None:
        self.data["status"] = value

    @property
    def type(self) -> str:
        return str(self.data.get("type") or "feature")

    @property
    def risk(self) -> dict:
        return dict(self.data.get("risk") or {})

    @property
    def execution(self) -> dict:
        return dict(self.data.get("execution") or {})

    def counters(self) -> dict[str, int]:
        ex = self.execution
        return {
            k: int(ex.get(k, 0) or 0)
            for k in ("implementation_retries", "review_cycles", "test_retries")
        }

    def artifact_path(self, name: str) -> Path:
        return self.dir / name


class TaskManager:
    def __init__(self, bundle: ConfigBundle):
        if bundle.root is None:
            raise ChaosError("TaskManager 需要项目根目录（bundle.root）")
        self.bundle = bundle
        self.root = Path(bundle.root)
        self.tasks_dir = bundle.path_for("tasks_dir", ".workflow/tasks")
        self.state_dir = bundle.path_for("state_dir", ".workflow/state")
        self.logs_dir = bundle.path_for("logs_dir", ".workflow/logs")
        self.reports_dir = bundle.path_for("reports_dir", ".workflow/reports")
        self.events = EventLog(self.logs_dir / "events.jsonl")
        self.risk_engine = RiskEngine(bundle)
        self.state_machine = StateMachine(bundle)
        self.guard = TransitionGuard(bundle, state_dir=self.state_dir)
        self.approvals = ApprovalStore(self.state_dir)
        self.routing = bundle.routing

    # ---- 目录 ----
    def ensure_layout(self) -> None:
        for path in (self.tasks_dir, self.state_dir, self.logs_dir, self.reports_dir):
            path.mkdir(parents=True, exist_ok=True)

    # ---- 编号 ----
    def next_task_id(self) -> str:
        numbers: list[int] = []
        if self.tasks_dir.exists():
            for child in self.tasks_dir.iterdir():
                if child.is_dir() and child.name.startswith("TASK-"):
                    try:
                        numbers.append(int(child.name.split("-", 1)[1]))
                    except (IndexError, ValueError):
                        continue
        return format_task_id(max(numbers, default=0) + 1)

    # ---- CRUD ----
    def create(
        self,
        title: str,
        *,
        task_type: str = "feature",
        description: str | None = None,
        tags: list[str] | None = None,
        factors: dict[str, Any] | None = None,
        acceptance_criteria: list[str] | None = None,
        mitigation: list[str] | None = None,
        agent: str = "orchestrator",
        task_id: str | None = None,
    ) -> Task:
        self.ensure_layout()
        if not title.strip():
            raise ChaosError("任务标题不能为空")
        tid = task_id or self.next_task_id()
        if (self.tasks_dir / tid).exists():
            raise ChaosError(f"{tid} 已存在，不能重复创建")
        tag_list = list(dict.fromkeys(tags or []))

        assessment = self.risk_engine.assess(
            factors=factors,
            tags=tag_list,
            reasons=[description or title],
            mitigation=list(mitigation or []),
        )

        created = now_iso()
        data: dict[str, Any] = {
            "id": tid,
            "title": title.strip(),
            "status": self.state_machine.initial,
            "type": task_type,
            "created_at": created,
            "updated_at": created,
            "project": {"id": self.bundle.project_id, "root_path": str(self.root)},
            "request": {
                "description": (description or title).strip(),
                "tags": tag_list,
                "acceptance_criteria": list(acceptance_criteria or []),
            },
            "risk": {
                "level": assessment.level,
                "score": assessment.score,
                "factors": assessment.factors,
                "reasons": assessment.reasons,
                "approval_required": assessment.approval_required,
                "approval": assessment.approval,
                "mitigation": assessment.mitigation,
            },
            "execution": {
                "autonomous": bool(self.bundle.workflow.get("autonomous", True))
                and bool((self.bundle.risk.get("execution") or {}).get(assessment.level, {}).get("autonomous", True)),
                "current_agent": agent,
                "retry_count": 0,
                "implementation_retries": 0,
                "review_cycles": 0,
                "test_retries": 0,
                "agent_depth": 0,
                "history": [],
            },
            "artifacts": {},
            "git": {
                "base_branch": str(self.bundle.workflow.get("default_branch") or "main"),
                "worktree": None,
                "branch": None,
                "auto_commit": False,
                "auto_push": False,
                "auto_merge": False,
            },
            "memory_refs": [],
        }
        task_dir = self.tasks_dir / tid
        task_dir.mkdir(parents=True, exist_ok=False)
        task = Task(data=data, dir=task_dir)
        self.save(task)  # 内含 schema 校验

        self.events.append(
            "task.created",
            task_id=tid,
            agent=agent,
            stage=task.status,
            risk_level=assessment.level,
            details={
                "title": task.title,
                "type": task_type,
                "tags": tag_list,
                "score": assessment.score,
                "approval_required": assessment.approval_required,
            },
        )
        self.events.append(
            "risk.assessed",
            task_id=tid,
            agent="risk-engine",
            stage=task.status,
            risk_level=assessment.level,
            details={"score": assessment.score, "factors": assessment.factors, "reasons": assessment.reasons},
        )
        if assessment.approval_required:
            decision = ApprovalDecision(
                required=True,
                reason=str(assessment.approval.get("reason") or "需要人工审批"),
                kind=str(assessment.approval.get("kind") or "level"),
                conditions=list(assessment.approval.get("conditions") or []),
            )
            self.approvals.request(tid, decision, risk_level=assessment.level, stage=task.status)
            self.events.append(
                "approval.requested",
                task_id=tid,
                agent="risk-engine",
                stage=task.status,
                risk_level=assessment.level,
                details={"reason": decision.reason, "kind": decision.kind},
            )
        self.sync_index()
        return task

    def load(self, task_id: str) -> Task:
        task_dir = safe_join(self.tasks_dir, task_id)
        path = task_dir / TASK_FILE
        if not path.exists():
            raise ChaosError(f"任务 {task_id} 不存在（{path}）")
        data = read_yaml(path) or {}
        return Task(data=data, dir=task_dir)

    def save(self, task: Task) -> None:
        task.data["updated_at"] = now_iso()
        errors = validate_schema(task.data, "task", label=task.id)
        if errors:
            raise ChaosError("task.yaml 不符合 schema：\n" + "\n".join("  - " + e for e in errors))
        write_yaml(task.dir / TASK_FILE, task.data)

    def list(self, *, status: str | None = None) -> list[Task]:
        if not self.tasks_dir.exists():
            return []
        out: list[Task] = []
        for child in sorted(self.tasks_dir.iterdir()):
            if not child.is_dir() or not (child / TASK_FILE).exists():
                continue
            data = read_yaml(child / TASK_FILE) or {}
            task = Task(data=data, dir=child)
            if status and task.status != status:
                continue
            out.append(task)
        return out

    # ---- 流转 ----
    def transition(
        self,
        task_id: str,
        to_state: str,
        *,
        agent: str | None = None,
        reason: str | None = None,
    ) -> tuple[Task, GuardResult]:
        task = self.load(task_id)
        from_state = task.status
        counters = task.counters()
        result = self.guard.check(
            task_id=task_id,
            task_type=task.type,
            from_state=from_state,
            to_state=to_state,
            task_dir=task.dir,
            counters=counters,
        )
        if not result.allowed:
            self.events.append(
                "gate.failed" if result.code == "artifact_missing" else "workflow.error",
                task_id=task_id,
                agent=agent or task.execution.get("current_agent"),
                stage=from_state,
                result="failure",
                details={"attempted": to_state, "code": result.code, "reasons": result.reasons,
                         "violations": [v.to_dict() for v in result.violations]},
            )
            raise TransitionRefused(task_id, result)

        stage_owner = ((self.routing.get("stages") or {}).get(to_state) or {}).get("owner")
        task.data["status"] = to_state
        execution = task.data["execution"]
        execution["history"].append(
            {
                "from": from_state,
                "to": to_state,
                "at": now_iso(),
                # 归属记"完成这次流转的 agent"：显式传入优先，否则取来源阶段的 owner
                "agent": agent or execution.get("current_agent") or stage_owner,
                "reason": reason or "阶段推进",
            }
        )
        execution["current_agent"] = agent or stage_owner or execution.get("current_agent")
        execution["retry_count"] = int(execution.get("retry_count", 0) or 0) + (0 if result.counters == counters else 0)
        for key, value in result.counters.items():
            execution[key] = value
        self.save(task)

        self.events.append(
            "task.transitioned",
            task_id=task_id,
            agent=execution.get("current_agent"),
            stage=to_state,
            risk_level=task.risk.get("level"),
            details={"from": from_state, "to": to_state, "reason": reason, "counters": result.counters},
        )
        if to_state == "COMPLETED":
            self.events.append(
                "task.completed",
                task_id=task_id,
                agent=execution.get("current_agent"),
                stage=to_state,
                risk_level=task.risk.get("level"),
                details={"history_len": len(execution["history"])},
            )
        self.sync_index()
        return task, result

    # ---- 审批 ----
    def request_approval(self, task_id: str, *, operation: str | None = None, reason: str | None = None) -> dict:
        from .policy.approval_engine import ApprovalEngine

        task = self.load(task_id)
        engine = ApprovalEngine(self.bundle)
        decision = engine.decide(
            self.risk_engine.assess(
                factors=task.risk.get("factors"),
                tags=task.data["request"].get("tags") or [],
                reasons=[reason] if reason else None,
            ),
            operation=operation,
        )
        if not decision.required:
            raise ChaosError(f"{task_id} 当前不需要审批：{decision.reason}")
        record = self.approvals.request(task_id, decision, risk_level=task.risk.get("level", "R2"), stage=task.status)
        self.events.append(
            "approval.requested",
            task_id=task_id,
            agent=task.execution.get("current_agent"),
            stage=task.status,
            risk_level=record["risk_level"],
            details={"reason": decision.reason, "operation": operation},
        )
        return record

    def decide_approval(self, task_id: str, status: str, *, by: str = "user", note: str | None = None) -> dict:
        record = self.approvals.decide(task_id, status, by=by, note=note)
        self.events.append(
            "approval.granted" if status == "GRANTED" else "approval.rejected",
            task_id=task_id,
            agent=by,
            stage=record.get("stage"),
            risk_level=record.get("risk_level"),
            details={"note": note, "reason": record.get("reason")},
        )
        return record

    # ---- 索引 ----
    def sync_index(self) -> Path:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        db_path = self.state_dir / "tasks.db"
        rows = []
        for task in self.list():
            rows.append(
                (
                    task.id,
                    task.title,
                    task.status,
                    task.type,
                    str(task.risk.get("level") or ""),
                    float(task.risk.get("score") or 0.0),
                    str(task.data.get("created_at") or ""),
                    str(task.data.get("updated_at") or ""),
                    self.bundle.project_id,
                    str(task.dir),
                )
            )
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    type TEXT NOT NULL,
                    risk_level TEXT,
                    risk_score REAL,
                    created_at TEXT,
                    updated_at TEXT,
                    project_id TEXT,
                    dir TEXT
                )
                """
            )
            conn.execute("DELETE FROM tasks")
            conn.executemany(
                "INSERT INTO tasks (id,title,status,type,risk_level,risk_score,created_at,updated_at,project_id,dir)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
        return db_path

    def summary(self, task: Task) -> dict[str, Any]:
        return {
            "id": task.id,
            "title": task.title,
            "status": task.status,
            "type": task.type,
            "risk": task.risk,
            "execution": task.execution,
            "next": self.next_actions(task),
            "artifacts": sorted(p.name for p in task.dir.glob("*.md")),
            "dir": str(task.dir),
        }

    def _missing_artifacts(self, task: Task, state: str) -> builtins.list[str]:
        return [
            name
            for name in self.guard.artifacts.required_for(state)
            if not (task.dir / name).exists() or name in {v.artifact for v in self.guard.artifacts.validate(task.dir, state)}
        ]

    def next_actions(self, task: Task) -> builtins.list[str]:
        flow_next = self.state_machine.flow_next(task.type, task.status)
        actions: list[str] = []
        if self.state_machine.is_terminal(task.status):
            return ["任务已结束"]
        if task.status == "WAITING_APPROVAL":
            record = self.approvals.load(task.id)
            if record and record.get("status") == "PENDING":
                actions.append(f"等待人工审批：{record.get('reason')}")
                actions.append(f"批准：chaos approve {task.id} --grant")
                actions.append(f"驳回：chaos approve {task.id} --reject --note '<理由>'")
            else:
                actions.append("审批已结束，继续推进：chaos next")
            return actions
        if flow_next:
            # 进入 flow_next 需要 flow_next 的产物齐备；最小提示直接说缺哪些
            missing_next = self._missing_artifacts(task, flow_next)
            if missing_next:
                actions.append(f"进入 {flow_next} 前需产出：{', '.join(missing_next)}")
            actions.append(f"推进到 {flow_next}：chaos transition {task.id} {flow_next}")
        else:
            allowed = self.state_machine.next_states(task.status)
            if allowed:
                actions.append(f"可选流转：{', '.join(allowed)}")
        if task.risk.get("approval_required") and not self.approvals.is_granted(task.id):
            actions.append("该任务被判定需要人工审批，进入审批状态前不会自动推进")
        return actions
