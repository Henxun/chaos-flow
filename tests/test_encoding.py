"""遗留项编码修复的回归锁（stage 收尾轮）。

三个修复点：
  1. cli.main 入口 stdio reconfigure——Windows cp1252 控制台打印中文/符号字符
     曾直接 UnicodeEncodeError 崩溃（CI 有 PYTHONIOENCODING 兜底，本地用户没有）。
  2. checks._git_status subprocess 显式 UTF-8——不指定编码按 locale 解码，
     Windows cp1252 读线程抛 UnicodeDecodeError（与 quality.py 同一机理）。
  3. git_worktree._git subprocess 显式 UTF-8——同上。

fixture 全部为测试内构造（临时 git 仓库 / BytesIO 包装流），仅限测试。
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import Sandbox


class StdioReconfigureTests(unittest.TestCase):
    """修复①：入口 reconfigure 把 cp1252 流切到 UTF-8。"""

    def test_cp1252_stream_crashes_before_fix_and_prints_after(self):
        from chaos_flow.cli import _reconfigure_stdio

        buf = io.BytesIO()
        wrapper = io.TextIOWrapper(buf, encoding="cp1252")
        with mock.patch("sys.stdout", wrapper):
            # 修复前：cp1252 编不了 ✔/中文 → UnicodeEncodeError（复现 Windows 崩溃）
            with self.assertRaises(UnicodeEncodeError):
                print("✔ 配置、模板、schema、任务文件自洽")
            _reconfigure_stdio()
            # 修复后：同一流打印成功，字节为 UTF-8
            print("✔ 配置、模板、schema、任务文件自洽")
            wrapper.flush()
        self.assertIn("✔ 配置、模板、schema、任务文件自洽".encode("utf-8"), buf.getvalue())

    def test_streams_without_reconfigure_are_skipped_not_crashed(self):
        from chaos_flow.cli import _reconfigure_stdio

        # 测试/重定向把 stdout/stderr 换成 StringIO（无 reconfigure 方法）→ 静默跳过
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            _reconfigure_stdio()  # 不得抛异常

    def test_main_entry_reconfigures_real_terminal_streams(self):
        # main() 入口必调 reconfigure：真实 TextIOWrapper（非 StringIO）应被切到 UTF-8。
        # 用临时文件流模拟终端流，跑一次 main（argparse usage 错误路径，不动仓库），
        # 断言流的 encoding 变为 utf-8。SystemExit 是 argparse 报 usage 的正常路径（code=2）。
        from chaos_flow.cli import main

        with tempfile.TemporaryDirectory() as td:
            raw = open(Path(td) / "probe.tmp", "wb")
            wrapper = io.TextIOWrapper(raw, encoding="cp1252")
            try:
                with mock.patch("sys.stdout", wrapper):
                    try:
                        code = main(["bogus-subcommand"])
                    except SystemExit as exc:  # argparse usage error 走 SystemExit(2)
                        code = exc.code
                    self.assertEqual(code, 2)
                    self.assertEqual(wrapper.encoding, "utf-8")
            finally:
                # 流必须在 TemporaryDirectory 退出前关闭：Windows 无法删除
                # 打开中的文件（CI WinError 32 实测；POSIX 允许删打开文件故
                # 本地全绿未暴露）。放 finally 保证断言失败时也先关流，原报错
                # 不被清理错误掩盖。
                wrapper.close()


class SubprocessEncodingTests(unittest.TestCase):
    """修复②③：subprocess 显式 UTF-8，非 ASCII 文件名正确解码。"""

    def setUp(self):
        self._sandbox = Sandbox(git=True)
        self.sb = self._sandbox
        self.addCleanup(self._sandbox.__exit__, None, None, None)
        # git 默认 quotepath 会把非 ASCII 路径转成八进制转义；关掉后输出原始 UTF-8 字节，
        # 正好检验我们的解码路径。
        self.sb.git("config", "core.quotepath", "false")
        (self.sb.root / "中文未跟踪文件.md").write_text("x", encoding="utf-8")

    def test_git_status_decodes_non_ascii_filename(self):
        from chaos_flow.checks import _git_status

        lines = _git_status(Path(self.sb.root))
        self.assertIsNotNone(lines)
        joined = "\n".join(lines)
        self.assertIn("中文未跟踪文件.md", joined)  # UTF-8 解码正确、不是转义串
        self.assertNotIn("\\351", joined)  # 未关 quotepath 时的八进制转义特征

    def test_git_worktree_git_decodes_non_ascii_filename(self):
        from chaos_flow.git_worktree import _git

        out = _git(Path(self.sb.root), "status", "--porcelain")
        self.assertEqual(out.returncode, 0)
        self.assertIn("中文未跟踪文件.md", out.stdout)


if __name__ == "__main__":
    unittest.main()
