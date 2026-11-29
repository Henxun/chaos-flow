"""chaos panel 本地服务：ThreadingHTTPServer 仅绑回环，GET-only，只读。

- Host 白名单 fail-closed：非回环地址在创建任何 socket 之前抛 ChaosError（exit 2）。
- 每个请求重建 Aggregator（事件文件重读，无缓存、无共享可变状态）。
- 静态资产经 importlib.resources 从包内读取，白名单文件名防穿越。
"""

from __future__ import annotations

import importlib.resources
import json
import re
import socket
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

from ..config import load_bundle
from ..util import ChaosError
from .aggregate import Aggregator
from .source import PanelSource, resolve_source

STATIC_FILES = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
PAGE_PATHS = ("/flow", "/quality", "/timeline")
_TASK_PATH_RE = re.compile(r"^/timeline/([A-Za-z0-9-]+)$")
_API_TIMELINE_RE = re.compile(r"^/api/timeline/([A-Za-z0-9-]+)$")
_JSON = "application/json; charset=utf-8"


def validate_host(host: str) -> str:
    """只接受回环地址；非法值抛 ChaosError（服务不创建、不监听）。"""
    if host == "localhost":
        return "127.0.0.1"
    if host in ("127.0.0.1", "::1"):
        return host
    raise ChaosError(
        f"面板只允许绑定回环地址（127.0.0.1 / ::1 / localhost），拒绝 {host!r}："
        "fail-closed，不监听任何外部接口"
    )


def _static_bytes(name: str) -> bytes:
    base = importlib.resources.files("chaos_flow.panel") / "static"
    return (base / name).read_bytes()


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], source: PanelSource, workflow: dict[str, Any]):
        # S1 修复：`::1` 属于 IPv6 回环，HTTPServer 默认 AF_INET 会 bind 失败
        # （gaierror），必须在 super().__init__ 创建 socket 之前切换地址族。
        if address[0] == "::1":
            self.address_family = socket.AF_INET6
        super().__init__(address, PanelHandler)
        self.panel_source = source
        self.panel_workflow = workflow

    def aggregator(self) -> Aggregator:
        """每请求重建：事件文件重读，保证刷新即可见最新数据。"""
        return Aggregator(self.panel_source, self.panel_workflow)


class PanelHandler(BaseHTTPRequestHandler):
    server_version = "chaos-panel/1"

    # ------------------------------------------------------------------ IO
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # 面板单用户，默认逐请求写 stderr 太吵

    def do_GET(self) -> None:  # noqa: N802（http.server 约定名）
        path = self.path.split("?", 1)[0]
        try:
            code, ctype, body, location = self._route(path)
        except Exception as exc:  # noqa: BLE001
            self._send(500, _JSON, {"error": "internal", "message": str(exc)}, None)
            return
        self._send(code, ctype, body, location)

    def _send(
        self,
        code: int,
        ctype: str,
        body: Any,
        location: str | None,
    ) -> None:
        if isinstance(body, bytes):
            payload = body
        elif isinstance(body, str):
            payload = body.encode("utf-8")
        else:
            payload = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    # ------------------------------------------------------------------ 路由
    def _route(self, path: str) -> tuple[int, str, Any, str | None]:
        server = cast(PanelServer, self.server)
        agg = server.aggregator()
        if path == "/":
            return 301, "text/plain; charset=utf-8", "moved", "/flow"
        if path in PAGE_PATHS or _TASK_PATH_RE.match(path):
            return 200, STATIC_FILES["index.html"], _static_bytes("index.html"), None
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            if name in STATIC_FILES:
                return 200, STATIC_FILES[name], _static_bytes(name), None
            return 404, _JSON, {"error": "not_found"}, None
        if path == "/api/meta":
            return 200, _JSON, agg.meta(), None
        if path == "/api/summary":
            return 200, _JSON, agg.summary(), None
        if path == "/api/flow":
            return 200, _JSON, agg.flow(), None
        if path == "/api/tasks":
            return 200, _JSON, agg.summary()["tasks"], None
        m = _API_TIMELINE_RE.match(path)
        if m:
            task_id = m.group(1)
            payload = agg.timeline(task_id)
            if payload is None:
                return 404, _JSON, {"error": "unknown_task"}, None
            return 200, _JSON, payload, None
        return 404, _JSON, {"error": "not_found"}, None


def make_server(source: PanelSource, workflow: dict[str, Any], host: str, port: int) -> PanelServer:
    addr = validate_host(host)
    return PanelServer((addr, int(port)), source, workflow)


def run_panel(
    root: Path | None,
    *,
    examples: bool = False,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> int:
    """启动面板服务；返回进程退出码（0 正常退出 / 2 地址或端口不可用）。"""
    addr = validate_host(host)
    source = resolve_source(examples=examples, root=Path(root) if root is not None else None)
    bundle_root = None if examples else (Path(root) if root is not None else None)
    workflow = load_bundle(bundle_root).workflow
    try:
        server = make_server(source, workflow, addr, int(port))
    except (OSError, OverflowError, ValueError) as exc:
        # S3 修复：OSError=端口占用/权限、OverflowError=端口超 u16 范围、
        # ValueError=端口非法——统一友好报错，失败方向均为关闭（不监听）。
        print(f"无法监听 {addr}:{port}（地址或端口不可用：{exc}）")
        return 2
    assigned_port = int(server.server_address[1])
    url = f"http://{addr}:{assigned_port}/"
    print(f"chaos panel → {url}")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass  # 打不开浏览器只打印 URL（需求 8 节）
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
