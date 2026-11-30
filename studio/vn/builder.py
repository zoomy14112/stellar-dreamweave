"""视觉小说构建器：把脚本 + 资源构建成可双击的离线 HTML。"""

from __future__ import annotations

import base64
import html
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping

from studio.vn.script import (
    VNError,
    assert_valid,
    safe_json_for_html,
    script_stats,
    validate_script,
)

PLAYER_TEMPLATE = Path(__file__).with_name("player_template.html")
MAX_SINGLE_FILE_BYTES = 30 * 1024 * 1024
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n0kAAAAASUVORK5CYII="
)


def _asset_refs(script: Mapping[str, Any]) -> Iterable[str]:
    for scene in script.get("scenes") or []:
        if not isinstance(scene, Mapping):
            continue
        if scene.get("background"):
            yield str(scene["background"])
        if scene.get("bgm"):
            yield str(scene["bgm"])
        for step in scene.get("steps") or []:
            if not isinstance(step, Mapping):
                continue
            for key in ("asset", "audio", "sprite"):
                if step.get(key):
                    yield str(step[key])
    for character_id, character in (script.get("characters") or {}).items():
        if isinstance(character, Mapping):
            yield str(character.get("sprite") or f"characters/{character_id}.png")


def _safe_relpath(value: str) -> str:
    raw = str(value or "").replace("\\", "/").lstrip("/")
    if not raw or "\x00" in raw or any(part == ".." for part in raw.split("/")):
        raise VNError(f"资源路径非法：{value!r}")
    return raw


def _placeholder_for(relative: str) -> bytes:
    if relative.lower().endswith(".svg"):
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" '
            'viewBox="0 0 1280 720"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" stop-color="#1c1916"/><stop offset="1" stop-color="#3a2a22"/>'
            "</linearGradient></defs><rect width=\"1280\" height=\"720\" fill=\"url(#g)\"/>"
            '<text x="50%" y="50%" fill="#d7b06a" fill-opacity="0.55" '
            'font-family="serif" font-size="34" text-anchor="middle">MISSING ASSET</text></svg>'
        ).encode("utf-8")
    return PLACEHOLDER_PNG


def _copy_or_placeholder(source_root: Path, target_root: Path, relative: str) -> dict[str, Any]:
    relative = _safe_relpath(relative)
    target = target_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    source = source_root / relative
    if source.is_file():
        shutil.copyfile(source, target)
        return {"path": relative, "status": "ok", "bytes": target.stat().st_size}
    data = _placeholder_for(relative)
    target.write_bytes(data)
    return {"path": relative, "status": "placeholder", "bytes": len(data)}


def _data_uri(path: Path) -> str:
    suffix = path.suffix.lower()
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".webm": "audio/webm",
    }.get(suffix, "application/octet-stream")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _single_file_script(script: Mapping[str, Any], vn_dir: Path) -> tuple[dict[str, Any], int]:
    value = json.loads(json.dumps(script, ensure_ascii=False))
    total = 0
    mapping: dict[str, str] = {}

    def convert(ref: str) -> str:
        nonlocal total
        rel = _safe_relpath(ref)
        if rel not in mapping:
            path = vn_dir / "assets" / rel
            if path.is_file():
                total += path.stat().st_size
                mapping[rel] = _data_uri(path)
            else:
                mapping[rel] = ""
        return mapping[rel] or ref

    for scene in value.get("scenes") or []:
        if scene.get("background"):
            scene["background"] = convert(str(scene["background"]))
        if scene.get("bgm"):
            scene["bgm"] = convert(str(scene["bgm"]))
        for step in scene.get("steps") or []:
            for key in ("asset", "audio", "sprite"):
                if step.get(key):
                    step[key] = convert(str(step[key]))
    for character_id, character in (value.get("characters") or {}).items():
        if isinstance(character, dict):
            character["sprite"] = convert(
                str(character.get("sprite") or f"characters/{character_id}.png")
            )
    return value, total


def build_vn(
    project: Any,
    script: dict[str, Any],
    *,
    out_dir: str = "vn",
    source_assets: str = "assets",
    single_file: bool = False,
) -> dict[str, Any]:
    """构建 `vn/`。脚本里的资源路径相对于项目 assets/ 与 vn/assets/。

    缺失资源写本地占位图，不阻塞构建；资源清单记录 placeholder 状态。
    """
    errors = validate_script(script)
    if errors:
        raise VNError("；".join(errors[:20]))
    value = assert_valid(script)
    vn_dir = project.path(out_dir)
    asset_dir = vn_dir / "assets"
    vn_dir.mkdir(parents=True, exist_ok=True)
    # 只重建播放器与资源目录，保留 script.json / assets_manifest / voice_manifest
    for name in ("index.html", "index_single.html"):
        (vn_dir / name).unlink(missing_ok=True)
    if asset_dir.exists():
        shutil.rmtree(asset_dir)
    asset_dir.mkdir(parents=True, exist_ok=True)

    project_root = project.root
    source_roots = [project_root / source_assets, project_root / out_dir / "assets"]
    resources: list[dict[str, Any]] = []
    for ref in sorted(set(_asset_refs(value))):
        relative = _safe_relpath(ref)
        target = asset_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copied = None
        for source_root in source_roots:
            source = source_root / relative
            if source.is_file():
                shutil.copyfile(source, target)
                copied = {"path": relative, "status": "ok", "bytes": target.stat().st_size}
                break
        if copied is None:
            data = _placeholder_for(relative)
            target.write_bytes(data)
            copied = {"path": relative, "status": "placeholder", "bytes": len(data)}
        resources.append(copied)

    project.write_json(f"{out_dir}/script.json", value)
    project.write_json(
        f"{out_dir}/assets.json",
        {
            "schema_version": 1,
            "resources": resources,
            "missing": [item["path"] for item in resources if item["status"] != "ok"],
        },
    )
    template = PLAYER_TEMPLATE.read_text(encoding="utf-8")
    title = html.escape(str(value.get("meta", {}).get("title") or "未命名视觉小说"))
    player = template.replace("__TITLE__", title).replace(
        "__STORY_JSON__", safe_json_for_html(value)
    )
    project.write_text(f"{out_dir}/index.html", player)
    project.set_artifact("vn", f"{out_dir}/index.html")
    project.set_artifact("vn_script", f"{out_dir}/script.json")

    result = {
        "index": f"{out_dir}/index.html",
        "script": f"{out_dir}/script.json",
        "assets": f"{out_dir}/assets.json",
        "stats": script_stats(value),
        "resources": resources,
        "single_file": None,
    }
    if single_file:
        single_script, total = _single_file_script(value, vn_dir)
        if total > MAX_SINGLE_FILE_BYTES:
            result["single_file"] = {
                "status": "too_large",
                "bytes": total,
                "message": "单文件超过 30 MB，请使用文件夹版本",
            }
        else:
            single_html = template.replace("__TITLE__", title).replace(
                "__STORY_JSON__", safe_json_for_html(single_script)
            )
            project.write_text(f"{out_dir}/index_single.html", single_html)
            result["single_file"] = {
                "status": "ok",
                "path": f"{out_dir}/index_single.html",
                "bytes": total,
            }
    return result


def verify_bundle(project: Any, out_dir: str = "vn") -> dict[str, Any]:
    vn_dir = project.path(out_dir)
    index = vn_dir / "index.html"
    script_path = vn_dir / "script.json"
    errors: list[str] = []
    if not index.is_file():
        errors.append("缺少 index.html")
    if not script_path.is_file():
        errors.append("缺少 script.json")
    if index.is_file():
        text = index.read_text(encoding="utf-8")
        if "window.__STORY__" not in text:
            errors.append("index.html 没有内嵌脚本")
        if "fetch(" in text:
            errors.append("播放器不应依赖 fetch（file:// 会被拦截）")
        if any(token in text for token in ('src="http', "src='http", 'href="http', "href='http", "url(http")):
            errors.append("播放器不应引用外部 URL")
    missing: list[str] = []
    assets_path = vn_dir / "assets.json"
    if assets_path.is_file():
        try:
            manifest = json.loads(assets_path.read_text(encoding="utf-8"))
            missing = list(manifest.get("missing") or [])
        except json.JSONDecodeError:
            errors.append("assets.json 无法解析")
    return {"ok": not errors, "errors": errors, "missing": missing, "dir": str(vn_dir)}


def export_zip(project: Any, out_dir: str = "vn", *, name: str | None = None) -> Path:
    vn_dir = project.path(out_dir)
    if not vn_dir.is_dir():
        raise VNError("视觉小说尚未构建")
    safe_name = "".join(
        char for char in str(name or project.data.get("title") or "vn") if char.isalnum() or char in "_-"
    )[:60] or "vn"
    target = project.path(f"exports/{safe_name}_vn.zip")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(vn_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(vn_dir).as_posix())
    return target


def export_manuscript(project: Any, *, format: str = "md") -> Path:
    text = project.read_text("manuscript/full.md") if project.path("manuscript/full.md").is_file() else ""
    if format == "txt":
        # 去掉 Markdown 标题标记，保留纯文本
        lines = []
        for line in text.splitlines():
            if line.startswith("#"):
                line = line.lstrip("#").strip()
            lines.append(line)
        content = "\n".join(lines).strip() + "\n"
        target = project.path("exports/manuscript.txt")
    else:
        content = text
        target = project.path("exports/manuscript.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target
