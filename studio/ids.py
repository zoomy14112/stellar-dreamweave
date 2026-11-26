"""项目、运行与时间标识。"""

from __future__ import annotations

import secrets
from datetime import datetime


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def new_project_id(mode: str) -> str:
    safe_mode = "".join(char for char in mode if char.isalnum() or char in "-_") or "wish"
    return f"{_stamp()}_{safe_mode}_{secrets.token_hex(2)}"


def new_run_id(role: str) -> str:
    safe_role = "".join(char for char in role if char.isalnum() or char in "-_") or "agent"
    return f"run_{_stamp()}_{safe_role}_{secrets.token_hex(2)}"
