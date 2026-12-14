"""把 Web 请求转换成三种创作流水线的后台任务。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app.jobs import JobManager
from app.settings import Settings
from studio.llm.backend import LiveBackend, MockBackend
from studio.memory.profile import Profile
from studio.memory.project import Project, ProjectError
from studio.params import ProjectParams
from studio.pipeline.cancel import PipelineCancelled
from studio.pipeline.continuation import ContinuationPipeline
from studio.pipeline.text_mode import PipelineError, WishPipeline
from studio.pipeline.vn_mode import VNMode
from studio.tools.registry import build_registry

_EXPECTED_PAUSES = {"needs_clarification", "needs_user"}


def _profile(value: Any) -> Profile:
    name = str(value or "default").strip()
    if not name or name == "default":
        return Profile.load()
    path = Path(name).expanduser()
    if path.is_file():
        return Profile.load(path)
    try:
        return Profile.from_preset(name)
    except ValueError:
        return Profile.load()


def _backend(settings: Settings, mock: bool):
    return MockBackend() if mock else LiveBackend.from_settings(settings)


def _params(project: Project, overrides: dict[str, Any] | None) -> ProjectParams:
    value = dict(project.data.get("params") or {})
    if overrides:
        value.update(overrides)
    return ProjectParams.from_dict(value)


def _event(publish: Callable[[dict[str, Any]], None], stage: str, message: str, data: dict[str, Any] | None = None) -> None:
    publish(
        {
            "type": "stage",
            "stage": stage,
            "status": "running",
            "message": message,
            **(data or {}),
        }
    )


def create_project(settings: Settings, body: dict[str, Any]) -> Project:
    mode = str(body.get("mode") or "wish").strip().lower()
    if mode not in {"wish", "continue", "vn"}:
        raise ValueError("mode 只能是 wish/continue/vn")
    brief = str(body.get("brief") or "").strip()
    original = body.get("original")
    if original is not None:
        original = str(original)
    if mode == "continue" and not (original or "").strip():
        raise ValueError("残篇续写需要提供原文")
    if mode == "vn" and len((original or "").strip()) < 200:
        raise ValueError("视觉小说需要提供完整小说全文（至少 200 字）")
    if not brief:
        brief = (
            "续写一篇未完成的小说"
            if mode == "continue"
            else ("根据完整小说改编视觉小说" if mode == "vn" else "写一个雨夜客栈里的仙侠短篇故事。")
        )
    params = ProjectParams.from_dict(
        body.get("params") if isinstance(body.get("params"), dict) else {}
    )
    project = Project.create(
        mode=mode,
        brief=brief,
        params=params,
        title=str(body.get("title") or "").strip() or None,
        base_root=Path(settings.data_root) / "projects",
        original_text=original if (original or "").strip() else None,
    )
    profile = _profile(body.get("profile"))
    project.data["profile"] = profile.id
    project.data["options"] = {
        "tier": str(body.get("tier") or params.vn_tier or "preview"),
        "voice": str(body.get("voice") or params.voice_mode or "key"),
        "director_llm": bool(body.get("director_llm")),
        "assume_defaults": bool(body.get("assume_defaults", mode != "wish")),
        "accept_warnings": bool(body.get("accept_warnings", mode == "continue")),
        "direction": str(body.get("direction") or ""),
    }
    project.save()
    return project


def runner_for(
    settings: Settings,
    mock: bool,
    project_id: str,
    kind: str,
    options: dict[str, Any] | None,
    jobs: JobManager,
) -> Callable[[Any], dict[str, Any]]:
    def runner(cancel_event: Any) -> dict[str, Any]:
        project = Project.load(project_id, base_root=Path(settings.data_root) / "projects")
        params = _params(project, options.get("params") if isinstance(options, dict) else None)
        profile = _profile((options or {}).get("profile") or project.data.get("profile"))
        backend = _backend(settings, mock)
        tools = None if mock else build_registry(settings)
        secrets = (settings.main_api_key,) if (not mock and settings.main_api_key) else ()

        def publish_event(stage: str, message: str, data: dict[str, Any] | None = None) -> None:
            jobs._publish(
                project_id,
                {
                    "type": "stage",
                    "stage": stage,
                    "status": "running",
                    "message": message,
                    **(data or {}),
                },
            )

        try:
            if kind == "wish":
                submission = (options or {}).get("clarification_submission") or {}
                if not isinstance(submission, dict):
                    submission = {}
                result = WishPipeline(
                    project,
                    backend,
                    tools=tools,
                    profile=profile,
                    on_event=publish_event,
                    secrets=secrets,
                    clarification_answers=submission.get("answers")
                    or (options or {}).get("clarification_answers")
                    or {},
                    clarification_scope=submission.get("questions") or None,
                    assume_defaults=bool((options or {}).get("assume_defaults", True)),
                    cancel_event=cancel_event,
                    accept_warnings=bool((options or {}).get("accept_warnings")),
                ).run(None, params)
                return {
                    "project_id": project_id,
                    "quality": result.quality,
                    "manuscript": "manuscript/full.md",
                }
            if kind == "continue":
                result = ContinuationPipeline(
                    project,
                    backend,
                    tools=tools,
                    profile=profile,
                    params=params,
                    direction=str((options or {}).get("direction") or ""),
                    on_event=publish_event,
                    secrets=secrets,
                    cancel_event=cancel_event,
                    accept_warnings=bool((options or {}).get("accept_warnings", True)),
                ).run()
                return {
                    "project_id": project_id,
                    "quality": result.quality,
                    "manuscript": "continuation/full.md",
                }
            if kind in {"vn", "vn_build"}:
                if not (
                    project.path("manuscript/full.md").is_file()
                    or project.path("manuscript/original.md").is_file()
                    or project.path("continuation/full.md").is_file()
                ):
                    raise ValueError("视觉小说需要完整小说全文；请先在创作模式生成成稿或直接提供全文")
                image_config = settings.public().get("image", {})
                image_ready = bool(
                    not mock
                    and any(
                        image_config.get(key)
                        for key in ("configured", "gpt_configured", "ark_configured")
                    )
                )
                voice_ready = bool(
                    settings.voice_api_url and settings.voice_api_key and settings.voice_model_1
                ) if not mock else False
                voice_mode = str((options or {}).get("voice") or params.voice_mode or "key")
                if voice_mode != "off" and not voice_ready:
                    voice_mode = "off"
                tier = str((options or {}).get("tier") or params.vn_tier or "preview")
                mode = VNMode(
                    project,
                    backend,
                    settings=settings if not mock else None,
                    mock=mock,
                    tier=tier,
                    voice_mode=voice_mode,
                    director_llm=bool((options or {}).get("director_llm")),
                    art_mock=mock or not image_ready,
                    voice_mock=mock or not voice_ready,
                    tools=tools,
                    profile=profile,
                    params=params,
                    on_event=publish_event,
                    secrets=secrets,
                    cancel_event=cancel_event,
                    await_confirmation=(kind == "vn"),
                )
                if kind == "vn_build" and (options or {}).get("resume_script"):
                    result = mode.build_from_script(
                        force_accept=bool((options or {}).get("force_accept"))
                    )
                else:
                    result = mode.run()
                if result.status == "awaiting_confirmation":
                    return {
                        "project_id": project_id,
                        "status": result.status,
                        "script": "vn/script.json",
                    }
                return {
                    "project_id": project_id,
                    "vn": result.build["index"],
                    "art": result.art["count"],
                    "voice": len(result.voice.get("items", [])),
                }
            raise ValueError(f"未知任务类型：{kind}")
        except PipelineCancelled:
            raise
        except PipelineError:
            # needs_clarification / needs_user 是预期暂停，不是任务失败；
            # 保留项目状态，让前端展示澄清卡或用户决策。
            if str(project.data.get("status") or "") in _EXPECTED_PAUSES:
                raise
            try:
                project.record_error(kind, "任务在预期阶段中止")
            except Exception:  # noqa: BLE001
                pass
            raise
        except Exception as exc:
            # VN 的监督闸门会先写 needs_user 再抛 VNError；不能在这里
            # 用 record_error 把预期暂停覆盖成 failed。
            if str(project.data.get("status") or "") in _EXPECTED_PAUSES:
                raise
            try:
                project.record_error(kind, str(exc))
            except Exception:  # noqa: BLE001
                pass
            raise

    return runner


def start_job(
    settings: Settings,
    mock: bool,
    project_id: str,
    kind: str,
    options: dict[str, Any] | None,
    jobs: JobManager,
) -> bool:
    return jobs.start(project_id, kind, runner_for(settings, mock, project_id, kind, options, jobs))
