"""路径与输入的安全边界。

P0 阶段只做静态文件与后续文件工具共用的路径沙箱；所有路径都必须落在
允许的根目录内，且字面量里的 ``..``、绝对路径、空字节一律拒绝。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote


class SecurityError(ValueError):
    """路径或输入越界。"""


def safe_join(root: Path, relative: str) -> Path:
    """把 URL/工具传入的相对路径安全地拼到 root 下。

    规则：
    - 拒绝空路径、绝对路径、空字节；
    - 先做一次 URL 解码，再按 ``/`` 拆分，任何 ``..`` 段直接拒绝；
    - resolve 后必须仍在 root 内（覆盖符号链接逃逸与 Windows 盘符）。
    """
    raw = unquote(str(relative or "")).replace("\\", "/")
    if not raw:
        raise SecurityError("路径不能为空")
    if "\x00" in raw:
        raise SecurityError("路径包含空字节")
    if raw.startswith("/"):
        raise SecurityError("不允许绝对路径")

    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise SecurityError("不允许使用 .. 访问上级目录")

    candidate = (root / Path(*parts)).resolve()
    root_resolved = root.resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise SecurityError("路径越出了允许的根目录")
    return candidate


def require_file(root: Path, relative: str) -> Path:
    """安全拼接后要求目标是一个普通文件。"""
    path = safe_join(root, relative)
    if not path.is_file():
        raise SecurityError("文件不存在")
    return path
