"""Memory MCP Server —— stdio 上的 JSON-RPC 2.0（MCP 传输格式：每行一条 JSON）。

暴露 memory.* 工具，供 Codex / Claude Code / 自研 Agent 共用同一份项目记忆。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import load_bundle
from ..util import ChaosError
from .curator import MemoryCurator
from .db import MemoryDB
from .embeddings import build_provider
from .search import MemorySearch

PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory.search",
        "description": "混合检索项目记忆（语义+关键词+重要度+可信度+时新性）。默认不返回已失效/已取代的记忆。",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "project_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "types": {"type": "array", "items": {"type": "string"}},
                "include_superseded": {"type": "boolean"},
                "agent": {"type": "string"},
                "with_content": {"type": "boolean"},
            },
        },
    },
    {
        "name": "memory.get",
        "description": "读取一条记忆的完整内容、标签、关系与反馈。",
        "inputSchema": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}},
    },
    {
        "name": "memory.create",
        "description": "新增候选记忆（默认 PROPOSED，需证据核对才升 VERIFIED）。仅 Memory Curator 可用。",
        "inputSchema": {
            "type": "object",
            "required": ["type", "title", "content"],
            "properties": {
                "project_id": {"type": "string"},
                "type": {
                    "type": "string",
                    "enum": ["Architecture", "Decision", "Convention", "Bug", "Solution", "Constraint", "Lesson", "Environment"],
                },
                "title": {"type": "string"},
                "content": {"type": "string"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "importance": {"type": "integer", "minimum": 1, "maximum": 5},
                "source_task_id": {"type": "string"},
                "source_file": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "agent": {"type": "string"},
            },
        },
    },
    {
        "name": "memory.update",
        "description": "更新记忆字段或状态。仅 Memory Curator 可用。",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "title": {"type": "string"},
                "content": {"type": "string"},
                "status": {"type": "string", "enum": ["PROPOSED", "VERIFIED", "SUPERSEDED", "INVALID"]},
                "confidence": {"type": "number"},
                "importance": {"type": "integer"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "note": {"type": "string"},
                "agent": {"type": "string"},
            },
        },
    },
    {
        "name": "memory.supersede",
        "description": "把旧记忆标记为被新记忆取代（保留历史，不删除）。仅 Memory Curator 可用。",
        "inputSchema": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "by_id": {"type": "string"},
                "reason": {"type": "string"},
                "agent": {"type": "string"},
            },
        },
    },
    {
        "name": "memory.feedback",
        "description": "记录人工复核意见（纠错、确认、失效原因）。",
        "inputSchema": {
            "type": "object",
            "required": ["memory_id", "action"],
            "properties": {
                "memory_id": {"type": "string"},
                "action": {"type": "string"},
                "reason": {"type": "string"},
                "agent": {"type": "string"},
            },
        },
    },
    {
        "name": "memory.list",
        "description": "按项目/类型/状态列出记忆（不含检索排序）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "type": {"type": "string"},
                "status": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
                "agent": {"type": "string"},
            }
        },
    },
    {
        "name": "memory.export",
        "description": "把项目记忆导出为 Markdown（文档是事实来源，数据库只是索引）。",
        "inputSchema": {
            "type": "object",
            "properties": {"project_id": {"type": "string"}, "out_dir": {"type": "string"}, "agent": {"type": "string"}}
        },
    },
    {
        "name": "memory.stats",
        "description": "记忆质量与检索统计。",
        "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}},
    },
]


class MemoryService:
    def __init__(self, project_root: Path | None = None):
        self.root = Path(project_root or os.environ.get("CHAOS_FLOW_PROJECT_ROOT") or Path.cwd()).resolve()
        self.bundle = load_bundle(self.root)
        mem_cfg = self.bundle.memory
        storage = mem_cfg.get("storage") or {}
        db_rel = str(storage.get("db_path") or ".workflow/state/memory.db")
        db_path = Path(db_rel) if Path(db_rel).is_absolute() else self.root / db_rel
        self.db = MemoryDB(db_path)
        self.project_id = os.environ.get("CHAOS_FLOW_PROJECT_ID") or self.bundle.project_id
        self.db.upsert_project(self.project_id, self.bundle.project_name, str(self.root))
        self.provider = build_provider(mem_cfg.get("embedding") or {})
        self.search_engine = MemorySearch(self.db, mem_cfg.get("search") or {}, self.provider)
        self.curator = MemoryCurator(self.db, mem_cfg.get("curation") or {}, self.provider)
        self.permissions = mem_cfg.get("permissions") or {}
        self.export_dir = Path(storage.get("export_dir") or ".workflow/memory-export")
        if not self.export_dir.is_absolute():
            self.export_dir = self.root / self.export_dir

    # ---- 权限 ----
    def _check(self, agent: str | None, capability: str) -> None:
        if not agent:
            return
        rule = self.permissions.get(agent)
        if rule is None:
            return
        if not rule.get(capability, False):
            raise ChaosError(f"{agent} 没有 memory.{capability} 权限（见 config/memory.yaml permissions）")

    def _project(self, args: dict) -> str:
        return str(args.get("project_id") or self.project_id)

    # ---- 工具 ----
    def call(self, name: str, args: dict) -> Any:
        if name == "memory.search":
            self._check(args.get("agent"), "search")
            hits = self.search_engine.search(
                self._project(args),
                str(args.get("query") or ""),
                limit=args.get("limit"),
                types=list(args.get("types") or []) or None,
                include_superseded=bool(args.get("include_superseded")),
            )
            return {
                "query": args.get("query"),
                "count": len(hits),
                "results": [h.to_dict(with_content=bool(args.get("with_content", True))) for h in hits],
            }
        if name == "memory.get":
            mem = self.db.get(str(args["id"]))
            if mem is None:
                raise ChaosError(f"记忆 {args['id']} 不存在")
            mem["feedback"] = self.db.feedback_for(mem["id"])
            return mem
        if name == "memory.create":
            self._check(args.get("agent"), "create")
            result = self.curator.propose(
                project_id=self._project(args),
                type=str(args["type"]),
                title=str(args["title"]),
                content=str(args["content"]),
                confidence=float(args.get("confidence", 0.5)),
                importance=int(args.get("importance", 3)),
                source_task_id=args.get("source_task_id"),
                source_file=args.get("source_file"),
                tags=list(args.get("tags") or []),
            )
            return result.to_dict()
        if name == "memory.update":
            self._check(args.get("agent"), "update")
            fields = {k: args.get(k) for k in ("title", "content", "status", "confidence", "importance")}
            mem = self.db.update(str(args["id"]), **{k: v for k, v in fields.items() if v is not None})
            if args.get("tags"):
                self.db.set_tags(str(args["id"]), list(args["tags"]))
                mem = self.db.get(str(args["id"])) or mem
            if args.get("note"):
                self.db.add_feedback(str(args["id"]), "update", str(args["note"]))
            return mem
        if name == "memory.supersede":
            self._check(args.get("agent"), "supersede")
            return self.curator.supersede(
                str(args["id"]), by_id=args.get("by_id"), reason=args.get("reason")
            )
        if name == "memory.feedback":
            fid = self.curator.feedback(str(args["memory_id"]), str(args["action"]), args.get("reason"))
            return {"feedback_id": fid}
        if name == "memory.list":
            self._check(args.get("agent"), "search")
            return {
                "memories": self.db.list(
                    project_id=self._project(args),
                    type=args.get("type"),
                    status=args.get("status"),
                    limit=int(args.get("limit") or 50),
                )
            }
        if name == "memory.export":
            self._check(args.get("agent"), "update")
            out_dir = Path(args["out_dir"]) if args.get("out_dir") else self.export_dir
            path = self.curator.export_markdown(self._project(args), out_dir)
            return {"path": str(path)}
        if name == "memory.stats":
            return self.db.stats(self._project(args) if args.get("project_id") else None)
        raise ChaosError(f"未知工具 {name}")


def _respond(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id: Any, result: Any) -> None:
    _respond({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id: Any, code: int, message: str) -> None:
    _respond({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    project_root = None
    for i, arg in enumerate(argv):
        if arg == "--project" and i + 1 < len(argv):
            project_root = Path(argv[i + 1])
    try:
        service = MemoryService(project_root)
    except Exception as exc:  # noqa: BLE001 - 启动失败必须让客户端看到
        sys.stderr.write(f"chaos-flow memory mcp 启动失败：{exc}\n")
        return 2

    sys.stderr.write(
        f"[chaos-flow memory] project={service.project_id} db={service.db.path} "
        f"embedding={service.provider.name} fts={service.db.fts_tokenizer}\n"
    )
    sys.stderr.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            _error(None, -32700, "解析错误")
            continue

        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        if method == "initialize":
            _result(
                req_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "chaos-flow-memory", "version": __version__},
                },
            )
        elif method in ("notifications/initialized", "initialized"):
            continue
        elif method == "ping":
            _result(req_id, {})
        elif method == "tools/list":
            _result(req_id, {"tools": TOOLS})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            if not name:
                _error(req_id, -32602, "缺少工具名")
                continue
            try:
                payload = service.call(str(name), dict(args))
                _result(
                    req_id,
                    {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                     "isError": False},
                )
            except Exception as exc:  # noqa: BLE001
                _result(
                    req_id,
                    {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True},
                )
        elif method in ("resources/list", "prompts/list"):
            _result(req_id, {method.split("/")[0]: []})
        else:
            _error(req_id, -32601, f"不支持的方法 {method}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
