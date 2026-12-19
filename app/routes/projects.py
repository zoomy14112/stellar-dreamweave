"""项目 API：列表、摘要、质量、上下文、正文、对话、圣经、VN、成本、导出与编辑。"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from app.errors import ApiError
from app.settings import Settings
from studio.contracts import Bible
from studio.memory.chat import ChatSession
from studio.memory.project import Project, ProjectError
from studio.validators.rules import validate_bible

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



def _summary_vn(project: Project) -> dict[str, Any] | None:
    """摘要里带上剧本与监督结论，确认卡片无需再取一次 /vn。"""
    build = _public_vn_build(project.read_json("vn/build.json", None))
    script = project.read_json("vn/script.json", None)
    review = project.read_json("review/vn_script.json", None)
    if not isinstance(review, dict):
        review = project.read_json("vn/supervisor_review.json", None)
    index = "vn/index.html" if project.path("vn/index.html").is_file() else None
    if build is None and script is None and review is None and index is None:
        return None
    return {
        "script": script if isinstance(script, dict) else None,
        "review": review if isinstance(review, dict) else None,
        "build": build,
        "index": index,
        "play_url": f"/vn/{project.data.get('id')}/index.html" if index else None,
    }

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
        "has_manuscript": bool(
            project.path("manuscript/cleaned.md").is_file()
            or project.path("manuscript/full.md").is_file()
            or project.path("manuscript/original.md").is_file()
            or project.path("continuation/full.md").is_file()
        ),
        "bible_title": (project.read_json("bible/bible.json", {}) or {}).get("title")
        if isinstance(project.read_json("bible/bible.json", {}), dict)
        else None,
        "vn": _summary_vn(project),
        "profile": data.get("profile"),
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
    full_path = project.path("manuscript/cleaned.md")
    if not full_path.is_file():
        for fallback in ("manuscript/full.md", "manuscript/original.md", "continuation/full.md"):
            candidate = project.path(fallback)
            if candidate.is_file():
                full_path = candidate
                break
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


def project_bible(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    value = project.read_json("bible/bible.json", None)
    return {"project_id": project_id, "bible": value}


def save_bible(settings: Settings, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
    project = _project(settings, project_id)
    value = body.get("bible")
    if not isinstance(value, dict):
        raise ApiError("BAD_BIBLE", "bible 必须是对象", status=400)
    try:
        bible = Bible.from_dict(value)
    except Exception as exc:  # noqa: BLE001
        raise ApiError("BAD_BIBLE", f"圣经格式错误：{exc}", status=400) from exc
    bible = project.save_bible(bible)
    issues = [issue.to_dict() for issue in validate_bible(bible)]
    stale = mark_stale(project, reason="bible_edited")
    return {"bible": bible.to_dict(), "issues": issues, "stale": stale}


def mark_stale(project: Project, *, reason: str = "") -> list[str]:
    chapters = []
    for path in sorted(project.path("manuscript").glob("chapter_*.md")):
        chapters.append(path.stem)
    project.write_json("state/stale.json", {"reason": reason, "chapters": chapters})
    flags = project.data.setdefault("flags", {})
    flags["stale"] = chapters
    project.save()
    return chapters


def save_chapter(settings: Settings, project_id: str, chapter: str, body: dict[str, Any]) -> dict[str, Any]:
    project = _project(settings, project_id)
    name = str(chapter or "").strip().replace("\\", "/").split("/")[-1]
    if not re.fullmatch(r"chapter_\d{2,3}\.md", name):
        raise ApiError("BAD_CHAPTER", "章节名必须是 chapter_XX.md", status=400)
    text = body.get("text")
    if not isinstance(text, str):
        raise ApiError("BAD_TEXT", "text 必须是字符串", status=400)
    if len(text) > 200_000:
        raise ApiError("TEXT_TOO_LARGE", "章节文本过大", status=413)
    project.write_text(f"manuscript/{name}", text)
    stale = mark_stale(project, reason=f"chapter_edited:{name}")
    return {"chapter": name, "chars": len(text), "stale": stale}


def delete_project(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    root = project.root.resolve()
    base = projects_root(settings).resolve()
    if base not in root.parents:
        raise ApiError("BAD_PROJECT", "项目路径越界", status=400)
    shutil.rmtree(root)
    return {"deleted": project_id}


def _public_vn_build(build: Any) -> Any:
    if not isinstance(build, dict):
        return build
    value = dict(build)
    verify = value.get("verify")
    if isinstance(verify, dict):
        value["verify"] = {**verify, "dir": "vn"}
    return value


def project_vn(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    script = project.read_json("vn/script.json", None)
    build = _public_vn_build(project.read_json("vn/build.json", None))
    assets = project.read_json("vn/assets.json", None)
    art = project.read_json("vn/assets_manifest.json", None)
    voice = project.read_json("vn/voice_manifest.json", None)
    review = project.read_json("review/vn_script.json", None)
    if not isinstance(review, dict):
        review = project.read_json("vn/supervisor_review.json", None)
    return {
        "project_id": project_id,
        "script": script,
        "build": build,
        "review": review if isinstance(review, dict) else None,
        "assets": assets,
        "art": art,
        "voice": voice,
        "index": "vn/index.html" if project.path("vn/index.html").is_file() else None,
        "play_url": f"/vn/{project_id}/index.html" if project.path("vn/index.html").is_file() else None,
    }


def project_cost(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    return {
        "project_id": project_id,
        "cost": project.data.get("cost", {}),
        "stages": project.data.get("stages", {}),
        "budget": {
            "text_calls": 60,
            "images": 20,
            "tts_chars": 20000,
            "searches": 20,
        },
    }


def project_sources(settings: Settings, project_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    bible = project.read_json("bible/bible.json", {}) or {}
    return {
        "project_id": project_id,
        "research": bible.get("research", []) if isinstance(bible, dict) else [],
    }


def export_project(settings: Settings, project_id: str, fmt: str = "md") -> dict[str, Any]:
    project = _project(settings, project_id)
    fmt = str(fmt or "md").lower()
    if fmt in {"md", "txt"}:
        from studio.vn.builder import export_manuscript

        target = export_manuscript(project, format=fmt)
        return {"format": fmt, "path": str(target.relative_to(project.root)), "bytes": target.stat().st_size}
    if fmt != "zip":
        raise ApiError("BAD_FORMAT", "format 只能是 md/txt/zip", status=400)
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", str(project.data.get("title") or "project"))[:40] or "project"
    target = project.path(f"exports/{safe_title}.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    include = ["project.json", "quality.md", "quality.json", "manuscript", "bible", "vn", "state/decisions.json"]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative in include:
            source = project.path(relative)
            if source.is_file():
                archive.write(source, relative)
            elif source.is_dir():
                for path in sorted(source.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(project.root).as_posix())
    return {"format": "zip", "path": str(target.relative_to(project.root)), "bytes": target.stat().st_size}


def project_context_manifest(settings: Settings, project_id: str, run_id: str) -> dict[str, Any]:
    project = _project(settings, project_id)
    name = str(run_id or "").strip().replace("\\", "/").split("/")[-1]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", name):
        raise ApiError("BAD_RUN_ID", "run_id 非法", status=400)
    manifest = project.read_json(f"logs/context_{name}.json", None)
    if manifest is None:
        raise ApiError("CONTEXT_NOT_FOUND", f"上下文清单不存在：{name}", status=404)
    return {"project_id": project_id, "run_id": name, "manifest": manifest}
