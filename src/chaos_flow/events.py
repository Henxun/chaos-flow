"""Workflow Event Log —— 追加写 JSONL，可回放、可统计。"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .util import append_jsonl, event_id, now_iso, read_jsonl


class EventLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def append(
        self,
        event_type: str,
        *,
        task_id: str,
        agent: str | None = None,
        stage: str | None = None,
        artifact: str | None = None,
        risk_level: str | None = None,
        result: str = "success",
        details: dict[str, Any] | None = None,
    ) -> dict:
        record = {
            "event_id": event_id(),
            "task_id": task_id,
            "timestamp": now_iso(),
            "agent": agent,
            "event_type": event_type,
            "stage": stage,
            "artifact": artifact,
            "risk_level": risk_level,
            "result": result,
            "details": details or {},
        }
        append_jsonl(self.path, record)
        return record

    def read(self, task_id: str | None = None) -> list[dict]:
        records = read_jsonl(self.path)
        if task_id:
            records = [r for r in records if r.get("task_id") == task_id]
        return records

    def stats(self) -> dict[str, Any]:
        records = self.read()
        by_type = Counter(r.get("event_type") for r in records)
        by_result = Counter(r.get("result") for r in records)
        return {
            "total": len(records),
            "event_types": dict(by_type),
            "results": dict(by_result),
            "tasks": len({r.get("task_id") for r in records}),
        }
