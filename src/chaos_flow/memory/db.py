"""SQLite 记忆库。文档与代码是事实来源，这里只做索引与检索。"""

from __future__ import annotations

import builtins
import hashlib
import sqlite3
import struct
import uuid
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..util import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    confidence REAL DEFAULT 0.5,
    importance INTEGER DEFAULT 3,
    source_task_id TEXT,
    source_file TEXT,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    verified_at TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(id)
);

CREATE TABLE IF NOT EXISTS memory_tags (
    memory_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (memory_id, tag),
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS memory_relations (
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    PRIMARY KEY (source_id, target_id, relation)
);

CREATE TABLE IF NOT EXISTS memory_feedback (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_vectors (
    memory_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS memories_project_idx ON memories(project_id, status);
CREATE INDEX IF NOT EXISTS memories_type_idx ON memories(project_id, type);
CREATE INDEX IF NOT EXISTS memories_hash_idx ON memories(project_id, content_hash);
"""


class MemoryDB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._init_fts()
        self.conn.commit()

    def _init_fts(self) -> None:
        for tokenizer in ("trigram", "unicode61"):
            try:
                self.conn.execute(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5("
                    f"memory_id UNINDEXED, title, content, tokenize='{tokenizer}')"
                )
                self.fts_tokenizer = tokenizer
                return
            except sqlite3.OperationalError:
                continue
        raise RuntimeError("SQLite 没有可用的 FTS5 tokenizer")

    # ---- projects ----
    def upsert_project(self, project_id: str, name: str, root_path: str) -> None:
        self.conn.execute(
            "INSERT INTO projects (id,name,root_path,created_at) VALUES (?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET name=excluded.name, root_path=excluded.root_path",
            (project_id, name, root_path, now_iso()),
        )
        self.conn.commit()

    # ---- memories ----
    def create(
        self,
        *,
        project_id: str,
        type: str,
        title: str,
        content: str,
        status: str = "PROPOSED",
        confidence: float = 0.5,
        importance: int = 3,
        source_task_id: str | None = None,
        source_file: str | None = None,
        tags: Iterable[str] | None = None,
        memory_id: str | None = None,
        vector: Sequence[float] | None = None,
        provider: str = "hash",
    ) -> str:
        mid = memory_id or f"mem-{uuid.uuid4().hex[:12]}"
        stamp = now_iso()
        digest = hashlib.sha256((title + "\n" + content).encode("utf-8")).hexdigest()
        self.conn.execute(
            "INSERT INTO memories (id,project_id,type,title,content,status,confidence,importance,"
            "source_task_id,source_file,content_hash,created_at,updated_at,verified_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                mid, project_id, type, title, content, status, float(confidence), int(importance),
                source_task_id, source_file, digest, stamp, stamp,
                stamp if status == "VERIFIED" else None,
            ),
        )
        for tag in dict.fromkeys(t.strip() for t in (tags or []) if t and t.strip()):
            self.conn.execute("INSERT OR IGNORE INTO memory_tags (memory_id,tag) VALUES (?,?)", (mid, tag))
        self.conn.execute(
            "INSERT INTO memory_fts (memory_id,title,content) VALUES (?,?,?)", (mid, title, content)
        )
        if vector is not None:
            self.set_vector(mid, vector, provider=provider)
        self.conn.commit()
        return mid

    def set_vector(self, memory_id: str, vector: Sequence[float], *, provider: str = "hash") -> None:
        blob = struct.pack(f"<{len(vector)}f", *[float(v) for v in vector])
        self.conn.execute(
            "INSERT INTO memory_vectors (memory_id,provider,dim,vector) VALUES (?,?,?,?)"
            " ON CONFLICT(memory_id) DO UPDATE SET provider=excluded.provider, dim=excluded.dim, vector=excluded.vector",
            (memory_id, provider, len(vector), blob),
        )

    def get(self, memory_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["tags"] = [
            r["tag"] for r in self.conn.execute("SELECT tag FROM memory_tags WHERE memory_id=?", (memory_id,))
        ]
        data["relations"] = [
            dict(r)
            for r in self.conn.execute(
                "SELECT source_id,target_id,relation FROM memory_relations WHERE source_id=? OR target_id=?",
                (memory_id, memory_id),
            )
        ]
        return data

    def vector_of(self, memory_id: str) -> tuple[list[float], str]:
        row = self.conn.execute("SELECT vector,provider,dim FROM memory_vectors WHERE memory_id=?", (memory_id,)).fetchone()
        if row is None:
            return [], ""
        dim = int(row["dim"])
        values = struct.unpack(f"<{dim}f", row["vector"])
        return list(values), str(row["provider"])

    def update(self, memory_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {"title", "content", "type", "status", "confidence", "importance", "source_file", "source_task_id"}
        changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not changes:
            return self.get(memory_id) or {}
        if "status" in changes and changes["status"] == "VERIFIED":
            changes["verified_at"] = now_iso()
        changes["updated_at"] = now_iso()
        if "title" in changes or "content" in changes:
            current = self.get(memory_id)
            if current:
                title = changes.get("title", current["title"])
                content = changes.get("content", current["content"])
                changes["content_hash"] = hashlib.sha256((title + "\n" + content).encode("utf-8")).hexdigest()
                self.conn.execute("DELETE FROM memory_fts WHERE memory_id=?", (memory_id,))
                self.conn.execute("INSERT INTO memory_fts (memory_id,title,content) VALUES (?,?,?)", (memory_id, title, content))
        sets = ", ".join(f"{k}=?" for k in changes)
        self.conn.execute(f"UPDATE memories SET {sets} WHERE id=?", (*changes.values(), memory_id))
        self.conn.commit()
        return self.get(memory_id) or {}

    def set_tags(self, memory_id: str, tags: Iterable[str]) -> None:
        self.conn.execute("DELETE FROM memory_tags WHERE memory_id=?", (memory_id,))
        for tag in dict.fromkeys(t.strip() for t in tags if t and t.strip()):
            self.conn.execute("INSERT OR IGNORE INTO memory_tags (memory_id,tag) VALUES (?,?)", (memory_id, tag))
        self.conn.commit()

    def relate(self, source_id: str, target_id: str, relation: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO memory_relations (source_id,target_id,relation) VALUES (?,?,?)",
            (source_id, target_id, relation),
        )
        self.conn.commit()

    def add_feedback(self, memory_id: str, action: str, reason: str | None = None) -> str:
        fid = f"fb-{uuid.uuid4().hex[:12]}"
        self.conn.execute(
            "INSERT INTO memory_feedback (id,memory_id,action,reason,created_at) VALUES (?,?,?,?,?)",
            (fid, memory_id, action, reason, now_iso()),
        )
        self.conn.commit()
        return fid

    def feedback_for(self, memory_id: str) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM memory_feedback WHERE memory_id=? ORDER BY created_at", (memory_id,)
            )
        ]

    def list(
        self,
        *,
        project_id: str,
        type: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        sql = "SELECT * FROM memories WHERE project_id=?"
        params: list[Any] = [project_id]
        if type:
            sql += " AND type=?"
            params.append(type)
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY importance DESC, updated_at DESC LIMIT ?"
        params.append(int(limit))
        rows = self.conn.execute(sql, params).fetchall()
        out = []
        for row in rows:
            data = dict(row)
            data["tags"] = [
                r["tag"] for r in self.conn.execute("SELECT tag FROM memory_tags WHERE memory_id=?", (row["id"],))
            ]
            out.append(data)
        return out

    def all_vectors(self, project_id: str, *, provider: str) -> builtins.list[tuple[str, builtins.list[float]]]:
        rows = self.conn.execute(
            "SELECT m.id, v.vector, v.dim FROM memories m JOIN memory_vectors v ON v.memory_id=m.id"
            " WHERE m.project_id=? AND v.provider=?",
            (project_id, provider),
        ).fetchall()
        out = []
        for row in rows:
            dim = int(row["dim"])
            out.append((row["id"], list(struct.unpack(f"<{dim}f", row["vector"]))))
        return out

    def keyword_hits(self, project_id: str, query: str, *, limit: int = 50) -> builtins.list[tuple[str, float]]:
        """FTS5 检索，返回 (memory_id, 归一化得分)。"""
        cleaned = query.strip()
        if not cleaned:
            return []
        if self.fts_tokenizer == "trigram" and len(cleaned) >= 3:
            match = '"' + cleaned.replace('"', '""') + '"'
        else:
            terms = [t for t in cleaned.replace('"', " ").split() if t]
            match = " OR ".join(terms) if terms else '""'
        sql = (
            "SELECT memory_id, bm25(memory_fts) AS rank FROM memory_fts"
            " JOIN memories ON memories.id = memory_fts.memory_id"
            " WHERE memory_fts MATCH ? AND memories.project_id=?"
            " ORDER BY rank LIMIT ?"
        )
        try:
            rows = self.conn.execute(sql, (match, project_id, int(limit))).fetchall()
        except sqlite3.OperationalError:
            return []
        if not rows:
            return []
        total = len(rows)
        return [(row["memory_id"], 1.0 - (i / total) * 0.9) for i, row in enumerate(rows)]

    def stats(self, project_id: str | None = None) -> dict[str, Any]:
        where = " WHERE project_id=?" if project_id else ""
        params: tuple = (project_id,) if project_id else ()
        by_status = {
            r["status"]: r["n"]
            for r in self.conn.execute(f"SELECT status, COUNT(*) n FROM memories{where} GROUP BY status", params)
        }
        by_type = {
            r["type"]: r["n"]
            for r in self.conn.execute(f"SELECT type, COUNT(*) n FROM memories{where} GROUP BY type", params)
        }
        total = self.conn.execute(f"SELECT COUNT(*) n FROM memories{where}", params).fetchone()["n"]
        verified = by_status.get("VERIFIED", 0)
        superseded = by_status.get("SUPERSEDED", 0)
        feedback = self.conn.execute("SELECT COUNT(*) n FROM memory_feedback").fetchone()["n"]
        return {
            "total": total,
            "by_status": by_status,
            "by_type": by_type,
            "verified_ratio": round(verified / total, 3) if total else 0.0,
            "superseded": superseded,
            "feedback_count": feedback,
            "fts_tokenizer": self.fts_tokenizer,
            "db_path": str(self.path),
        }

    def close(self) -> None:
        self.conn.close()
