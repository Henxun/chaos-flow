"""Memory subsystem tests: sqlite + FTS5 + vectors + curator + MCP stdio."""

from __future__ import annotations
import sys

import unittest
import json
import subprocess
from pathlib import Path

from helpers import Sandbox, SRC

from chaos_flow.memory.curator import MemoryCurator
from chaos_flow.memory.db import MemoryDB
from chaos_flow.memory.embeddings import HashEmbedding, build_provider, cosine
from chaos_flow.memory.search import MemorySearch


class EmbeddingTests(unittest.TestCase):
    def test_deterministic_and_normalized(self):
        emb = HashEmbedding(dim=64)
        a = emb.embed_one("视频帧共享内存分发")
        b = emb.embed_one("视频帧共享内存分发")
        self.assertEqual(a, b)
        self.assertAlmostEqual(sum(v * v for v in a) ** 0.5, 1.0, places=6)

    def test_similar_text_scores_higher(self):
        emb = HashEmbedding(dim=256)
        base, near, far = emb.embed(
            ["视频帧共享内存分发架构", "视频帧共享内存分发架构设计", "数据库索引重建脚本"]
        )
        self.assertGreater(cosine(base, near), cosine(base, far))

    def test_build_provider_types(self):
        self.assertIsInstance(build_provider({"provider": "hash", "dim": 32}), HashEmbedding)


class MemoryDBTests(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.db = MemoryDB(Path(self._tmp.name) / "mem.db")
        self.db.upsert_project("p1", "P1", str(self._tmp.name))
        self.db.upsert_project("p2", "P2", str(self._tmp.name))

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_fts5_tokenizer_available(self):
        self.assertIn(self.db.fts_tokenizer, ("trigram", "unicode61"))

    def test_project_isolation(self):
        self.db.create(project_id="p1", type="Decision", title="A 项目决策", content="共享内存", status="VERIFIED")
        self.db.create(project_id="p2", type="Decision", title="B 项目决策", content="共享内存", status="VERIFIED")
        self.assertEqual(len(self.db.list(project_id="p1")), 1)
        hits = self.db.keyword_hits("p2", "共享内存")
        self.assertEqual(len(hits), 1)
        self.assertEqual(self.db.get(hits[0][0])["title"], "B 项目决策")

    def test_update_reindexes_fts(self):
        mid = self.db.create(project_id="p1", type="Bug", title="旧标题", content="旧内容", status="VERIFIED")
        self.db.update(mid, title="新标题", content="新内容")
        hits = self.db.keyword_hits("p1", "新内容")
        self.assertEqual([h[0] for h in hits], [mid])
        self.assertEqual(self.db.keyword_hits("p1", "旧内容"), [])

    def test_tags_and_relations(self):
        a = self.db.create(project_id="p1", type="Decision", title="新决策", content="x", tags=["ipc", "ipc"])
        b = self.db.create(project_id="p1", type="Decision", title="旧决策", content="y")
        self.db.relate(a, b, "supersedes")
        self.assertEqual(sorted(self.db.get(a)["tags"]), ["ipc"])
        rels = self.db.get(a)["relations"]
        self.assertIn({"source_id": a, "target_id": b, "relation": "supersedes"}, rels)


def search_cfg(statuses_ok: float = 0.95):
    return {
        "curation": {"default_status": "PROPOSED", "auto_verify": False, "dedupe_similarity": statuses_ok},
        "search": {"limit": 5, "min_score": 0.0, "recency_half_life_days": 180},
        "embedding": {"provider": "hash", "dim": 256},
        "permissions": {
            "memory": {"search": True, "create": True, "update": True, "supersede": True},
            "developer": {"search": True, "create": False, "update": False, "supersede": False},
        },
    }


class CuratorTests(unittest.TestCase):
    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.db = MemoryDB(Path(self._tmp.name) / "m.db")
        self.db.upsert_project("p", "P", self._tmp.name)
        cfg = search_cfg()
        self.provider = build_provider(cfg["embedding"])
        self.curator = MemoryCurator(self.db, cfg["curation"], self.provider)
        self.search = MemorySearch(self.db, cfg["search"], self.provider)

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def test_new_memory_is_proposed(self):
        res = self.curator.propose(project_id="p", type="Decision", title="用共享内存", content="pipe 拷贝太慢")
        self.assertEqual(res.status, "PROPOSED")
        self.assertIsNone(self.db.get(res.memory_id)["verified_at"])

    def test_duplicate_is_not_written_twice(self):
        first = self.curator.propose(project_id="p", type="Decision", title="用共享内存", content="pipe 拷贝太慢")
        again = self.curator.propose(project_id="p", type="Decision", title="用共享内存", content="pipe 拷贝太慢")
        self.assertEqual(again.status, "DUPLICATE")
        self.assertEqual(again.duplicate_of, first.memory_id)
        self.assertEqual(len(self.db.list(project_id="p")), 1)

    def test_empty_content_rejected(self):
        with self.assertRaises(ValueError):
            self.curator.propose(project_id="p", type="Decision", title=" ", content="x")

    def test_over_long_content_rejected(self):
        cfg = dict(search_cfg()["curation"])
        cfg["max_content_chars"] = 10
        curator = MemoryCurator(self.db, cfg, self.provider)
        with self.assertRaises(ValueError):
            curator.propose(project_id="p", type="Decision", title="t", content="x" * 11)

    def test_verify_stamps_time(self):
        res = self.curator.propose(project_id="p", type="Decision", title="t", content="c")
        mem = self.curator.verify(res.memory_id, note="已由文档确认")
        self.assertEqual(mem["status"], "VERIFIED")
        self.assertTrue(mem["verified_at"])
        self.assertEqual(len(self.db.feedback_for(res.memory_id)), 1)

    def test_supersede_keeps_history_and_links(self):
        old = self.curator.propose(project_id="p", type="Decision", title="用 pipe", content="copy")
        new = self.curator.propose(project_id="p", type="Decision", title="用共享内存", content="zero copy")
        self.curator.supersede(old.memory_id, by_id=new.memory_id, reason="延迟不达标")
        self.assertEqual(self.db.get(old.memory_id)["status"], "SUPERSEDED")
        rels = self.db.get(old.memory_id)["relations"]
        self.assertIn({"source_id": old.memory_id, "target_id": new.memory_id, "relation": "superseded_by"}, rels)

    def test_search_excludes_superseded_by_default(self):
        old = self.curator.propose(project_id="p", type="Decision", title="帧分发用 pipe", content="拷贝传输")
        new = self.curator.propose(project_id="p", type="Decision", title="帧分发用共享内存", content="零拷贝传输")
        self.curator.supersede(old.memory_id, by_id=new.memory_id)
        titles = [h.memory["title"] for h in self.search.search("p", "帧分发", limit=5)]
        self.assertNotIn("帧分发用 pipe", titles)
        titles_all = [h.memory["title"] for h in self.search.search("p", "帧分发", limit=5, include_superseded=True)]
        self.assertIn("帧分发用 pipe", titles_all)


class MCPStdioTests(unittest.TestCase):
    """真正把 MCP server 起成子进程，按 stdio JSON-RPC 通信。"""

    def _session(self, requests, root):
        import os

        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        # 子进程输出编码钉死 UTF-8（server 的 JSON ensure_ascii=False 含中文）；
        # 父进程同样显式 UTF-8 解码。否则 Windows 按 locale（cp1252）解码
        # UTF-8 字节会在 subprocess 的 _readerthread 里抛 UnicodeDecodeError，
        # 线程死亡导致 communicate 返回 stdout=None（CI Windows 实测）。
        env["PYTHONIOENCODING"] = "utf-8"
        payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, "-m", "chaos_flow.memory.server", "--project", str(root)],
            input=payload,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            env=env,
        )
        if proc.stdout is None:  # 防御：reader 线程异常时 communicate 会静默返回 None
            raise AssertionError(f"MCP server 无 stdout；rc={proc.returncode} stderr={proc.stderr!r}")
        return proc, [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]

    def test_initialize_and_tools_list(self):
        with Sandbox() as sb:
            proc, replies = self._session(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                ],
                sb.root,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            by_id = {r.get("id"): r for r in replies}
            self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "chaos-flow-memory")
            names = [t["name"] for t in by_id[2]["result"]["tools"]]
            self.assertEqual(len(names), 9)
            self.assertIn("memory.search", names)


    def test_permission_enforced_by_server(self):
        with Sandbox() as sb:
            proc, replies = self._session(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "memory.create",
                            "arguments": {"agent": "developer", "type": "Decision", "title": "t", "content": "c"},
                        },
                    },
                ],
                sb.root,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            call = [r for r in replies if r.get("id") == 2][0]
            self.assertTrue(call["result"]["isError"])
            self.assertIn("developer", call["result"]["content"][0]["text"])
            self.assertIn("权限", call["result"]["content"][0]["text"])
