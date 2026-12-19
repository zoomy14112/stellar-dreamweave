"""配音工具：选角、文本清洗、缓存与音频清单。"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping

from studio.pipeline.cancel import PipelineCancelled
from studio.tools.tts import TTSClient, TTSError, is_mp3

VOICE_POOL = ["claire", "alex", "benjamin", "anna", "david", "emma"]
NARRATION_VOICE = "claire"


def clean_speech(text: str, *, limit: int = 450) -> str:
    value = str(text or "")
    value = re.sub(r"（[^）]{0,80}）", "", value)
    value = re.sub(r"\([^)]{0,80}\)", "", value)
    value = re.sub(r"[*_`#>\[\]（）()]", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit]


def _voice_for(card: Mapping[str, Any], index: int) -> dict[str, Any]:
    voice = card.get("voice") if isinstance(card.get("voice"), Mapping) else {}
    voice_id = str(voice.get("voice_id") or "").strip() or VOICE_POOL[index % len(VOICE_POOL)]
    return {
        "voice_id": voice_id,
        "model": str(voice.get("model") or "1"),
        "speed": float(voice.get("speed") or 1.0),
        "gain": float(voice.get("gain") or 0.0),
    }


def build_cast(script: Mapping[str, Any], bible: Any) -> dict[str, Any]:
    cards = {str(item.get("id")): item for item in getattr(bible, "characters", []) or []}
    cast: list[dict[str, Any]] = []
    for index, (cid, info) in enumerate((script.get("characters") or {}).items()):
        card = cards.get(cid, {"id": cid, "name": info.get("name")})
        chosen = _voice_for(card, index)
        gender = str(card.get("gender") or "").strip()
        reason = f"按人物卡音色与气质分配（性别：{gender}）" if gender else "按人物卡音色与气质分配"
        cast.append({"character_id": cid, "reason": reason, **chosen})
    return {
        "schema_version": 1,
        "cast": cast,
        "narration": {"voice_id": NARRATION_VOICE, "model": "1", "speed": 1.0, "gain": 0.0},
    }


def _steps(script: Mapping[str, Any]):
    for scene in script.get("scenes") or []:
        for index, step in enumerate(scene.get("steps") or []):
            if step.get("type") in {"dialogue", "narration"} and str(step.get("text") or "").strip():
                yield scene, index, step


class VoiceService:
    def __init__(self, settings: Any = None, *, mock: bool = False, client: TTSClient | None = None) -> None:
        configured = bool(
            settings
            and settings.voice_api_url
            and settings.voice_api_key
            and settings.voice_model_1
        )
        self.mock = bool(mock or settings is None or not configured)
        self.client = None
        if not self.mock:
            self.client = client or TTSClient(
                api_url=settings.voice_api_url,
                api_key=settings.voice_api_key,
                model_1=settings.voice_model_1,
                model_2=settings.voice_model_2,
                timeout=min(float(settings.voice_timeout), 180.0),
            )

    def generate(
        self,
        project: Any,
        script: dict[str, Any],
        bible: Any,
        *,
        mode: str = "key",
        on_event: Any = None,
    ) -> dict[str, Any]:
        mode = str(mode or "key").lower()
        if mode not in {"off", "key", "full"}:
            raise ValueError("voice mode 只能是 off/key/full")
        cast = build_cast(script, bible)
        project.write_json("vn/voice_cast.json", cast)
        cast_map = {
            item["character_id"]: item for item in cast.get("cast", []) if item.get("character_id")
        }
        items: list[dict[str, Any]] = []
        if mode == "off":
            manifest = {"schema_version": 1, "mode": mode, "cast": cast, "items": [], "missing": []}
            project.write_json("vn/voice_manifest.json", manifest)
            return manifest

        for scene, index, step in _steps(script):
            is_dialogue = step.get("type") == "dialogue"
            is_thought = (
                step.get("type") == "narration"
                and str(step.get("mode") or "") == "thought"
            )
            if mode == "key" and not is_dialogue:
                continue
            speaker = str(step.get("speaker") or "") if (is_dialogue or is_thought) else ""
            voice = cast_map.get(speaker) or cast.get("narration") or {}
            text = clean_speech(str(step.get("text") or ""))
            if not text:
                continue
            digest = hashlib.sha256(
                f"{text}|{voice.get('model')}|{voice.get('voice_id')}|{voice.get('speed')}|{voice.get('gain')}".encode("utf-8")
            ).hexdigest()[:20]
            relative = f"audio/{digest}.mp3"
            file_path = project.path(f"assets/{relative}")
            status = "ok"
            error = ""
            if self.mock:
                status = "mock"
            elif file_path.is_file() and is_mp3(file_path.read_bytes()):
                status = "cached"
            else:
                try:
                    result = self.client.synthesize(
                        text,
                        voice=str(voice.get("voice_id") or ""),
                        model=str(voice.get("model") or "1"),
                        speed=float(voice.get("speed") or 1.0),
                        gain=float(voice.get("gain") or 0.0),
                    )
                    project.write_bytes(f"assets/{relative}", result.data)
                    project.add_cost("tts_chars", len(text))
                except TTSError as exc:
                    status = "missing"
                    error = exc.code
            if status in {"ok", "cached"}:
                step["audio"] = relative
            items.append(
                {
                    "scene_id": scene.get("id"),
                    "step": index,
                    "speaker": speaker,
                    "text": text,
                    "file": relative,
                    "voice_id": voice.get("voice_id"),
                    "model": voice.get("model"),
                    "status": status,
                    **({"error": error} if error else {}),
                }
            )
            if on_event is not None and items:
                try:
                    on_event("voice", f"配音 {len(items)} 句", {"status": status})
                except PipelineCancelled:
                    raise
                except Exception:  # noqa: BLE001
                    pass
        manifest = {
            "schema_version": 1,
            "mode": mode,
            "cast": cast,
            "items": items,
            "missing": [item for item in items if item["status"] == "missing"],
        }
        project.write_json("vn/voice_manifest.json", manifest)
        return manifest
