"""chaos panel —— 本地只读可视化面板（零新依赖，仅绑定回环）。"""

from __future__ import annotations

from .server import run_panel, validate_host

__all__ = ["run_panel", "validate_host"]
