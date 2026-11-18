"""chaos-flow: autonomous, risk-governed software-development workflow."""

from __future__ import annotations

from pathlib import Path

__all__ = ["__version__", "FRAMEWORK_HOME"]

_PKG_DIR = Path(__file__).resolve().parent


def _read_version() -> str:
    for candidate in (_PKG_DIR.parents[1] / "VERSION", _PKG_DIR / "VERSION"):
        try:
            return candidate.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return "0.0.0"


__version__ = _read_version()

#: 框架自身根目录（含 config/、schemas/、templates/），可用 CHAOS_FLOW_HOME 覆盖
FRAMEWORK_HOME = _PKG_DIR.parents[1]
