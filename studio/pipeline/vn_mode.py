"""视觉小说端到端流水线：解析 → 导演 → 作画 → 配音 → 构建 → 校验。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from studio.agents.director import DirectorAgent
from studio.agents.roles import PreprocessorAgent, SupervisorAgent
from studio.contracts import Bible, Review
from studio.logging import AgentLogger
from studio.memory.profile import Profile
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.cancel import PipelineCancelled
from studio.pipeline.continuation import ContinuationError
from studio.skills_loader import Skill, load_all_skills
from studio.validators.rules import is_blocking, validate_bible
from studio.tools.art import ArtService
from studio.tools.voice import VoiceService
from studio.vn.builder import build_vn, verify_bundle
from studio.vn.script import VNError, script_stats, validate_script


@dataclass
class VNResult:
    project: Project
    script: dict[str, Any]
    art: dict[str, Any]
    voice: dict[str, Any]
    build: dict[str, Any]
    verify: dict[str, Any]
    status: str


class VNMode:
    def __init__(
        self,
        project: Project,
        backend: Any,
        *,
        settings: Any = None,
        mock: bool = False,
        tier: str = "standard",
        voice_mode: str = "key",
        director_llm: bool = False,
        art_mock: bool | None = None,
        voice_mock: bool | None = None,
        skills: dict[str, Skill] | None = None,
        tools: Any = None,
        logger: AgentLogger | None = None,
        profile: Profile | None = None,
        params: ProjectParams | None = None,
        on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
        secrets: tuple[str, ...] = (),
        cancel_event: Any = None,
    ) -> None:
        self.project = project
        self.backend = backend
        self.settings = settings
        self.mock = bool(mock)
        self.tier = str(tier or "standard").lower()
        self.voice_mode = str(voice_mode or "key").lower()
        self.director_llm = bool(director_llm)
        self.art_mock = self.mock if art_mock is None else bool(art_mock)
        self.voice_mock = self.mock if voice_mock is None else bool(voice_mock)
        self.skills = skills or load_all_skills()
        self.tools = tools
        self.profile = profile or Profile.load()
        self.params = params or ProjectParams.from_dict(project.data.get("params"))
        self.on_event = on_event
        self.cancel_event = cancel_event
        self.logger = logger or AgentLogger(project.log_path(), secrets=secrets)
        self.bible: Bible | None = None

    def _check_cancel(self, stage: str) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise PipelineCancelled(stage)

    def _emit(self, stage: str, message: str, **data: Any) -> None:
        self._check_cancel(stage)
        if self.on_event is not None:
            try:
                self.on_event(stage, message, data)
            except Exception:  # noqa: BLE001
                pass

    def _load_bible(self) -> Bible:
        try:
            return self.project.load_bible()
        except Exception:
            # 直接改编外部文本时可能没有预处理圣经；降级为旁白型脚本，
            # 不让 VN 构建因为缺少圣经而完全失败。
            return Bible(
                title=str(self.project.data.get("title") or "视觉小说"),
                genre=["视觉小说"],
                world={},
                characters=[],
                style={"label": "纸墨"},
                outline={},
            )

    def _manuscript(self, value: str | None) -> str:
        if value is not None and str(value).strip():
            return str(value)
        for relative in ("manuscript/full.md", "manuscript/original.md", "continuation/full.md"):
            path = self.project.path(relative)
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    return text
        raise ContinuationError("NO_MANUSCRIPT", "项目没有可用于改编的正文")

    def _analyze_novel(self, text: str) -> Bible:
        agent = PreprocessorAgent(
            self.skills["preprocess"],
            self.backend,
            tools=self.tools,
            logger=self.logger,
            project=self.project,
        )
        brief = (
            "这是一篇用户提供的完整小说，请为视觉小说改编做人物与场景分析；"
            "不要改写小说，不要续写。输出圣经 JSON：人物卡（id/name/role/appearance/"
            "personality/speech/relationships/knowledge_boundary/voice）、世界观、风格卡、"
            "章节/场景清单，并在 world.locations 里列出可复用地点（id/name/aliases/description）；"
            "同一地点的别名必须合并，每个地点只对应一个背景概念。"
            "人物说话方式必须能从原文得到依据。\n\n"
            f"【完整小说】\n{text}"
        )
        bible = agent.run(
            brief,
            self.params,
            self.profile,
            mode="vn",
            task_id="vn:analyze",
        )
        issues = validate_bible(bible)
        if is_blocking(issues):
            review = Review(
                artifact_id="bible",
                verdict="revise",
                score=60,
                issues=issues,
                summary="视觉小说预处理的人物名/外观/设定需要修正。",
            )
            bible = agent.revise(bible, review, self.params, self.profile)
        return bible

    def run(self, manuscript: str | None = None, *, title: str | None = None) -> VNResult:
        self._check_cancel("vn")
        self.project.set_status("running")
        self.project.update_stage("vn_parse", "running")
        text = self._manuscript(manuscript)
        self.bible = self._load_bible()
        if not self.bible.characters and not self.mock:
            self.project.update_stage("vn_analyze", "running", message="分析完整小说")
            try:
                self.bible = self._analyze_novel(text)
                self.project.save_bible(self.bible)
                self._emit("vn_analyze", f"小说分析完成：{len(self.bible.characters)} 个人物")
                self.project.update_stage("vn_analyze", "done")
            except Exception as exc:  # noqa: BLE001 - 分析失败降级为本地抽取
                self._emit("vn_analyze", f"小说分析失败，使用本地角色抽取：{exc}")
                self.project.update_stage("vn_analyze", "done", message="降级为本地角色抽取")
        self._emit("vn_parse", f"已读取正文 {len(text)} 字")
        self.project.update_stage("vn_parse", "done", message=f"{len(text)} 字")

        self.project.update_stage("vn_direct", "running")
        director = DirectorAgent(
            self.skills["direct"],
            self.bible,
            self.backend,
            tools=self.tools,
            logger=self.logger,
            project=self.project,
            params=self.params,
            use_llm=self.director_llm and not self.mock,
        )
        script = director.build_script(
            text, title=title or str(self.project.data.get("title") or ""), tier=self.tier
        )
        if not self.bible.characters and director.characters:
            self.bible.characters = list(director.characters.values())
            self.project.save_bible(self.bible)
        errors = validate_script(script)
        if errors:
            raise VNError("；".join(errors[:20]))
        self.project.write_json("vn/script.json", script)
        self.project.update_stage(
            "vn_direct", "done", message=f"{len(script.get('scenes', []))} 个场景"
        )
        self._emit("vn_direct", f"脚本已生成：{script_stats(script)['scenes']} 个场景")

        self.project.update_stage("vn_supervise", "running")
        vn_review = None
        try:
            vn_review = SupervisorAgent(
                self.skills["supervise"],
                self.backend,
                tools=self.tools,
                logger=self.logger,
                project=self.project,
            ).review_vn_script(self.bible, script, text)
            self.project.save_review("vn_script", vn_review, round_no=1)
            self.project.write_json("vn/supervisor_review.json", vn_review.to_dict())
            if vn_review.verdict == "pass":
                self._emit("vn_supervise", f"脚本监督通过（{vn_review.score}）")
                self.project.update_stage("vn_supervise", "done", message="通过")
            else:
                self.project.record_decision(
                    "vn_script_review",
                    {
                        "verdict": vn_review.verdict,
                        "score": vn_review.score,
                        "issues": [issue.id for issue in vn_review.issues],
                    },
                )
                self._emit(
                    "vn_supervise",
                    f"脚本监督未通过（{vn_review.verdict} / {vn_review.score}），已记录问题并继续构建",
                )
                self.project.update_stage(
                    "vn_supervise", "done", message=f"{vn_review.verdict}（问题已记录）"
                )
        except Exception as exc:  # noqa: BLE001 - 监督失败不能吞掉构建，但必须留下证据
            self._emit("vn_supervise", f"脚本监督调用失败：{exc}")
            self.project.record_decision("vn_script_review_error", {"message": str(exc)[:500]})
            self.project.update_stage("vn_supervise", "done", message="监督调用失败，已记录")

        self.project.update_stage("vn_art", "running")
        art_service = ArtService(
            self.settings,
            mock=self.art_mock or self.settings is None,
        )
        art = art_service.generate_assets(
            self.project,
            script,
            self.bible,
            tier=self.tier,
            on_event=lambda stage, message, data: self._emit(stage, message, **data),
        )
        self.project.update_stage("vn_art", "done", message=f"{art['count']} 个资产")
        self._emit("vn_art", f"资产完成：{art['count']} 个")

        self.project.update_stage("vn_voice", "running")
        voice_service = VoiceService(
            None if self.voice_mode == "off" else self.settings,
            mock=self.voice_mock or self.voice_mode == "off" or self.settings is None,
        )
        voice = voice_service.generate(
            self.project,
            script,
            self.bible,
            mode=self.voice_mode,
            on_event=lambda stage, message, data: self._emit(stage, message, **data),
        )
        self.project.write_json("vn/script.json", script)
        self.project.update_stage("vn_voice", "done", message=f"{len(voice.get('items', []))} 句")
        self._emit("vn_voice", f"配音清单完成：{len(voice.get('items', []))} 句")

        self.project.update_stage("vn_build", "running")
        build = build_vn(self.project, script)
        verify = verify_bundle(self.project)
        verify = {**verify, "dir": "vn"}
        self.project.write_json(
            "vn/build.json",
            {
                "schema_version": 1,
                "tier": self.tier,
                "voice_mode": self.voice_mode,
                "build": build,
                "verify": verify,
                "stats": script_stats(script),
                "supervisor": vn_review.to_dict() if vn_review is not None else None,
                "art_count": art["count"],
                "voice_count": len(voice.get("items", [])),
            },
        )
        self.project.update_stage("vn_build", "done", message=build["index"])
        if not verify.get("ok"):
            raise VNError("；".join(verify.get("errors") or ["VN 构建校验失败"]))
        quality = self.project.read_json("quality.json", {}) or {}
        if not isinstance(quality, dict):
            quality = {}
        if not quality:
            quality = {
                "schema_version": 1,
                "project_id": str(self.project.data.get("id")),
                "title": str(self.bible.title if self.bible else self.project.data.get("title") or ""),
                "verdict": "vn_ready",
                "score": None,
                "chapters": [],
                "issues": [],
                "reviews": [],
                "stats": {
                    "chapters": 0,
                    "chars": len(text),
                    "fixed_issues": 0,
                    "open_issues": 0,
                    "canon_updates": 0,
                    "decisions": 0,
                },
                "summary": "完整小说已改编并构建为视觉小说；本报告记录 VN 构建与资源校验。",
            }
        quality["vn"] = {
            "index": build["index"],
            "stats": script_stats(script),
            "supervisor": vn_review.to_dict() if vn_review is not None else None,
            "art_count": art["count"],
            "missing_assets": [item["path"] for item in build.get("resources", []) if item.get("status") != "ok"],
            "voice_count": len(voice.get("items", [])),
            "voice_missing": len(voice.get("missing", [])),
        }
        if vn_review is not None and vn_review.verdict != "pass":
            quality["verdict"] = "needs_user"
            quality["summary"] = str(quality.get("summary") or "") + " VN 脚本监督提出问题，见 review/vn_script.json。"
        if self.project.path("quality.md").is_file():
            quality_markdown = self.project.read_text("quality.md")
        else:
            stats = script_stats(script)
            quality_markdown = (
                f"# 视觉小说构建报告 · {quality.get('title', '')}\n\n"
                f"- 项目：`{self.project.data.get('id')}`\n"
                f"- 输入：完整小说全文（{len(text)} 字）\n"
                f"- 场景：{stats['scenes']}；背景：{stats['backgrounds']} 张（同地点复用）\n"
                f"- 台词：{stats['dialogue']}；心声：{stats['thoughts']}\n"
                f"- 资产：{art['count']}（占位 {len([item for item in build.get('resources', []) if item.get('status') != 'ok'])}）\n"
                f"- 配音：{len(voice.get('items', []))} 句（缺音 {len(voice.get('missing', []))}）\n"
                f"- 脚本监督：{vn_review.verdict if vn_review is not None else '未完成'}"
                f"（{vn_review.score if vn_review is not None else '—'} 分，问题 {len(vn_review.issues) if vn_review is not None else 0} 条）\n"
                f"- 构建校验：{'ok' if verify.get('ok') else 'failed'}\n"
            )
        self.project.save_quality(quality, quality_markdown)
        self.project.set_status("done")
        self._emit("vn_build", f"视觉小说已构建：{build['index']}")
        return VNResult(
            project=self.project,
            script=script,
            art=art,
            voice=voice,
            build=build,
            verify=verify,
            status="done",
        )
