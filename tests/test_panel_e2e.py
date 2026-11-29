"""面板 headless E2E：一条命令起服务 → 三视图可达 → 核心元素与关键数字渲染正确。

真起子进程（`python -m chaos_flow.cli panel --examples --no-open --port 0`），
从 stdout 抓系统分配端口，再走真实 HTTP：页面 200 + 应用外壳元素、API 200 + golden 数字。
不依赖浏览器（前端渲染由 app.js 在客户端完成，本用例验证服务端契约与数据正确性）。

注意：本机/CI 的系统代理会劫持回环请求（http_proxy），全部请求走 ProxyHandler({})。

夹具防挂死（CI macOS/Windows 曾挂死在此，FlowOps 定位根因）：
- Popen 显式 encoding="utf-8"：Windows 默认按 locale（cp1252）解码子进程的 UTF-8
  输出，启动行的「→」变乱码导致匹配失败；
- 端口匹配用 ASCII 正则 + "chaos panel" 前缀，不依赖任何非 ASCII 字符；
- stderr 由 daemon 线程持续 drain 到缓冲区，主线程永不做无界 read()；
- 整个 setUpClass 有界（budget 秒）；失败时 terminate→wait→kill 后抛诊断信息
  （setUpClass 失败时 unittest 不会调用 tearDownClass，必须自己收拾子进程）。
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

from helpers import ROOT

CLI = [sys.executable, "-m", "chaos_flow.cli"]
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# ASCII 安全的启动行匹配：cli 打印 `chaos panel → http://127.0.0.1:<port>/`，
# 只认 ASCII 前缀 + URL 本身，不依赖「→」字符在传输中不变形。
_URL_RE = re.compile(r"http://127\.0\.0\.1:(\d+)/")


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONUNBUFFERED"] = "1"  # 否则管道里的启动行会被缓冲，抓不到端口
    return env


class PanelE2ETests(unittest.TestCase):
    """单次起服务，全类共享（只读，无状态）。"""

    proc: subprocess.Popen | None = None
    base: str = ""

    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            CLI + ["panel", "--examples", "--no-open", "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",  # 不依赖 locale：Windows 默认 cp1252 会把 UTF-8 输出解成乱码
            errors="replace",
            env=_env(),
        )
        try:
            cls.base = cls._wait_for_url(cls.proc, budget=45.0)
        except BaseException:
            # setUpClass 抛错时 unittest 不会跑 tearDownClass：在这里收拾子进程
            cls._shutdown(cls.proc)
            raise

    @classmethod
    def _wait_for_url(cls, proc: subprocess.Popen, *, budget: float) -> str:
        """在有限预算内等待子进程报告监听地址，返回不带尾斜杠的 base URL。

        stdout 逐行入队；stderr 由 daemon 线程持续 drain（主线程永不做无界 read，
        否则子进程不退出就永远没有 EOF，CI 会挂死）；超时或子进程提前退出时抛
        AssertionError，诊断信息含已见 stdout 行、stderr 尾部、存活状态。
        """
        out_q: "queue.Queue[str]" = queue.Queue()
        err_buf: list[str] = []

        def _pump_out() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                out_q.put(line)
            out_q.put("")  # EOF 哨兵

        def _pump_err() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                err_buf.append(line)  # list.append 原子；持续排水防管道塞死

        threading.Thread(target=_pump_out, daemon=True).start()
        threading.Thread(target=_pump_err, daemon=True).start()

        deadline = time.time() + budget
        seen: list[str] = []
        while time.time() < deadline:
            try:
                line = out_q.get(timeout=0.5)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line == "":
                break
            seen.append(line.rstrip())
            m = _URL_RE.search(line)
            if m and "chaos panel" in line:
                return m.group(0).rstrip("/")
        alive = proc.poll() is None
        rc = proc.poll()
        stderr_tail = "".join(err_buf[-20:]).strip()
        raise AssertionError(
            f"面板未在 {budget:.0f}s 内报告监听地址"
            f"（子进程{'仍存活' if alive else f'已退出 rc={rc}'}）；"
            f"stdout={seen}；stderr 尾部={stderr_tail!r}"
        )

    @classmethod
    def _shutdown(cls, proc: subprocess.Popen) -> None:
        """失败与收尾共用：terminate → wait → kill，关管道，确保不留孤儿进程。"""
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()

    @classmethod
    def tearDownClass(cls):
        proc = cls.proc
        if proc is None:
            return
        # 杀干净：确认子进程已退出，避免端口/进程泄漏影响后续用例
        cls._shutdown(proc)
        assert proc.poll() is not None

    # ---------------------------------------------------------------- 工具
    def _get(self, path: str, *, retries: int = 20):
        last: Exception | None = None
        for _ in range(retries):
            try:
                with _OPENER.open(self.base + path, timeout=10) as resp:
                    return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")
            except Exception as exc:  # noqa: BLE001 启动瞬间可能连接被拒
                last = exc
                time.sleep(0.1)
        raise AssertionError(f"GET {path} 失败：{last}")

    def _json(self, path: str):
        status, ctype, body = self._get(path)
        self.assertEqual(status, 200, path)
        self.assertIn("application/json", ctype, path)
        return json.loads(body)

    # ---------------------------------------------------------------- 启动
    def test_server_binds_loopback_and_reports_url(self):
        # 本地服务只绑回环：URL 主机必须是 127.0.0.1，端口由系统分配（非 0）
        self.assertTrue(self.base.startswith("http://127.0.0.1:"), self.base)
        self.assertNotIn(":0", self.base)

    def test_root_redirects_into_flow_view(self):
        with _OPENER.open(self.base + "/", timeout=10) as resp:
            self.assertEqual(resp.status, 200)  # urllib 跟随 301
            self.assertTrue(resp.url.rstrip("/").endswith("/flow"), resp.url)

    # ---------------------------------------------------------------- 三视图
    def test_three_views_serve_app_shell(self):
        for path in ("/flow", "/quality", "/timeline/TASK-001"):
            with self.subTest(path=path):
                status, ctype, body = self._get(path)
                self.assertEqual(status, 200)
                self.assertTrue(ctype.startswith("text/html"), ctype)
                # 核心元素：应用脚本引用、视图容器、任务选择器、三视图导航
                self.assertIn('src="/static/app.js"', body)
                self.assertIn('id="view"', body)
                self.assertIn('id="task-select"', body)
                for href in ('href="/flow"', 'href="/quality"', 'href="/timeline"'):
                    self.assertIn(href, body)

    def test_frontend_assets_reachable(self):
        for name, ctype_part in (("app.js", "text/javascript"), ("style.css", "text/css")):
            with self.subTest(name=name):
                status, ctype, body = self._get("/static/" + name)
                self.assertEqual(status, 200)
                self.assertIn(ctype_part, ctype)
                self.assertGreater(len(body), 100)

    # ---------------------------------------------------------------- API 握手
    def test_meta_handshake(self):
        meta = self._json("/api/meta")
        self.assertEqual(meta["source"], "examples")
        self.assertEqual(meta["tasks"], ["TASK-001"])

    def test_flow_numbers_14_nodes_51_edges(self):
        flow = self._json("/api/flow")
        self.assertEqual(len(flow["nodes"]), 14)
        self.assertEqual(len(flow["edges"]), 51)
        self.assertEqual(len(flow["node_rejections"]), 2)  # B 形状两条

    def test_quality_numbers_5_vs_11(self):
        s = self._json("/api/summary")
        self.assertEqual(s["totals"]["gate_passed"], 5)
        self.assertEqual(s["totals"]["gate_failed"], 11)
        self.assertEqual(s["totals"]["events"], 29)

    def test_quality_stay_105_107_660(self):
        s = self._json("/api/summary")
        per_stage = s["stage_stay"]["per_stage_total"]
        self.assertEqual(per_stage["IMPLEMENTING"], 105)
        self.assertEqual(per_stage["REVIEWING"], 107)
        self.assertEqual(sum(per_stage.values()), 660)

    def test_timeline_points_and_20_clusters(self):
        tl = self._json("/api/timeline/TASK-001")
        self.assertEqual(tl["data_source"], "events")
        self.assertEqual(len(tl["points"]), 29)
        kinds = {}
        for p in tl["points"]:
            kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        self.assertEqual(kinds["transition"], 10)
        self.assertEqual(kinds["gate_failed"], 11)
        self.assertEqual(kinds["gate_passed"], 5)
        # 前端按 ts 聚簇：examples 29 个点落 20 个不同时间戳
        self.assertEqual(len({p["ts"] for p in tl["points"]}), 20)
        self.assertEqual(tl["stay"]["total_seconds"], 660)

    def test_unknown_task_is_404(self):
        try:
            resp = _OPENER.open(self.base + "/api/timeline/TASK-404", timeout=10)
        except urllib.error.HTTPError as exc:
            try:
                self.assertEqual(exc.code, 404)
            finally:
                exc.close()
        else:
            resp.close()
            self.fail("未知任务应返回 404")


if __name__ == "__main__":
    unittest.main()