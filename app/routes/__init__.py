"""HTTP 路由的纯逻辑片段；服务器负责 I/O。"""

from .catalog import (
    get_profile,
    profiles_payload,
    save_profile,
    skills_payload,
    styles_payload,
)
from .health import health_payload
from .projects import (
    delete_project,
    export_project,
    list_projects,
    mark_stale,
    project_bible,
    project_chat,
    project_context,
    project_context_manifest,
    project_cost,
    project_decisions,
    project_manuscript,
    project_quality,
    project_sources,
    project_summary,
    project_vn,
    save_bible,
    save_chapter,
)
from .runners import create_project, start_job
from .settings import (
    apply_env,
    preview_env,
    save_settings,
    settings_payload,
    test_connections,
)
from .static import STATIC_PREFIXES, content_type_for

__all__ = [
    "STATIC_PREFIXES",
    "apply_env",
    "content_type_for",
    "create_project",
    "delete_project",
    "export_project",
    "get_profile",
    "health_payload",
    "list_projects",
    "mark_stale",
    "preview_env",
    "profiles_payload",
    "project_bible",
    "project_chat",
    "project_context",
    "project_context_manifest",
    "project_cost",
    "project_decisions",
    "project_manuscript",
    "project_quality",
    "project_sources",
    "project_summary",
    "project_vn",
    "save_bible",
    "save_chapter",
    "save_profile",
    "save_settings",
    "settings_payload",
    "skills_payload",
    "start_job",
    "styles_payload",
    "test_connections",
]
