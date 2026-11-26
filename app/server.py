"""本地 HTTP 服务：静态前端、健康检查、统一错误与安全头。

P0 只有 `/api/health` 一个 API；后续项目/任务/SSE 路由都挂在这里。
"""

from __future__ import annotations

import json
import logging
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from app.errors import ApiError, error_payload, new_request_id
from app.routes import (
    STATIC_PREFIXES,
    content_type_for,
    health_payload,
    list_projects,
    project_chat,
    project_context,
    project_decisions,
    project_manuscript,
    project_quality,
    project_summary,
)
from app.security import SecurityError, safe_join
from app.settings import Settings

LOGGER = logging.getLogger("stellar.server")

CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class AppHandler(BaseHTTPRequestHandler):
    server_version = "StellarDreamweave/0.1"
    protocol_version = "HTTP/1.1"

    settings: Settings
    mock: bool = False
    web_root: Path

    # -- 请求入口 ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        self._handle(head=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(head=True)

    def _handle(self, *, head: bool) -> None:
        request_id = new_request_id()
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path or "/")

            if path == "/api/health":
                payload = health_payload(
                    self.settings,
                    mock=self.mock,
                    port=int(self.server.server_address[1]),
                )
                self._send_json(200, payload, head=head)
                return

            if path == "/api/projects":
                self._send_json(
                    200,
                    {"ok": True, "data": list_projects(self.settings)},
                    head=head,
                )
                return

            if path.startswith("/api/projects/"):
                self._handle_project(path, head=head)
                return

            if path.startswith("/api/"):
                self._send_json(
                    404,
                    error_payload(
                        "NOT_FOUND",
                        f"未知 API：{path}",
                        request_id=request_id,
                    ),
                    head=head,
                )
                return

            if path in {"/", "/index.html"}:
                self._serve_static("index.html", head=head)
                return

            if path in {"/inspect", "/inspect.html"}:
                self._serve_static("inspect.html", head=head)
                return

            if path == "/favicon.ico":
                self._send_bytes(204, b"", "image/x-icon", head=head)
                return

            if path.startswith(STATIC_PREFIXES):
                self._serve_static(path.lstrip("/"), head=head)
                return

            self._send_json(
                404,
                error_payload("NOT_FOUND", "页面不存在", request_id=request_id),
                head=head,
            )
        except SecurityError:
            self._send_json(
                404,
                error_payload("NOT_FOUND", "文件不存在", request_id=request_id),
                head=head,
            )
        except ApiError as exc:
            self._send_json(
                exc.status,
                error_payload(
                    exc.code,
                    exc.message,
                    hint=exc.hint,
                    request_id=request_id,
                ),
                head=head,
            )
        except Exception:  # noqa: BLE001 - 兜底不能把堆栈发给浏览器
            LOGGER.exception("未处理异常 path=%s request_id=%s", self.path, request_id)
            self._send_json(
                500,
                error_payload(
                    "INTERNAL_ERROR",
                    "服务器内部错误",
                    hint="查看服务端日志",
                    request_id=request_id,
                ),
                head=head,
            )

    def _handle_project(self, path: str, *, head: bool) -> None:
        parts = [part for part in path.strip("/").split("/") if part]
        if len(parts) < 3 or len(parts) > 4:
            raise ApiError("NOT_FOUND", "项目 API 路径不合法", status=404)
        project_id = parts[2]
        sub = parts[3] if len(parts) > 3 else ""
        if sub == "":
            data = project_summary(self.settings, project_id)
        elif sub == "context":
            data = project_context(self.settings, project_id)
        elif sub == "quality":
            data = project_quality(self.settings, project_id)
        elif sub == "manuscript":
            data = project_manuscript(self.settings, project_id)
        elif sub == "chat":
            data = project_chat(self.settings, project_id)
        elif sub == "decisions":
            data = project_decisions(self.settings, project_id)
        else:
            raise ApiError("NOT_FOUND", f"未知项目 API：{path}", status=404)
        self._send_json(200, {"ok": True, "data": data}, head=head)

    # -- 静态文件 ------------------------------------------------------
    def _serve_static(self, relative: str, *, head: bool) -> None:
        try:
            path = safe_join(self.web_root, relative)
        except SecurityError:
            raise
        if not path.is_file():
            raise SecurityError("文件不存在")
        data = path.read_bytes()
        content_type = content_type_for(path)
        extra: dict[str, str] = {}
        if content_type.startswith("text/html"):
            extra["Cache-Control"] = "no-store"
            extra["Content-Security-Policy"] = CSP
        else:
            extra["Cache-Control"] = "no-cache"
        self._send_bytes(200, data, content_type, head=head, extra=extra)

    # -- 响应工具 ------------------------------------------------------
    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        head: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            body,
            "application/json; charset=utf-8",
            head=head,
            extra={"Cache-Control": "no-store"},
        )

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        head: bool = False,
        extra: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head and body:
            self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        LOGGER.info("%s - %s", self.address_string(), fmt % args)


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_server(
    settings: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
    mock: bool | None = None,
) -> AppServer:
    """创建但尚未启动的服务器；测试可用 port=0 取随机端口。"""
    bound_host = settings.host if host is None else host
    bound_port = settings.port if port is None else int(port)
    use_mock = settings.mock if mock is None else bool(mock)

    handler = type(
        "BoundAppHandler",
        (AppHandler,),
        {
            "settings": settings,
            "mock": use_mock,
            "web_root": settings.web_root,
        },
    )
    return AppServer((bound_host, bound_port), handler)


def serve(
    server: AppServer,
    *,
    open_browser: bool = True,
    url: str | None = None,
) -> None:
    host, port = server.server_address[:2]
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else str(host)
    target = url or f"http://{display_host}:{port}/"
    print()
    print("  星辰织影 / Stellar Dreamweave")
    print(f"  P0 骨架 · {target}")
    print("  按 Ctrl+C 停止")
    print()
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(target)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
