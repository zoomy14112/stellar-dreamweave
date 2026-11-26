"""HTTP 路由的纯逻辑片段；服务器负责 I/O。"""

from .health import health_payload
from .static import STATIC_PREFIXES, content_type_for

__all__ = ["STATIC_PREFIXES", "content_type_for", "health_payload"]
