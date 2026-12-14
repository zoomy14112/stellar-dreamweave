"""许愿式创作的最小文本流水线（P1）。

流程：预处理 → 圣经审查 → 大纲审查 → 逐章写作 ⇄ 监督打回 → 成稿 → 终审 → 质量报告。
P1 只做许愿模式；残篇续写复用同一套角色，在 P2 接入。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from studio.agents.roles import PreprocessorAgent, ScreenwriterAgent, SupervisorAgent
from studio.contracts import Bible, ChapterDraft, ChapterPlan, Issue, Review
from studio.logging import AgentLogger
from studio.memory.canon import apply_updates
from studio.memory.clarification import (
    archive_clarification,
    load_clarification,
    normalize_questions,
    prior_clarifications,
    questions_fingerprint,
    record_decisions,
    resolve_questions,
    write_clarification,
)
from studio.memory.profile import Profile
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.cancel import PipelineCancelled
from studio.pipeline.quality import build_quality, render_quality_markdown
from studio.skills_loader import Skill, load_all_skills
from studio.validators.rules import is_blocking, validate_chapter_text, validate_bible


class PipelineError(RuntimeError):
    def __init__(
        self,
        project_id: str,
        stage: str,
        message: str,
        *,
        review: Review | None = None,
    ) -> None:
        super().__init__(message)
        self.project_id = project_id
        self.stage = stage
        self.message = message
        self.review = review


@dataclass
class PipelineResult:
    project: Project
    bible: Bible
    chapters: list[dict[str, Any]]
    quality: dict[str, Any]
    status: str


def _local_review(artifact_id: str, issues: list[Issue]) -> Review:
    return Review(
        artifact_id=artifact_id,
        verdict="revise",
        score=60,
        issues=issues,
        summary="本地确定性规则校验未通过。",
    )


class WishPipeline:
    def __init__(
        self,
        project: Project,
        backend: Any,
        *,
        skills: dict[str, Skill] | None = None,
        tools: Any = None,
        logger: AgentLogger | None = None,
        profile: Profile | None = None,
        max_revision_rounds: int = 2,
        on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
        secrets: tuple[str, ...] = (),
        clarification_answers: dict[str, str] | None = None,
        clarification_scope: list[dict[str, Any]] | None = None,
        assume_defaults: bool = True,
        on_clarify: Callable[[list[dict[str, Any]]], dict[str, str]] | None = None,
        cancel_event: Any = None,
        accept_warnings: bool = False,
    ) -> None:
        self.project = project
        self.backend = backend
        self.skills = skills or load_all_skills()
        self.tools = tools
        self.profile = profile or Profile.load()
        self.max_revision_rounds = max(1, int(max_revision_rounds))
        self.on_event = on_event
        self.logger = logger or AgentLogger(project.log_path(), secrets=secrets)
        self.clarification_answers = dict(clarification_answers or {})
        self.clarification_scope = list(clarification_scope or []) or None
        self.assume_defaults = bool(assume_defaults)
        self.on_clarify = on_clarify
        self.cancel_event = cancel_event
        self.accept_warnings = bool(accept_warnings)
        self.accepted_warnings: list[dict[str, Any]] = []
        self.clarification_decisions: list[dict[str, Any]] = []
        self.canon_updates: list[dict[str, Any]] = []
        self.preprocessor = PreprocessorAgent(
            self.skills["preprocess"],
            backend,
            tools=tools,
            logger=self.logger,
            project=project,
        )
        self.screenwriter = ScreenwriterAgent(
            self.skills["screenwrite"],
            backend,
            tools=tools,
            logger=self.logger,
            project=project,
        )
        self.supervisor = SupervisorAgent(
            self.skills["supervise"],
            backend,
            tools=tools,
            logger=self.logger,
            project=project,
        )
        self.reviews: list[dict[str, Any]] = []
        self.chapters: list[dict[str, Any]] = []
        self.supervisor_issues: list[dict[str, Any]] = []

    def _check_cancel(self, stage: str) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise PipelineCancelled(stage)

    def _can_accept_warnings(self, review: Review) -> bool:
        return self.accept_warnings and not any(
            issue.severity == "blocker" for issue in review.issues
        )

    def _accept_warnings(self, stage: str, review: Review) -> None:
        record = {
            "stage": stage,
            "artifact_id": review.artifact_id,
            "score": review.score,
            "issues": [issue.id for issue in review.issues],
            "summary": review.summary,
        }
        self.accepted_warnings.append(record)
        self.project.record_decision("accept_warnings", record)
        self._emit(stage, f"接受 {len(review.issues)} 条非阻断警告，继续")

    def _emit(self, stage: str, message: str, **data: Any) -> None:
        self._check_cancel(stage)
        if self.on_event is not None:
            try:
                self.on_event(stage, message, data)
            except Exception:  # noqa: BLE001 - 进度回调失败不能打断创作
                pass

    def _record(self, artifact_id: str, review: Review, round_no: int) -> None:
        self.reviews.append(
            {"artifact_id": artifact_id, "round": round_no, "review": review}
        )
        self.project.save_review(artifact_id, review, round_no=round_no)

    def _quality(self, *, status: str) -> dict[str, Any]:
        return build_quality(
            project_id=str(self.project.data.get("id")),
            title=self.project.data.get("title", "未命名"),
            bible=self.bible,
            chapters=self.chapters,
            reviews=self.reviews,
            status=status,
            canon_updates=self.canon_updates,
            decisions=self.clarification_decisions,
        )

    def _save_quality(self, *, status: str) -> dict[str, Any]:
        value = self._quality(status=status)
        self.project.save_quality(value, render_quality_markdown(value))
        return value

    def _needs_user(self, *, stage: str, message: str, review: Review | None = None) -> None:
        """监督意见记录为待用户决定；不中止写作，也不替用户宣告失败。"""
        record = {
            "stage": stage,
            "message": message,
            "review": review.to_dict() if review is not None else None,
        }
        self.supervisor_issues.append(record)
        self.project.record_decision("supervisor_advisory", record)
        self._emit(stage, message + "；继续完成文稿，交由用户决定")

    def run(
        self,
        brief: str | None = None,
        params: ProjectParams | dict[str, Any] | None = None,
        *,
        title: str | None = None,
    ) -> PipelineResult:
        params = params if isinstance(params, ProjectParams) else ProjectParams.from_dict(params)
        brief = str(brief if brief is not None else self.project.read_text("input/brief.md")).strip()
        current_stage = "intake"
        try:
            self._check_cancel(current_stage)
            self.project.set_status("running")
            self.project.update_stage("intake", "done")
            self._emit("intake", "创作简报已接收")

            # 1. 预处理
            current_stage = "preprocess"
            self.project.update_stage("preprocess", "running")
            self._emit("preprocess", "正在整理世界观、人物与风格")
            prior_context = prior_clarifications(
                self.project,
                {
                    "round": 0,
                    "questions": self.clarification_scope or [],
                    "answers": self.clarification_answers,
                }
                if self.clarification_scope
                else None,
            )
            self.bible = self.preprocessor.run(
                brief,
                params,
                self.profile,
                mode=str(self.project.data.get("mode", "wish")),
                prior_clarifications=prior_context,
            )

            # 1.1 主动澄清：问题 → 用户回答/默认 → 决策留痕
            prior_state = load_clarification(self.project)
            prior_questions = normalize_questions(prior_state.get("questions") or [])
            prior_fingerprint = str(prior_state.get("fingerprint") or "").strip()
            if not prior_fingerprint and prior_questions:
                prior_fingerprint = questions_fingerprint(prior_questions)
            questions = normalize_questions(self.bible.questions)
            if questions:
                fingerprint = questions_fingerprint(questions)
                same_round = bool(prior_questions) and prior_fingerprint == fingerprint
                answers = dict(self.clarification_answers)
                direct_answers: dict[str, str] = {}
                if self.on_clarify is not None:
                    direct_answers = dict(
                        self.on_clarify([question.to_dict() for question in questions]) or {}
                    )
                    answers.update(direct_answers)
                if same_round:
                    # 同一轮只合并此前用户明确回答过的答案；默认答案不固化。
                    for decision in prior_state.get("decisions") or []:
                        if not isinstance(decision, dict):
                            continue
                        if decision.get("status") != "resolved":
                            continue
                        if decision.get("source") != "user":
                            continue
                        question_id = str(decision.get("question_id") or "")
                        answer = str(decision.get("answer") or "").strip()
                        if question_id and answer:
                            answers.setdefault(question_id, answer)
                round_answers = dict(answers)
                scope = self.clarification_scope
                if direct_answers:
                    # 交互式提问看到的就是当前问题，直接按当前 ID 绑定。
                    scope = None
                elif scope is not None:
                    scoped_questions = normalize_questions(scope)
                    if (
                        scoped_questions
                        and questions_fingerprint(scoped_questions) != fingerprint
                    ):
                        # 提交快照属于另一轮：旧回答只留在上下文里，不能
                        # 自动成为本轮问题的答案，即使问题 ID 仍叫 q1。
                        if same_round:
                            answers = round_answers
                            scope = prior_questions
                        else:
                            answers = {}
                            scope = None
                elif same_round:
                    scope = prior_questions
                decisions, pending = resolve_questions(
                    questions, answers, assume_defaults=self.assume_defaults, answer_scope=scope
                )
                self.clarification_decisions.extend(decisions)
                if prior_questions and not same_round:
                    archive_clarification(self.project, prior_state)
                try:
                    prior_round = max(1, int(prior_state.get("round") or 1))
                except (TypeError, ValueError):
                    prior_round = 1
                round_no = (
                    prior_round + (0 if same_round else 1)
                    if prior_questions
                    else 1
                )
                write_clarification(
                    self.project,
                    questions,
                    decisions,
                    status="pending" if pending else "resolved",
                    round_no=round_no,
                    fingerprint=fingerprint,
                )
                record_decisions(self.project, decisions)
                if pending:
                    self.project.update_stage(
                        "clarify", "needs_user", message="仍有未回答的澄清问题"
                    )
                    self.project.set_status("needs_clarification")
                    self.project.record_decision(
                        "needs_clarification",
                        {
                            "stage": "clarify",
                            "round": round_no,
                            "questions": [question.to_dict() for question in pending],
                        },
                    )
                    self._emit("clarify", f"需要澄清 {len(pending)} 个问题")
                    raise PipelineError(
                        str(self.project.data.get("id")),
                        "clarify",
                        "仍有未回答的澄清问题",
                    )
                if any(decision.get("source") == "user" for decision in decisions):
                    self.bible = self.preprocessor.refine(
                        self.bible, decisions, params, self.profile
                    )
                    self.project.save_bible(self.bible)
                current_questions = {
                    str(decision.get("question") or "") for decision in decisions
                }
                for item in prior_context:
                    question = str(item.get("question") or "")
                    if not question or question in current_questions:
                        continue
                    note = (
                        f"{question} → {item.get('answer')}"
                        f"（此前{'用户回答' if item.get('source') == 'user' else '默认'}）"
                    )
                    if note not in self.bible.assumptions:
                        self.bible.assumptions.append(note)
                for decision in decisions:
                    note = (
                        f"{decision.get('question')} → {decision.get('answer')}"
                        f"（{decision.get('source')}）"
                    )
                    if note not in self.bible.assumptions:
                        self.bible.assumptions.append(note)
                self.project.save_bible(self.bible)
                self.project.update_stage(
                    "clarify", "done", message=f"{len(decisions)} 项已明确"
                )
                self._emit("clarify", f"澄清完成：{len(decisions)} 项")
            else:
                if prior_state:
                    archive_clarification(self.project, prior_state)
                self.project.update_stage("clarify", "done", message="无需澄清")

            local_issues = validate_bible(self.bible)
            if is_blocking(local_issues):
                local = _local_review("bible", local_issues)
                self._record("bible", local, 0)
                self._emit("preprocess", "圣经本地校验未通过，正在修订")
                self.bible = self.preprocessor.revise(self.bible, local, params, self.profile)
                self.project.save_bible(self.bible)
                remaining = validate_bible(self.bible)
                if is_blocking(remaining):
                    self._needs_user(
                        stage="preprocess",
                        message="圣经在本地规则校验后仍不完整",
                    )
            self.project.save_bible(self.bible)
            self.project.update_stage("preprocess", "done", message="圣经已生成")
            self._emit("preprocess", f"世界观已生成：《{self.bible.title}》")

            # 2. 圣经审查（最多重做一次）
            current_stage = "bible_review"
            self.project.update_stage("bible_review", "running")
            review = self.supervisor.review_bible(self.bible)
            self._record("bible", review, 1)
            if review.verdict != "pass":
                self._emit("bible_review", f"圣经被打回：{review.summary}")
                self.bible = self.preprocessor.revise(self.bible, review, params, self.profile)
                self.project.save_bible(self.bible)
                review2 = self.supervisor.review_bible(self.bible)
                self._record("bible", review2, 2)
                if review2.verdict != "pass":
                    if self._can_accept_warnings(review2):
                        self._accept_warnings("bible_review", review2)
                    else:
                        self._needs_user(
                            stage="bible_review",
                            message="圣经两轮审查仍未通过",
                            review=review2,
                        )
                review = review2
            self.project.update_stage("bible_review", "done", message=review.summary)
            self._emit("bible_review", f"圣经审查通过（{review.score}）")

            # 3. 大纲审查
            current_stage = "outline_review"
            self.project.update_stage("outline_review", "running")
            outline_review = self.supervisor.review_outline(self.bible)
            self._record("outline", outline_review, 1)
            if outline_review.verdict != "pass":
                self._emit("outline_review", f"大纲被打回：{outline_review.summary}")
                self.bible = self.preprocessor.revise(
                    self.bible, outline_review, params, self.profile
                )
                self.project.save_bible(self.bible)
                outline_review2 = self.supervisor.review_outline(self.bible)
                self._record("outline", outline_review2, 2)
                if outline_review2.verdict != "pass":
                    if self._can_accept_warnings(outline_review2):
                        self._accept_warnings("outline_review", outline_review2)
                    else:
                        self._needs_user(
                            stage="outline_review",
                            message="大纲两轮审查仍未通过",
                            review=outline_review2,
                        )
                outline_review = outline_review2
            self.project.update_stage("outline_review", "done", message=outline_review.summary)
            self._emit("outline_review", f"大纲审查通过（{outline_review.score}）")

            state = self.project.load_story_state()
            previous_tail = ""
            all_plans = self.bible.chapter_plans()
            plans = all_plans[: max(1, int(params.chapters))]
            if len(plans) != len(all_plans):
                # 用户要求少于预处理大纲时，把圣经大纲裁到实际要写的章节，
                # 否则终审会把“未写后续章节”判成结构不完整。
                self.bible.outline = {
                    **dict(self.bible.outline),
                    "chapters": [plan.to_dict() for plan in plans],
                }
                self.project.save_bible(self.bible)
            for index, plan in enumerate(plans, 1):
                current_stage = f"chapter_{index:02d}"
                self.project.update_stage(current_stage, "running", message=f"第{index}章")
                self._emit(current_stage, f"正在写第 {index} 章《{plan.title}》")
                draft = self.screenwriter.write(
                    self.bible, plan, state, previous_tail, params, self.profile, index=index
                )
                local_issues = validate_chapter_text(
                    draft.text, draft.meta, self.bible, chapter_id=plan.id
                )
                rounds = 1
                if is_blocking(local_issues):
                    local = _local_review(plan.id, local_issues)
                    self._record(plan.id, local, 0)
                    self.project.save_rejected(index, plan.id, 0, draft.text)
                    self._emit(current_stage, "本地规则校验未通过，正在定向重写")
                    draft = self.screenwriter.revise(
                        self.bible, plan, draft, local, state, previous_tail, params,
                        self.profile, index=index,
                    )
                    rounds = 2
                    remaining = validate_chapter_text(
                        draft.text, draft.meta, self.bible, chapter_id=plan.id
                    )
                    if is_blocking(remaining):
                        self.chapters.append(
                            {
                                "id": plan.id,
                                "title": plan.title,
                                "score": 0,
                                "rounds": rounds,
                                "chars": len(draft.text),
                                "status": "needs_user",
                            }
                        )
                        self._needs_user(
                            stage=current_stage,
                            message=f"第{index}章本地规则校验后仍不通过",
                        )

                review = self.supervisor.review_chapter(
                    self.bible, plan, draft, round_no=1, pov=params.pov
                )
                self._record(plan.id, review, 1)
                while review.verdict != "pass" and rounds <= self.max_revision_rounds:
                    self.project.save_rejected(index, plan.id, rounds, draft.text)
                    self._emit(
                        current_stage,
                        f"第 {index} 章被打回（{review.score}），正在定向重写",
                    )
                    draft = self.screenwriter.revise(
                        self.bible, plan, draft, review, state, previous_tail, params,
                        self.profile, index=index,
                    )
                    rounds += 1
                    local_issues = validate_chapter_text(
                        draft.text, draft.meta, self.bible, chapter_id=plan.id
                    )
                    if is_blocking(local_issues):
                        review = _local_review(plan.id, local_issues)
                        self._record(plan.id, review, rounds)
                        continue
                    review = self.supervisor.review_chapter(
                        self.bible, plan, draft, round_no=rounds, previous_review=review,
                        pov=params.pov,
                    )
                    self._record(plan.id, review, rounds)

                if review.verdict != "pass":
                    if self._can_accept_warnings(review):
                        self._accept_warnings(current_stage, review)
                    else:
                        self.chapters.append(
                            {
                                "id": plan.id,
                                "title": plan.title,
                                "score": review.score,
                                "rounds": rounds,
                                "chars": len(draft.text),
                                "status": "needs_user",
                            }
                        )
                        self._needs_user(
                            stage=current_stage,
                            message=f"第{index}章在 {self.max_revision_rounds} 轮内仍未通过",
                            review=review,
                        )

                self.project.save_chapter(index, plan, draft)
                updates = draft.meta.get("world_updates") or []
                if isinstance(updates, list) and updates:
                    canon_result = apply_updates(
                        self.bible, updates, chapter_id=plan.id, project=self.project
                    )
                    self.canon_updates.extend(canon_result.applied)
                    if canon_result.applied:
                        self._emit(
                            current_stage,
                            f"设定变更：批准 {len(canon_result.applied)} 条",
                        )
                    if canon_result.rejected:
                        for record in canon_result.rejected:
                            self.project.record_decision("canon_rejected", record)
                        self._emit(
                            current_stage,
                            f"设定变更：拒绝 {len(canon_result.rejected)} 条",
                        )
                state = self.project.update_story_state(
                    chapter_id=plan.id,
                    summary=str(draft.meta.get("summary") or plan.summary),
                    tail=draft.text,
                    meta=draft.meta,
                )
                previous_tail = draft.text[-1200:]
                self.chapters.append(
                    {
                        "id": plan.id,
                        "title": plan.title,
                        "score": review.score,
                        "rounds": rounds,
                        "chars": len(draft.text),
                        "status": "pass",
                    }
                )
                self.project.update_stage(
                    current_stage, "done", message=f"通过（{review.score}）"
                )
                self._emit(
                    current_stage,
                    f"第 {index} 章通过（{review.score} 分，{rounds} 轮）",
                )

            # 4. 成稿与终审
            current_stage = "assembling"
            self.project.update_stage("assembling", "running")
            # 从已保存的章节文件重建正文，避免在内存里再拼一次
            full_text = self._assemble_from_disk(plans)
            self.project.update_stage("assembling", "done")
            self._emit("assembling", "三章已合并为成稿")

            current_stage = "final_review"
            self.project.update_stage("final_review", "running")
            final_review = self.supervisor.review_final(self.bible, full_text)
            self._record("final", final_review, 1)
            if final_review.verdict != "pass":
                if self._can_accept_warnings(final_review):
                    self._accept_warnings("final_review", final_review)
                else:
                    self._needs_user(
                        stage="final_review",
                        message="终审未通过",
                        review=final_review,
                    )
            self.project.update_stage("final_review", "done", message=final_review.summary)
            self._emit("final_review", f"终审通过（{final_review.score}）")

            # 5. 质量报告
            current_stage = "quality"
            self.project.update_stage("quality", "running")
            final_status = "needs_user" if self.supervisor_issues else "done"
            quality = self._save_quality(status=final_status)
            self.project.update_stage("quality", "done", message=quality.get("summary", ""))
            self.project.set_status(final_status)
            self._emit("quality", f"质量报告已生成（{quality['score']} 分）；状态：{final_status}")
            return PipelineResult(
                project=self.project,
                bible=self.bible,
                chapters=self.chapters,
                quality=quality,
                status=final_status,
            )
        except PipelineCancelled:
            self.project.update_stage(current_stage, "cancelled", message="用户取消")
            self.project.set_status("cancelled")
            raise
        except PipelineError:
            raise
        except Exception as exc:  # noqa: BLE001 - 统一记录失败现场
            self.project.record_error(current_stage, str(exc))
            raise PipelineError(
                str(self.project.data.get("id")),
                current_stage,
                str(exc),
            ) from exc

    def _assemble_from_disk(self, plans: list[ChapterPlan]) -> str:
        chapters: list[tuple[ChapterPlan, ChapterDraft]] = []
        for index, plan in enumerate(plans, 1):
            path = self.project.path(self.project.chapter_path(index))
            if not path.is_file():
                raise PipelineError(
                    str(self.project.data.get("id")),
                    "assembling",
                    f"缺少已通过的章节文件：{path.name}",
                )
            text = path.read_text(encoding="utf-8")
            # 去掉章节标题行，保留正文
            lines = text.splitlines()
            body = "\n".join(lines[2:]).strip() if len(lines) >= 2 else text.strip()
            chapters.append((plan, ChapterDraft(text=body, meta={})))
        self.project.assemble_manuscript(self.bible, chapters)
        return self.project.read_text("manuscript/full.md")
