"""统一的 API 错误结构与请求号。"""

from __future__ import annotations

import uuid
from typing import Any


class ApiError(Exception):
    """可预期的 API 错误；由服务器转换成统一错误响应。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.hint = hint


def new_request_id() -> str:
    return "req_" + uuid.uuid4().hex[:12]


def error_payload(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """构造统一的错误响应体；不包含堆栈或密钥。"""
    return {
        "ok": False,
        "error": {
            "code": code,
            "message": message,
            "hint": hint,
            "request_id": request_id or new_request_id(),
        },
    }
