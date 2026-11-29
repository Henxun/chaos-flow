"""Q6: 未知配置键必须可见，治理键近拼写必须 fail-closed。

D5 由 Chief 拍板 fail-closed，FlowPM 已改需求（docs/quality-baseline-requirements.md）：
  - 非治理未知嵌套键 workflow.telemetry.enable → warning unknown_config_key:*（文本不含"未找到"）、仍写入、validate 非 0；
  - 治理键近拼写 workflow.autonomus → ChaosError（信息含正确键 workflow.autonomous）、validate 非 0。
"""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from chaos_flow.cli import main
from chaos_flow.config import load_bundle
from chaos_flow.util import ChaosError


def bundle_with(text: str):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / ".workflow").mkdir()
    (root / ".workflow/project.yaml").write_text(text, encoding="utf-8")
    return tmp, load_bundle(root)


def validate_code(root: Path) -> int:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        return main(["--root", str(root), "validate"])


class UnknownKeyWarningTests(unittest.TestCase):
    def test_unknown_nested_key_warns_without_found_word_and_is_written(self):
        tmp, bundle = bundle_with("workflow:\n  telemetry:\n    enable: true\n")
        self.addCleanup(tmp.cleanup)
        hits = [w for w in bundle.warnings if "unknown_config_key" in w]
        self.assertTrue(hits, bundle.warnings)
        self.assertIn("unknown_config_key:workflow.telemetry.enable", " ".join(hits))
        for w in hits:
            self.assertNotIn("未找到", w)  # 含"未找到"会被 cmd_validate 过滤掉
        self.assertTrue(bundle.workflow["telemetry"]["enable"])  # 保持既有包容行为，仍写入

    def test_unknown_key_warning_makes_validate_nonzero(self):
        tmp, bundle = bundle_with("workflow:\n  telemetry:\n    enable: true\n")
        self.addCleanup(tmp.cleanup)
        code = validate_code(Path(bundle.root))
        self.assertNotEqual(code, 0)


class GovernanceNearMissTests(unittest.TestCase):
    def test_near_miss_of_governance_bool_raises_chaos_error(self):
        # D5 fail-closed: autonomus 与治理键 workflow.autonomous 编辑距离 1
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        (root / ".workflow").mkdir()
        (root / ".workflow/project.yaml").write_text("workflow:\n  autonomus: false\n", encoding="utf-8")
        with self.assertRaises(ChaosError) as ctx:
            load_bundle(root)
        self.assertIn("workflow.autonomous", str(ctx.exception))

    def test_near_miss_makes_validate_nonzero(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        (root / ".workflow").mkdir()
        (root / ".workflow/project.yaml").write_text("workflow:\n  autonomus: false\n", encoding="utf-8")
        self.assertNotEqual(validate_code(root), 0)


if __name__ == "__main__":
    unittest.main()
