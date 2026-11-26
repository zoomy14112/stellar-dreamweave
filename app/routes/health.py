"""`/api/health` 的响应构造：只暴露配置是否存在，不暴露密钥。"""

from __future__ import annotations

import platform
from datetime import datetime
from typing import Any

from app import APP_NAME, APP_NAME_EN, PHASE, __version__
from app.settings import Settings


def health_payload(settings: Settings, *, mock: bool, port: int) -> dict[str, Any]:
    config = settings.public()
    config["app"] = {
        **config.get("app", {}),
        "port": int(port),
        "mock": bool(mock),
    }
    return {
        "ok": True,
        "data": {
            "name": APP_NAME,
            "name_en": APP_NAME_EN,
            "version": __version__,
            "phase": PHASE,
            "mock": bool(mock),
            "python": platform.python_version(),
            "platform": platform.system(),
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "config": config,
            "missing_keys": settings.missing(),
        },
    }
