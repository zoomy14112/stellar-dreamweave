"""视觉小说端到端流水线：解析 → 导演 → 作画 → 配音 → 构建 → 校验。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from studio.agents.base import describe_exception
from studio.agents.director import DirectorAgent
from studio.agents.roles import PreprocessorAgent, ScreenwriterAgent, SupervisorAgent
from studio.contracts import Bible, Issue, Review
from studio.logging import AgentLogger
from studio.memory.profile import Profile
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.cancel import PipelineCancelled
from studio.pipeline.continuation import ContinuationError
from studio.pipeline.quality import render_quality_markdown
from studio.skills_loader import Skill, load_all_skills
from studio.text_clean import clean_source_text
from studio.validators.rules import is_blocking, validate_bible
from studio.tools.art import ArtService
from studio.tools.voice import VoiceService
from studio.vn.builder import build_vn, verify_bundle
from studio.vn.script import (
    VNError,
    normalize_script,
    normalize_steps,
    repair_script,
    script_stats,
    source_problems,
    validate_script,
)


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
        await_confirmation: bool = False,
        resume_script: bool = False,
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
        self.await_confirmation = bool(await_confirmation)
        self.resume_script = bool(resume_script)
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

    def _source_issues(self, script: dict[str, Any], text: str) -> list[Issue]:
        return [
            Issue(
                id=f"SRC-{index:03d}",
                severity="blocker",
                category="source",
                quote="",
                rule_id="VN-SOURCE",
                evidence=message,
                fix="补 source：从原文复制包含该台词与说话人归属的原句/原段，逐字引用，不要改写",
            )
            for index, message in enumerate(source_problems(script, text), 1)
        ]

    def _review_vn_batches(self, supervisor: SupervisorAgent, script: dict[str, Any], text: str) -> Review:
        """长脚本按场景分批送审，确保每句对话都进入监督上下文。"""
        scenes = [scene for scene in (script.get("scenes") or []) if isinstance(scene, dict)]
        if not scenes:
            return Review(artifact_id="vn_script", verdict="pass", score=100, issues=[], summary="无场景")
        batch_size = 4
        reviews: list[Review] = []
        for start in range(0, len(scenes), batch_size):
            batch = scenes[start : start + batch_size]
            batch_meta = dict(script.get("meta") or {})
            batch_meta["scenes_total"] = len(batch)
            batch_meta["backgrounds_total"] = len(
                {
                    str(scene.get("background") or "")
                    for scene in batch
                    if isinstance(scene, dict) and scene.get("background")
                }
            )
            sub_script = {**script, "meta": batch_meta, "scenes": batch}
            excerpts = [
                str(scene.get("source_excerpt") or "").strip() for scene in batch
            ]
            source_excerpt = "\n\n".join(item for item in excerpts if item)
            if not source_excerpt:
                source_excerpt = text
            try:
                review = supervisor.review_vn_script(self.bible, sub_script, source_excerpt)
            except Exception as first_error:  # noqa: BLE001
                self._emit("vn_supervise", f"分批监督调用失败，重试：{first_error}")
                review = supervisor.review_vn_script(self.bible, sub_script, source_excerpt)
            reviews.append(review)
        issues: list[Issue] = []
        for batch_index, review in enumerate(reviews, 1):
            for issue in review.issues:
                issues.append(
                    Issue(
                        id=f"B{batch_index}-{issue.id}",
                        severity=issue.severity,
                        category=issue.category,
                        quote=issue.quote,
                        rule_id=issue.rule_id,
                        evidence=issue.evidence,
                        fix=issue.fix,
                    )
                )
        passed = all(review.verdict == "pass" for review in reviews)
        score = (
            round(sum(review.score for review in reviews) / len(reviews))
            if passed
            else min(review.score for review in reviews)
        )
        summaries = [review.summary for review in reviews if review.summary]
        return Review(
            artifact_id="vn_script",
            verdict="pass" if passed else "revise",
            score=score,
            issues=issues,
            summary="；".join(summaries)[:1000],
            sources=[source for review in reviews for source in review.sources],
        )

    def _merge_review(self, review: Review, source_issues: list[Issue]) -> Review:
        if not source_issues:
            return review
        issues = list(review.issues) + source_issues
        summary = str(review.summary or "")
        if "来源" not in summary:
            summary = (summary + "；另有对话来源问题。").strip("；")
        return Review(
            artifact_id="vn_script",
            verdict="revise",
            score=min(int(review.score or 0), 70),
            issues=issues,
            summary=summary,
            sources=review.sources,
        )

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

    def _save_paused_quality(self, review: Review | None, text: str, message: str) -> None:
        """监督未通过时也写一份质量报告，供前端展示问题与用户决策。"""
        issues: list[dict[str, Any]] = []
        if review is not None:
            for index, issue in enumerate(review.issues, 1):
                record = issue.to_dict()
                record.update(
                    {
                        "artifact_id": "vn_script",
                        "round": 3,
                        "status": "open",
                    }
                )
                issues.append(record)
        title = str(
            self.project.data.get("title")
            or (self.bible.title if self.bible is not None else "")
        )
        quality = {
            "schema_version": 1,
            "project_id": str(self.project.data.get("id")),
            "title": title,
            "verdict": "needs_user",
            "score": int(review.score) if review is not None else 0,
            "chapters": [],
            "issues": issues,
            "reviews": (
                [
                    {
                        "artifact_id": "vn_script",
                        "round": 3,
                        "verdict": review.verdict,
                        "score": review.score,
                        "summary": review.summary,
                    }
                ]
                if review is not None
                else []
            ),
            "canon_updates": [],
            "decisions": [],
            "stats": {
                "chapters": 0,
                "chars": len(text),
                "fixed_issues": 0,
                "open_issues": len(issues),
                "canon_updates": 0,
                "decisions": 0,
            },
            "summary": message,
        }
        self.project.save_quality(quality, render_quality_markdown(quality))

    def _manuscript(
        self,
        value: str | None,
        *,
        prefer_cleaned: bool = False,
        raw: bool = False,
    ) -> str:
        if value is not None and str(value).strip():
            text = str(value)
            if raw:
                return text
            cleaned = clean_source_text(text)
            self._save_cleaned_manuscript(cleaned)
            return cleaned
        candidates = ("manuscript/full.md", "manuscript/original.md", "continuation/full.md")
        if prefer_cleaned:
            candidates = ("manuscript/cleaned.md", *candidates)
        for relative in candidates:
            path = self.project.path(relative)
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    if raw:
                        return text
                    cleaned = clean_source_text(text)
                    self._save_cleaned_manuscript(cleaned)
                    return cleaned
        raise ContinuationError("NO_MANUSCRIPT", "项目没有可用于改编的正文")

    def _save_cleaned_manuscript(self, text: str) -> None:
        """把清洗后的正文落到 manuscript/cleaned.md，供“正文”栏展示。"""
        cleaned = str(text or "").strip()
        if not cleaned:
            return
        path = self.project.path("manuscript/cleaned.md")
        try:
            if path.is_file() and path.read_text(encoding="utf-8").strip() == cleaned:
                return
        except OSError:
            pass
        self.project.write_text("manuscript/cleaned.md", cleaned + "\n")

    def _ensure_pronoun_aliases(self, bible: Bible, text: str) -> bool:
        changed = False
        he = str(text or "").count("他")
        she = str(text or "").count("她")
        for card in bible.characters:
            name = str(card.get("name") or "")
            aliases = card.get("aliases")
            if not isinstance(aliases, list):
                aliases = []
            if name == "叙述者" and "我" not in aliases:
                aliases.append("我")
                card["aliases"] = aliases
                changed = True
            elif name == "同行者" and not any(item in aliases for item in ("他", "她")):
                if he >= she:
                    aliases.append("他")
                else:
                    aliases.append("她")
                card["aliases"] = aliases
                changed = True
        return changed

    def _character_names_need_repair(self, bible: Bible) -> bool:
        issues = validate_bible(bible)
        return any(
            issue.category == "character" and "人物名不像" in issue.evidence
            for issue in issues
        )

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
            "人物说话方式必须能从原文得到依据；旁白必须沿用原文叙述人称，第一人称原文保留「我」。"
            "若原文没有姓名、只用「我/他/她」指代角色，也必须为这些角色建卡，"
            "name 使用「叙述者」「同行者」等稳定称谓，并把代词写入 aliases；"
            "绝不能把高考、时候、应该、高中、任何等普通词当人名。\n\n"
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
        if not bible.characters:
            raise VNError("小说分析没有返回人物卡；已停止，不再降级为本地角色抽取")
        if self._character_names_need_repair(bible):
            raise VNError("小说分析结果仍包含不像人名的角色；已停止，不再降级为本地角色抽取")
        remaining = validate_bible(bible)
        if is_blocking(remaining):
            detail = "；".join(issue.evidence for issue in remaining[:5])
            raise VNError(f"小说分析结果未通过本地人物/设定校验：{detail}")
        self._ensure_pronoun_aliases(bible, text)
        return bible

    def run(self, manuscript: str | None = None, *, title: str | None = None) -> VNResult:
        self._check_cancel("vn")
        self.project.set_status("running")
        self.project.update_stage("vn_parse", "running")
        text = self._manuscript(manuscript, raw=not self.mock)
        if not self.mock and self.backend is not None:
            self.project.update_stage("vn_parse", "running", message="预处理 SKILL 清洗原文")
            try:
                cleaner = PreprocessorAgent(
                    self.skills["preprocess"],
                    self.backend,
                    tools=self.tools,
                    logger=self.logger,
                    project=self.project,
                )
                text = cleaner.clean_source(text, self.params, self.profile)
                self._save_cleaned_manuscript(text)
                self._emit("vn_parse", f"SKILL 清洗完成：{len(text)} 字")
            except Exception as exc:  # noqa: BLE001 - 清洗失败不能带脏原文继续
                message = f"输入清洗失败：{describe_exception(exc)}"
                self.project.record_decision(
                    "vn_clean_error", {"message": message, "source_chars": len(text)}
                )
                self.project.update_stage("vn_parse", "failed", message=message)
                self.project.set_status("failed")
                self._emit("vn_parse", message)
                raise VNError(message) from exc
        self.bible = self._load_bible()
        if self._ensure_pronoun_aliases(self.bible, text):
            self.project.save_bible(self.bible)
        needs_characters = (
            not self.bible.characters
            or self._character_names_need_repair(self.bible)
        )
        if needs_characters:
            # Mock 也走同一条 PreprocessorAgent/SKILL 路径；不再用本地抽取代替模型。
            self.project.update_stage("vn_analyze", "running", message="分析完整小说")
            try:
                self.bible = self._analyze_novel(text)
                self.project.save_bible(self.bible)
                self._emit("vn_analyze", f"小说分析完成：{len(self.bible.characters)} 个人物")
                self.project.update_stage("vn_analyze", "done")
            except Exception as exc:  # noqa: BLE001 - 分析失败直接报错，不静默降级
                message = f"小说分析失败：{describe_exception(exc)}"
                self.project.record_decision(
                    "vn_analysis_error",
                    {"message": message, "source_chars": len(text)},
                )
                self.project.update_stage("vn_analyze", "failed", message=message)
                self.project.set_status("failed")
                self._emit("vn_analyze", message)
                raise VNError(message) from exc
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
            revision_llm=not self.mock and self.backend is not None,
        )
        script = director.build_script(
            text, title=title or str(self.project.data.get("title") or ""), tier=self.tier
        )
        if not self.bible.characters and director.characters:
            self.bible.characters = list(director.characters.values())
            self.project.save_bible(self.bible)
        screenwriter = ScreenwriterAgent(
            self.skills["screenwrite"],
            self.backend,
            tools=self.tools,
            logger=self.logger,
            project=self.project,
        )
        if not self.mock and self.backend is not None:
            self.project.update_stage("vn_attribute", "running", message="编剧逐句核对说话人与来源")
            self._emit("vn_attribute", "编剧正在逐句确认台词来源")
            try:
                script = screenwriter.annotate_vn_dialogues(self.bible, script, text)
                script = director.repair_script_sources(script, text)
                self.project.write_json("vn/script_attributed.json", script)
                self.project.update_stage(
                    "vn_attribute", "done", message="逐句归属与来源已标注"
                )
                self._emit("vn_attribute", "编剧逐句归属完成")
            except Exception as exc:  # noqa: BLE001 - 标注失败仍交给监督兜底
                self.project.record_decision(
                    "vn_attribution_error", {"message": str(exc)[:500]}
                )
                self.project.update_stage(
                    "vn_attribute", "done", message="标注失败，交由监督与修订兜底"
                )
                self._emit("vn_attribute", f"编剧逐句标注失败：{exc}")
        repair_script(script)
        normalize_script(script)
        errors = validate_script(script)
        if errors:
            raise VNError("；".join(errors[:20]))
        self.project.write_json("vn/script.json", script)
        self.project.update_stage(
            "vn_direct", "done", message=f"{len(script.get('scenes', []))} 个场景"
        )
        self._emit("vn_direct", f"脚本已生成：{script_stats(script)['scenes']} 个场景")

        self.project.update_stage("vn_supervise", "running")
        supervisor = SupervisorAgent(
            self.skills["supervise"],
            self.backend,
            tools=self.tools,
            logger=self.logger,
            project=self.project,
        )
        max_rounds = 3
        review_rounds = 0
        vn_review: Review | None = None
        supervisor_error = ""
        for round_no in range(1, max_rounds + 1):
            source_issues = self._source_issues(script, text)
            try:
                review = self._review_vn_batches(supervisor, script, text)
            except Exception as exc:  # noqa: BLE001 - 监督只提供意见，不中止项目
                supervisor_error = f"VN 脚本监督不可用：{exc}"
                self.project.record_decision(
                    "vn_script_review_error", {"message": str(exc)[:500], "round": round_no}
                )
                self._emit("vn_supervise", supervisor_error)
                break
            review = self._merge_review(review, source_issues)
            vn_review = review
            self.project.save_review("vn_script", review, round_no=round_no)
            self.project.write_json(
                f"vn/reviews/round_{round_no:02d}.json",
                {
                    "round": round_no,
                    "review": review.to_dict(),
                    "source_issue_count": len(source_issues),
                },
            )
            self.project.record_decision(
                "vn_script_review",
                {
                    "round": round_no,
                    "verdict": review.verdict,
                    "score": review.score,
                    "issues": [issue.id for issue in review.issues],
                    "source_issue_count": len(source_issues),
                },
            )
            if review.verdict == "pass" and not source_issues:
                review_rounds = round_no
                self.project.write_json("vn/supervisor_review.json", review.to_dict())
                self.project.update_stage(
                    "vn_supervise", "done", message=f"通过（第 {round_no} 轮）"
                )
                self._emit(
                    "vn_supervise",
                    f"脚本监督通过（{review.score}，第 {round_no} 轮）",
                )
                break
            if round_no >= max_rounds:
                message = f"VN 脚本监督在第 {max_rounds} 轮后仍未通过：{review.summary}"
                self.project.write_json("vn/supervisor_review.json", review.to_dict())
                self.project.record_decision(
                    "vn_script_blocked",
                    {
                        "round": round_no,
                        "score": review.score,
                        "issues": [issue.id for issue in review.issues],
                    },
                )
                self._save_paused_quality(review, text, message)
                self.project.update_stage("vn_supervise", "done", message=message)
                self._emit("vn_supervise", message + "；交由用户决定")
                break
            # 把监督结果同时交给编剧与导演：编剧补 speaker/source，导演调整演出。
            self.project.record_decision(
                "vn_revision_feedback",
                {
                    "round": round_no,
                    "recipients": ["screenwrite", "direct"],
                    "verdict": review.verdict,
                    "score": review.score,
                    "issues": [
                        {
                            "id": issue.id,
                            "severity": issue.severity,
                            "category": issue.category,
                            "quote": issue.quote,
                            "fix": issue.fix,
                        }
                        for issue in review.issues
                    ],
                    "summary": review.summary,
                },
            )
            self._emit(
                "vn_supervise",
                f"监督意见已发送给编剧/导演（第 {round_no} 轮，{review.verdict} / {review.score}）",
            )
            try:
                script = screenwriter.revise_vn_script(
                    self.bible, script, review, text, round_no=round_no
                )
            except Exception as exc:  # noqa: BLE001 - 不让单个角色失败吞掉整条流水线
                message = describe_exception(exc)
                self._emit("vn_supervise", f"编剧修订失败，保留原稿继续送审：{message}")
                self.project.record_decision(
                    "vn_revision_error",
                    {"role": "screenwrite", "round": round_no, "message": message},
                )
            try:
                script = director.revise_script(
                    script, review, text, round_no=round_no
                )
            except Exception as exc:  # noqa: BLE001
                message = describe_exception(exc)
                self._emit("vn_supervise", f"导演修订失败，保留编剧稿继续送审：{message}")
                self.project.record_decision(
                    "vn_revision_error",
                    {"role": "direct", "round": round_no, "message": message},
                )
            self.project.write_json(f"vn/script_round_{round_no:02d}.json", script)
            self.project.write_json("vn/script.json", script)
        # 监督只提供意见；结构校验通过后由用户决定接受/重新生成/停止。
        repair_script(script)
        normalize_script(script)
        errors = validate_script(script)
        if errors:
            raise VNError("VN 脚本结构校验失败：" + "；".join(errors[:20]))
        if self.await_confirmation:
            if vn_review is None or vn_review.verdict != "pass":
                if not supervisor_error:
                    self.project.record_decision(
                        "vn_supervisor_advisory",
                        {
                            "verdict": vn_review.verdict if vn_review else "unavailable",
                            "score": vn_review.score if vn_review else None,
                            "message": "监督意见已保留，等待用户决定",
                        },
                    )
            stats = script_stats(script)
            self.project.write_json(
                "vn/script_ready.json",
                {
                    "stats": stats,
                    "supervisor": vn_review.to_dict() if vn_review is not None else None,
                    "review_rounds": review_rounds,
                },
            )
            self.project.update_stage(
                "vn_script_ready", "done", message="剧本已拟定，等待用户确认"
            )
            self.project.set_status("awaiting_confirmation")
            self._emit("vn_script_ready", "改编剧本已生成，等待确认后开始作画/配音/构建")
            return VNResult(
                project=self.project,
                script=script,
                art={},
                voice={},
                build={},
                verify={},
                status="awaiting_confirmation",
            )

        return self._build_assets(script, text, vn_review, review_rounds)

    def build_from_script(self, *, force_accept: bool = False) -> VNResult:
        """确认/接受剧本后，只执行作画、配音、构建与校验。

        force_accept=True 时允许带着监督问题进入构建，但仍必须满足播放器
        结构校验（speaker/step 类型/资源路径）；source 问题留在质量报告。
        """
        self._check_cancel("vn_build")
        self.project.set_status("running")
        script = self.project.read_json("vn/script.json", None)
        if not isinstance(script, dict):
            raise VNError("尚未生成可确认的视觉小说剧本")
        repair_script(script)
        normalize_script(script)
        text = self._manuscript(None, prefer_cleaned=True)
        self.bible = self._load_bible()
        errors = (
            validate_script(script)
            if force_accept
            else validate_script(script, require_sources=True, source_text=text)
        )
        if errors:
            raise VNError("；".join(errors[:20]))
        raw_review = self.project.read_json("vn/supervisor_review.json", None)
        vn_review = (
            Review.from_dict(raw_review)
            if isinstance(raw_review, dict)
            else None
        )
        if force_accept:
            self.project.record_decision(
                "vn_force_accept",
                {
                    "script": "vn/script.json",
                    "review_verdict": vn_review.verdict if vn_review else None,
                    "review_score": vn_review.score if vn_review else None,
                },
            )
        return self._build_assets(script, text, vn_review, 0)

    def _build_assets(
        self,
        script: dict[str, Any],
        text: str,
        vn_review: Review | None,
        review_rounds: int,
    ) -> VNResult:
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
                "review_rounds": review_rounds,
                "sourced_dialogue": script_stats(script)["sourced_dialogue"],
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
            "review_rounds": review_rounds,
            "sourced_dialogue": script_stats(script)["sourced_dialogue"],
            "art_count": art["count"],
            "missing_assets": [item["path"] for item in build.get("resources", []) if item.get("status") != "ok"],
            "voice_count": len(voice.get("items", [])),
            "voice_missing": len(voice.get("missing", [])),
        }
        if vn_review is None or vn_review.verdict != "pass":
            quality["verdict"] = "needs_user"
            quality["summary"] = str(quality.get("summary") or "") + (
                " VN 脚本监督未通过或不可用；用户已决定继续构建。"
            )
        if self.project.path("quality.md").is_file():
            quality_markdown = self.project.read_text("quality.md")
        else:
            stats = script_stats(script)
            quality_markdown = (
                f"# 视觉小说构建报告 · {quality.get('title', '')}\n\n"
                f"- 项目：`{self.project.data.get('id')}`\n"
                f"- 输入：完整小说全文（{len(text)} 字）\n"
                f"- 场景：{stats['scenes']}；背景：{stats['backgrounds']} 张（同地点复用）\n"
                f"- 台词：{stats['dialogue']}（带来源 {stats['sourced_dialogue']}）；心声：{stats['thoughts']}\n"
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
