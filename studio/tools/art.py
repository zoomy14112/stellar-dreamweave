"""作画工具：把 VN 脚本变成背景、立绘与 CG 资产。

真实模式走 `ImageRouter`（GPT 主用 + 方舟备用 + 占位）；
Mock 模式直接写占位 PNG，不调用任何外部服务。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from studio.pipeline.cancel import PipelineCancelled
from studio.tools.image import ImageError
from studio.tools.image_router import build_image_router
from studio.vn.script import VNError

PLACEHOLDER_PNG = __import__("base64").b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n0kAAAAASUVORK5CYII="
)


def _clean(value: Any, limit: int = 1600) -> str:
    return " ".join(str(value or "").split())[:limit]


def _style_suffix(bible: Any) -> str:
    style = getattr(bible, "style", {}) or {}
    bits = [
        str(style.get("label") or ""),
        str(style.get("diction") or ""),
        "、".join(str(item) for item in style.get("imagery") or []),
        "统一画风，构图稳定，no text, no watermark, no signature, no extra limbs",
    ]
    return "；".join(bit for bit in bits if bit)


def _appearance(card: Mapping[str, Any]) -> str:
    appearance = card.get("appearance") or {}
    if isinstance(appearance, Mapping):
        bits = [f"{key}: {value}" for key, value in appearance.items() if value]
        if bits:
            return "；".join(str(bit) for bit in bits)
    return "外观以人物卡为准"


def _tier_limits(tier: str) -> tuple[int, int]:
    return {"preview": (2, 2), "standard": (8, 8), "full": (40, 40)}.get(str(tier), (8, 8))


def collect_assets(script: Mapping[str, Any], bible: Any, *, tier: str = "standard") -> list[dict[str, Any]]:
    backgrounds: dict[str, dict[str, Any]] = {}
    characters: dict[str, dict[str, Any]] = {}
    cards = {str(item.get("id")): item for item in getattr(bible, "characters", []) or []}
    suffix = _style_suffix(bible)
    for scene in script.get("scenes") or []:
        background = str(scene.get("background") or "")
        if background and background not in backgrounds:
            context = " ".join(
                str(step.get("text") or "")
                for step in scene.get("steps") or []
                if step.get("type") == "narration"
            )[:800]
            backgrounds[background] = {
                "id": background,
                "kind": "background",
                "scene_id": scene.get("id"),
                "prompt": _clean(
                    f"视觉小说场景背景，{scene.get('title') or ''}。{context}。{suffix}"
                ),
                "size": "1536x1024",
                "background": "opaque",
            }
        for step in scene.get("steps") or []:
            if step.get("type") == "show" and step.get("character"):
                cid = str(step["character"])
                if cid in characters:
                    continue
                card = cards.get(cid, {})
                characters[cid] = {
                    "id": f"characters/{cid}.png",
                    "kind": "character",
                    "character_id": cid,
                    "prompt": _clean(
                        f"视觉小说角色立绘，{card.get('name') or cid}，{_appearance(card)}；"
                        "全身或半身，正面，表情自然，透明背景；" + suffix
                    ),
                    "size": "1024x1536",
                    "background": "transparent",
                }
    background_limit, character_limit = _tier_limits(tier)
    return list(backgrounds.values())[:background_limit] + list(characters.values())[:character_limit]


class ArtService:
    def __init__(
        self,
        settings: Any = None,
        *,
        mock: bool = False,
        router: Any = None,
    ) -> None:
        configured = bool(
            settings
            and settings.public().get("image", {}).get("configured")
        )
        self.mock = bool(mock or settings is None or not configured)
        self.router = None if self.mock else (router or build_image_router(settings))

    def _write_placeholder(self, project: Any, relative: str) -> None:
        project.write_bytes(f"assets/{relative}", PLACEHOLDER_PNG)

    def generate_assets(
        self,
        project: Any,
        script: dict[str, Any],
        bible: Any,
        *,
        tier: str = "standard",
        on_event: Any = None,
    ) -> dict[str, Any]:
        assets = collect_assets(script, bible, tier=tier)
        previous = project.read_json("vn/assets_manifest.json", {}) or {}
        previous_assets = {
            str(item.get("id")): item
            for item in previous.get("assets", [])
            if isinstance(item, dict)
        }
        manifest: list[dict[str, Any]] = []
        generated = 0
        for index, asset in enumerate(assets, 1):
            relative = str(asset["id"])
            digest = prompt_hash(str(asset.get("prompt") or ""))
            cached = previous_assets.get(relative)
            cached_file = project.path(f"assets/{relative}")
            if (
                not self.mock
                and cached
                and cached.get("status") in {"ok", "cached"}
                and (
                    cached.get("prompt_hash") == digest
                    or cached.get("prompt") == asset.get("prompt")
                )
                and cached_file.is_file()
                and cached_file.stat().st_size > 1000
            ):
                manifest.append(
                    {
                        **cached,
                        "status": "cached",
                        "file": f"assets/{relative}",
                    }
                )
                if on_event is not None:
                    try:
                        on_event("art", f"资产 {index}/{len(assets)}：cached", {"asset": relative, "status": "cached"})
                    except PipelineCancelled:
                        raise
                    except Exception:  # noqa: BLE001
                        pass
                continue
            if self.mock:
                self._write_placeholder(project, relative)
                manifest.append(
                    {
                        **{key: asset[key] for key in ("id", "kind", "prompt", "size")},
                        "prompt_hash": digest,
                        "provider": "mock-placeholder",
                        "status": "placeholder",
                        "file": f"assets/{relative}",
                        "bytes": len(PLACEHOLDER_PNG),
                    }
                )
            else:
                try:
                    result = self.router.generate(
                        asset["prompt"],
                        size=asset.get("size"),
                        background=asset.get("background"),
                        output_format="png",
                        watermark=False,
                    )
                    project.write_bytes(f"assets/{relative}", result.data)
                    manifest.append(
                        {
                            **{key: asset[key] for key in ("id", "kind", "prompt", "size")},
                            "prompt_hash": digest,
                            "provider": result.provider,
                            "model": result.model,
                            "status": result.status,
                            "file": f"assets/{relative}",
                            "bytes": len(result.data),
                            "latency_ms": result.latency_ms,
                            "fallback_from": result.fallback_from,
                            "degraded": list(result.degraded),
                        }
                    )
                    if result.status == "ok":
                        generated += 1
                except ImageError as exc:
                    self._write_placeholder(project, relative)
                    manifest.append(
                        {
                            **{key: asset[key] for key in ("id", "kind", "prompt", "size")},
                            "prompt_hash": digest,
                            "provider": exc.provider,
                            "status": "placeholder",
                            "error": exc.code,
                            "message": exc.message,
                            "file": f"assets/{relative}",
                            "bytes": len(PLACEHOLDER_PNG),
                        }
                    )
            if on_event is not None:
                try:
                    on_event(
                        "art",
                        f"资产 {index}/{len(assets)}：{asset['kind']}",
                        {"asset": relative, "status": manifest[-1]["status"]},
                    )
                except PipelineCancelled:
                    raise
                except Exception:  # noqa: BLE001
                    pass
        project.write_json(
            "vn/assets_manifest.json",
            {
                "schema_version": 1,
                "tier": tier,
                "assets": manifest,
                "count": len(manifest),
                "missing": [
                    item["id"] for item in manifest if item.get("status") == "placeholder"
                ],
            },
        )
        if not self.mock and generated:
            project.add_cost("images", generated)
        return {"assets": manifest, "count": len(manifest), "generated": generated}


    def regenerate(self, project: Any, script: dict[str, Any], bible: Any, asset_id: str) -> dict[str, Any]:
        """单资产重绘：只生成目标资产，更新 assets_manifest。"""
        target = str(asset_id or "")
        assets = collect_assets(script, bible, tier="full")
        asset = next((item for item in assets if str(item.get("id")) == target), None)
        if asset is None:
            raise VNError(f"资产不存在：{target}")
        relative = str(asset["id"])
        digest = prompt_hash(str(asset.get("prompt") or ""))
        record: dict[str, Any] = {
            **{key: asset[key] for key in ("id", "kind", "prompt", "size")},
            "prompt_hash": digest,
            "file": f"assets/{relative}",
        }
        if self.mock:
            self._write_placeholder(project, relative)
            record.update({"provider": "mock-placeholder", "status": "placeholder", "bytes": len(PLACEHOLDER_PNG)})
        else:
            try:
                result = self.router.generate(
                    asset["prompt"],
                    size=asset.get("size"),
                    background=asset.get("background"),
                    output_format="png",
                    watermark=False,
                )
                project.write_bytes(f"assets/{relative}", result.data)
                record.update(
                    {
                        "provider": result.provider,
                        "model": result.model,
                        "status": result.status,
                        "bytes": len(result.data),
                        "latency_ms": result.latency_ms,
                        "fallback_from": result.fallback_from,
                        "degraded": list(result.degraded),
                    }
                )
                if result.status == "ok":
                    project.add_cost("images", 1)
            except ImageError as exc:
                self._write_placeholder(project, relative)
                record.update(
                    {
                        "provider": exc.provider,
                        "status": "placeholder",
                        "error": exc.code,
                        "message": exc.message,
                        "bytes": len(PLACEHOLDER_PNG),
                    }
                )
        manifest = project.read_json("vn/assets_manifest.json", {}) or {}
        items = [item for item in manifest.get("assets", []) if isinstance(item, dict)]
        replaced = False
        for index, item in enumerate(items):
            if str(item.get("id")) == target:
                items[index] = record
                replaced = True
                break
        if not replaced:
            items.append(record)
        manifest.update(
            {
                "schema_version": 1,
                "assets": items,
                "count": len(items),
                "missing": [item["id"] for item in items if item.get("status") == "placeholder"],
            }
        )
        project.write_json("vn/assets_manifest.json", manifest)
        return record


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(str(prompt).encode("utf-8")).hexdigest()[:16]
