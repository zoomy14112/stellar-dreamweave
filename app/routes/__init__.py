"""HTTP 路由的纯逻辑片段；服务器负责 I/O。"""

from .health import health_payload
from .projects import (
    list_projects,
    project_chat,
    project_context,
    project_decisions,
    project_manuscript,
    project_quality,
    project_summary,
)
from .static import STATIC_PREFIXES, content_type_for

__all__ = [
    "STATIC_PREFIXES",
    "content_type_for",
    "health_payload",
    "list_projects",
    "project_chat",
    "project_context",
    "project_decisions",
    "project_manuscript",
    "project_quality",
    "project_summary",
]
