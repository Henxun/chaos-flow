"""Git Worktree 隔离 —— 只隔离文件树，不隔离端口/设备/数据库，这些要靠资源分配规则。"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .util import ChaosError


def _git(root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, timeout=timeout,
        # git 输出可能含非 ASCII（分支名/路径/错误信息）。不指定编码按 locale
        # 解码：Windows cp1252 会在 subprocess 读线程抛 UnicodeDecodeError。
        # 与 quality.py 的工具执行器同一修复模式。
        encoding="utf-8",
        errors="replace",
    )


def is_git_repo(root: Path) -> bool:
    try:
        return _git(root, "rev-parse", "--git-dir").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@dataclass
class Worktree:
    task_id: str
    role: str
    path: Path
    branch: str


class WorktreeManager:
    def __init__(self, root: Path, base_dir: Path):
        self.root = Path(root)
        self.base_dir = Path(base_dir)

    def create(self, task_id: str, role: str, *, base_branch: str = "main", from_ref: str | None = None) -> Worktree:
        if not is_git_repo(self.root):
            raise ChaosError(f"{self.root} 不是 git 仓库，无法创建 worktree")
        branch = f"{task_id.lower()}/{role}"
        target = self.base_dir / f"{task_id}-{role}"
        if target.exists():
            raise ChaosError(f"worktree 目录已存在：{target}")
        self.base_dir.mkdir(parents=True, exist_ok=True)

        head = _git(self.root, "rev-parse", "--verify", from_ref or base_branch)
        if head.returncode != 0:
            raise ChaosError(f"基线分支 {from_ref or base_branch} 不存在：{head.stderr.strip()}")

        created = _git(self.root, "worktree", "add", "-b", branch, str(target), from_ref or base_branch)
        if created.returncode != 0:
            raise ChaosError(f"创建 worktree 失败：{created.stderr.strip()}")
        return Worktree(task_id=task_id, role=role, path=target, branch=branch)

    def list(self) -> list[dict]:
        if not is_git_repo(self.root):
            return []
        out = _git(self.root, "worktree", "list", "--porcelain")
        if out.returncode != 0:
            return []
        entries: list[dict] = []
        current: dict = {}
        for line in out.stdout.splitlines():
            if line.startswith("worktree "):
                if current:
                    entries.append(current)
                current = {"path": line[len("worktree "):]}
            elif line.startswith("branch "):
                current["branch"] = line[len("branch "):].replace("refs/heads/", "")
            elif line == "detached":
                current["branch"] = None
        if current:
            entries.append(current)
        return entries

    def remove(self, task_id: str, role: str, *, delete_branch: bool = False) -> None:
        target = self.base_dir / f"{task_id}-{role}"
        branch = f"{task_id.lower()}/{role}"
        if not target.exists():
            raise ChaosError(f"worktree 不存在：{target}")
        removed = _git(self.root, "worktree", "remove", "--force", str(target))
        if removed.returncode != 0:
            raise ChaosError(f"移除 worktree 失败：{removed.stderr.strip()}")
        if delete_branch:
            _git(self.root, "branch", "-D", branch)
