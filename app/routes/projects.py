"""只读项目检查器 API：项目列表、质量、上下文清单、正文、对话与决策。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.errors import ApiError
from app.settings import Settings
from studio.memory.chat import ChatSession
from studio.memory.project import Project, ProjectError

PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def projects_root(settings: Settings) -> Path:
    return Path(settings.data_root) / "projects"


def _project(settings: Settings, project_id: str) -> Project:
    if not PROJECT_ID_RE.match(str(project_id or "")):
        raise ApiError("BAD_PROJECT_ID", "项目 ID 非法", status=400)
    try:
        return Project.load(project_id, base_root=projects_root(settings))
    except ProjectError as exc:
        raise ApiError(
            "PROJECT_NOT_FOUND",
            f"项目不存在：{project_id}",
            status=404,
            hint=str(exc),
        ) from exc


def list_projects(settings: Settings) -> list[dict[str, Any]]:
    return Project.list_projects(base_root=projects_root(settings))


def _read_jsonl(project: Project, relative: str, limit: int = 50) -> list[dict[str, Any]]:
    path = project.path(relative)
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                items.append(value)
    except OSError:
        return []
    return items[-limit:]


def project_summary(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    data = project.data
    quality = project.read_json("quality.json", {}) or {}
    chat = ChatSession(project).history(limit=500)
    return {
        "project": {
            "id": data.get("id"),
            "title": data.get("title"),
            "mode": data.get("mode"),
            "status": data.get("status"),
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "params": data.get("params"),
            "stages": data.get("stages"),
            "cost": data.get("cost"),
        },
        "quality": {
            "verdict": quality.get("verdict"),
            "score": quality.get("score"),
            "summary": quality.get("summary"),
            "stats": quality.get("stats"),
            "chapters": quality.get("chapters", []),
        }
        if quality
        else None,
        "decisions": project.load_decisions()[-30:],
        "clarification": project.read_json("state/clarification.json", {}) or None,
        "canon_updates": _read_jsonl(project, "bible/canon_updates.jsonl", limit=30),
        "chat_count": len(chat),
    }


def project_context(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    manifests: list[dict[str, Any]] = []
    logs = project.path("logs")
    if logs.is_dir():
        for path in sorted(logs.glob("context_*.json")):
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(manifest, dict):
                continue
            run_id = path.stem[len("context_") :] if path.stem.startswith("context_") else path.stem
            manifests.append({"run_id": run_id, "manifest": manifest})
    manifests = manifests[-200:]
    return {"project_id": project_id, "count": len(manifests), "manifests": manifests}


def project_quality(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    quality = project.read_json("quality.json", None)
    markdown = ""
    path = project.path("quality.md")
    if path.is_file():
        try:
            markdown = path.read_text(encoding="utf-8")
        except OSError:
            markdown = ""
    return {"project_id": project_id, "quality": quality, "markdown": markdown}


def project_manuscript(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    full_path = project.path("manuscript/full.md")
    full_text = full_path.read_text(encoding="utf-8") if full_path.is_file() else ""
    chapters: list[dict[str, Any]] = []
    for path in sorted(project.path("manuscript").glob("chapter_*.md")):
        try:
            chapters.append(
                {
                    "name": path.name,
                    "text": path.read_text(encoding="utf-8"),
                }
            )
        except OSError:
            continue
    return {
        "project_id": project_id,
        "title": project.data.get("title"),
        "full_text": full_text,
        "chapters": chapters,
    }


def project_chat(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    messages = ChatSession(project).history(limit=200)
    return {
        "project_id": project_id,
        "messages": [message.to_dict() for message in messages],
    }


def project_decisions(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    return {
        "project_id": project_id,
        "decisions": project.load_decisions(),
        "clarification": project.read_json("state/clarification.json", None),
        "canon_updates": _read_jsonl(project, "bible/canon_updates.jsonl", limit=200),
    }
