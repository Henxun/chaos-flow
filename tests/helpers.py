"""Test fixtures for chaos-flow."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from chaos_flow.config import load_bundle  # noqa: E402
from chaos_flow.task_manager import TaskManager  # noqa: E402

_FILL_RE = re.compile(r"<<FILL>>")

FILLER = (
    "本节记录实际观察到的事实、执行过的命令与得到的结论。"
    "内容来自真实运行结果，替换掉占位符后才算完成。\n"
)

LOW_RISK = {
    "data_safety": "low",
    "architecture_impact": "low",
    "security": "low",
    "compatibility": "low",
    "reversibility": "low",
    "scope": "low",
}


def template(name: str) -> str:
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def filled(name: str, extra: str = "") -> str:
    """Fill every <<FILL>> marker so the artifact passes the gate."""
    text = template(name)
    if extra:
        text = text.rstrip() + "\n\n" + extra + "\n"
    return _FILL_RE.sub(FILLER, text)


class Sandbox:
    """Temporary project root, optionally a real git repository."""

    def __init__(self, *, git: bool = False, project_id: str = "sandbox"):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        if git:
            self.git("init", "-q")
            self.git("commit", "-q", "--allow-empty", "-m", "init")
        wf = self.root / ".workflow"
        wf.mkdir(parents=True, exist_ok=True)
        (wf / "project.yaml").write_text(
            "project:\n  id: %s\n  name: %s\n" % (project_id, project_id),
            encoding="utf-8",
        )
        self.bundle = load_bundle(self.root)
        self.manager = TaskManager(self.bundle)

    def git(self, *args: str):
        import os

        return subprocess.run(
            ["git", *args],
            cwd=str(self.root),
            check=False,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@example.invalid",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_SYSTEM": "/dev/null",
            },
        )

    def write(self, task, name: str, text: str) -> Path:
        path = task.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def fill(self, task, *names: str) -> None:
        for name in names:
            self.write(task, name, filled(name))

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *exc) -> None:
        self._tmp.cleanup()
