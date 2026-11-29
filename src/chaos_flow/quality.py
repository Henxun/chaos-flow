"""统一质量工具执行器：lint / type / coverage。

设计见 docs/architecture/quality-gate-design.md §3。命令 argv 的唯一来源是
config/workflow.yaml 的 workflow.quality；CLI `chaos quality` 与 checks 的
static_analysis 共用本模块，保证 CI 与门禁同口径。

运行时依赖不变（仅 PyYAML），ruff / mypy / coverage 只进 dev extra。
无网络、固定 cwd、固定超时；工具缺失或退出码 127 视为不可用（available=False）。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence


@dataclass(frozen=True)
class ToolRun:
    tool: str            # "ruff" | "mypy" | "coverage"
    argv: tuple[str, ...]
    returncode: int      # 0 成功；非 0 失败；127 不可用
    stdout: str
    stderr: str
    available: bool      # FileNotFoundError / OSError / returncode==127 → False


def _exec(argv: Sequence[str], *, cwd: Path, timeout: int, tool: str | None = None) -> ToolRun:
    args = tuple(str(a) for a in argv)
    label = tool or (args[0] if args else "tool")
    if not args:
        return ToolRun(label, args, 2, "", "empty argv", False)
    try:
        proc = subprocess.run(
            list(args),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            # 工具输出可能含中文（unittest/coverage 的非 ASCII 输出）。不指定
            # 编码时按 locale 解码：Windows 上 cp1252 会在 subprocess 的
            # _readerthread 里抛 UnicodeDecodeError，线程死亡导致 stdout=None
            # （CI Windows 实测）。显式 UTF-8 + replace，跨平台一致。
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return ToolRun(label, args, 127, "", "executable not found", False)
    except subprocess.TimeoutExpired:
        return ToolRun(label, args, 124, "", "timeout", True)
    except OSError as exc:
        return ToolRun(label, args, 127, "", str(exc), False)
    return ToolRun(label, args, proc.returncode, proc.stdout, proc.stderr, proc.returncode != 127)


#: CLI/gate 的逻辑名 → 真实工具名（reason 码用真实工具名）
_TOOL_NAMES = {"lint": "ruff", "type": "mypy"}


def run_tool(name: str, cfg: dict[str, Any], *, cwd: Path) -> ToolRun:
    """执行 workflow.quality.tools.<name>，返回结构化结果。"""
    spec = ((cfg or {}).get("tools") or {}).get(name) or {}
    argv = spec.get("argv") or []
    timeout = int(spec.get("timeout") or 120)
    return _exec(argv, cwd=cwd, timeout=timeout, tool=_TOOL_NAMES.get(name, name))


def run_coverage(cfg: dict[str, Any], *, cwd: Path) -> tuple[ToolRun, ToolRun]:
    """依次跑 coverage run 与 coverage report --fail-under=<total_floor>。"""
    cov = (cfg or {}).get("coverage") or {}
    run_argv = tuple(str(a) for a in (cov.get("run_argv") or []))
    report_argv = tuple(str(a) for a in (cov.get("report_argv") or []))
    floor = int(cov.get("total_floor") or 60)
    timeout = int(cov.get("timeout") or 300)
    run = _exec(run_argv, cwd=cwd, timeout=timeout)
    report = _exec(list(report_argv) + [f"--fail-under={floor}"], cwd=cwd, timeout=timeout)
    return run, report


def reason(run: ToolRun) -> str:
    """把执行结果转成稳定理由码。"""
    if not run.available:
        return f"tool_unavailable:{run.tool}"
    if run.returncode != 0:
        return f"tool_failed:{run.tool}:rc={run.returncode}"
    return ""
