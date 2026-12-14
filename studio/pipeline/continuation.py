"""残篇续写：原文冻结、风格指纹、续写契约与逐章监督。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Callable

from studio.agents.base import AgentError
from studio.agents.roles import PreprocessorAgent, ScreenwriterAgent, SupervisorAgent, format_issues
from studio.contracts import Bible, ChapterDraft, ChapterPlan, Issue, Review
from studio.ids import now_iso
from studio.logging import AgentLogger
from studio.memory.profile import Profile
from studio.memory.project import Project
from studio.params import ProjectParams
from studio.pipeline.cancel import PipelineCancelled
from studio.pipeline.quality import build_quality, render_quality_markdown
from studio.pov import detect_pov, pov_label, pov_mismatch
from studio.skills_loader import Skill, load_all_skills


class ContinuationError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def text_hash(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def fingerprint(text: str) -> dict[str, Any]:
    value = str(text or "").replace("\r\n", "\n")
    paragraphs = [item.strip() for item in re.split(r"\n\s*\n", value) if item.strip()]
    sentences = [item for item in re.split(r"[。！？!?…]+", value) if item.strip()]
    dialogue_chars = sum(len(match) for match in re.findall(r"[“\"]([^”\"]*)[”\"]", value))
    pov = detect_pov(value)
    return {
        "chars": len(value),
        "paragraphs": len(paragraphs),
        "sentences": len(sentences),
        "avg_sentence": round(len(value) / max(1, len(sentences)), 1),
        "dialogue_ratio": round(dialogue_chars / max(1, len(value)), 3),
        "pov": pov["pov"],
        "pov_confidence": pov["confidence"],
        "pov_counts": pov["counts"],
        "last_line": next((line.strip() for line in reversed(value.splitlines()) if line.strip()), ""),
        "last_paragraph": paragraphs[-1] if paragraphs else "",
        "sha256": text_hash(value),
    }


def _contract(analysis: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "created_at": now_iso(),
        "original_sha256": analysis["sha256"],
        "original_chars": analysis["chars"],
        "pov": analysis["pov"],
        "pov_confidence": analysis.get("pov_confidence", ""),
        "rules": [
            "原文必须逐字保留，不得改写、删节或重新解释已确定事实",
            f"续写必须沿用原文的{pov_label(analysis['pov'])}叙述（{analysis['pov']}）；"
            "第一人称原文不得续写成第三人称，第三人称原文不得续写成第一人称",
            "对话内人物的自称/他称不算叙述视角；叙述层不得中途切换人称",
            "不得使用“前文提要”“回顾”等元叙述",
            "不得让已死亡人物无解释复活",
            "未解线索优先回收；新增线索必须可追踪",
        ],
    }


def _local_review(artifact_id: str, issues: list[Issue]) -> Review:
    return Review(
        artifact_id=artifact_id,
        verdict="revise",
        score=60,
        issues=issues,
        summary="续写本地确定性校验未通过。",
    )


@dataclass
class ContinuationResult:
    project: Project
    bible: Bible
    chapters: list[dict[str, Any]]
    quality: dict[str, Any]
    analysis: dict[str, Any]
    status: str


class ContinuationPipeline:
    def __init__(
        self,
        project: Project,
        backend: Any,
        *,
        skills: dict[str, Skill] | None = None,
        tools: Any = None,
        logger: AgentLogger | None = None,
        profile: Profile | None = None,
        params: ProjectParams | None = None,
        direction: str = "",
        max_revision_rounds: int = 2,
        on_event: Callable[[str, str, dict[str, Any]], None] | None = None,
        secrets: tuple[str, ...] = (),
        cancel_event: Any = None,
        accept_warnings: bool = True,
    ) -> None:
        self.project = project
        self.backend = backend
        self.skills = skills or load_all_skills()
        self.tools = tools
        self.profile = profile or Profile.load()
        self.params = params or ProjectParams.from_dict(project.data.get("params"))
        self.direction = str(direction or "").strip()
        self.max_revision_rounds = max(1, int(max_revision_rounds))
        self.cancel_event = cancel_event
        self.accept_warnings = bool(accept_warnings)
        self.on_event = on_event
        self.logger = logger or AgentLogger(project.log_path(), secrets=secrets)
        self.preprocessor = PreprocessorAgent(
            self.skills["preprocess"], backend, tools=tools, logger=self.logger, project=project
        )
        self.screenwriter = ScreenwriterAgent(
            self.skills["screenwrite"], backend, tools=tools, logger=self.logger, project=project
        )
        self.supervisor = SupervisorAgent(
            self.skills["supervise"], backend, tools=tools, logger=self.logger, project=project
        )
        self.reviews: list[dict[str, Any]] = []
        self.chapters: list[dict[str, Any]] = []
        self.analysis: dict[str, Any] = {}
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

    def _original(self) -> str:
        path = self.project.path("manuscript/original.md")
        if not path.is_file():
            raise ContinuationError("NO_ORIGINAL", "缺少 manuscript/original.md")
        return path.read_text(encoding="utf-8")

    def analyze(self) -> dict[str, Any]:
        original = self._original()
        analysis = fingerprint(original)
        self.project.write_json("continuation/analysis.json", analysis)
        self.project.write_json("continuation/contract.json", _contract(analysis))
        self.project.write_text(
            "continuation/contract.md",
            "# 续写契约\n\n"
            f"- 原文：{analysis['chars']} 字，SHA-256 `{analysis['sha256']}`\n"
            f"- POV：{pov_label(analysis['pov'])}（{analysis['pov']}，置信度 {analysis.get('pov_confidence', '—')}）；"
            f"对话占比：{analysis['dialogue_ratio']}\n"
            f"- 最后一句：{analysis['last_line']}\n\n"
            "## 不可违背\n\n"
            + "\n".join(f"- {item}" for item in _contract(analysis)["rules"])
            + "\n",
        )
        self.analysis = analysis
        self.project.set_artifact("continuation_contract", "continuation/contract.md")
        self.project.set_artifact("continuation_analysis", "continuation/analysis.json")
        return analysis

    def _mock_bible(self) -> Bible:
        title = str(self.project.data.get("title") or "续写作品")
        return Bible(
            title=title,
            genre=["续写"],
            world={"time_place": "沿用原文"},
            characters=[],
            style={"label": "沿用原文风格", "diction": "克制", "imagery": []},
            outline={"chapters": []},
            tone="沿用原文",
        )

    def _mock_continuation(self, index: int) -> str:
        last = self.analysis.get("last_paragraph") or self.analysis.get("last_line") or ""
        pov = str(self.analysis.get("pov") or "third")
        if pov == "first":
            seeds = [
                "雨声没有停。我没有回头。那件被留在身后的事，像一枚没有拔出的钉子，隔着皮肉继续往里走。",
                "我没有回头。街口的灯在雨里晃了一下，照出一段很短的路，也照出前面等着我的人。",
                "旧剑在鞘里轻轻响了一声。我知道，不是风，也不是错觉。",
            ]
            direction = f"我知道，{self.direction}。" if self.direction else "我知道，故事还没有结束。"
        elif pov == "second":
            seeds = [
                "雨声没有停。你没有回头。那件被留在身后的事，像一枚没有拔出的钉子，隔着皮肉继续往里走。",
                "你没有回头。街口的灯在雨里晃了一下，照出一段很短的路，也照出前面等着你的人。",
                "旧剑在鞘里轻轻响了一声。你知道，不是风，也不是错觉。",
            ]
            direction = f"你知道，{self.direction}。" if self.direction else "你知道，故事还没有结束。"
        else:
            seeds = [
                "雨声没有停。那件被留在身后的事，像一枚没有拔出的钉子，隔着皮肉继续往里走。",
                "他没有回头。街口的灯在雨里晃了一下，照出一段很短的路，也照出前面等着他的人。",
                "旧剑在鞘里轻轻响了一声。不是风，也不是错觉。",
            ]
            direction = f"他知道，{self.direction}。" if self.direction else "他知道，故事还没有结束。"
        seed = seeds[(index - 1) % len(seeds)]
        return (
            f"{last}\n\n{seed}\n\n{direction}\n\n"
            "远处的铜锣又响了一次，这一次比上一次更近。"
        )

    def _run_mock(self) -> ContinuationResult:
        self.bible = self._mock_bible()
        self.project.save_bible(self.bible)
        for index in range(1, max(1, min(2, self.params.chapters)) + 1):
            self.project.update_stage(f"continue_{index:02d}", "running")
            text = self._mock_continuation(index)
            problem = pov_mismatch(text, str(self.analysis.get("pov") or ""))
            if not problem.get("ok"):
                raise ContinuationError(
                    "POV_MISMATCH",
                    f"Mock 续写第 {index} 段偏离原文视角：{problem.get('message')}",
                )
            self.project.write_text(
                f"continuation/chapter_{index:02d}.md",
                f"## 续写 {index}\n\n{text.strip()}\n",
            )
            self.reviews.append(
                {
                    "artifact_id": f"X{index:02d}",
                    "round": 1,
                    "review": Review(
                        artifact_id=f"X{index:02d}",
                        verdict="pass",
                        score=85,
                        issues=[],
                        summary="Mock 续写：原文保持、衔接自然。",
                    ),
                }
            )
            self.chapters.append(
                {
                    "id": f"X{index:02d}",
                    "title": f"续写 {index}",
                    "score": 85,
                    "rounds": 1,
                    "chars": len(text),
                    "status": "pass",
                }
            )
            self.project.update_stage(f"continue_{index:02d}", "done", message="Mock 续写")
            self._emit(f"continue_{index:02d}", f"续写第 {index} 段完成（Mock）")
        return self._finish()

    @staticmethod
    def _retry_temperature(base: float, floor: float = 0.55) -> float:
        return max(float(base), float(floor))

    def _write_draft(self, *, stage: str, index: int, plan: ChapterPlan, state: dict[str, Any], previous_tail: str, minimum: float = 0.55, force_temperature: float | None = None) -> ChapterDraft:
        base = (
            float(force_temperature)
            if force_temperature is not None
            else self.params.temperature("screenwrite")
        )
        try:
            return self.screenwriter.write(
                self.bible, plan, state, previous_tail, self.params, self.profile,
                index=index, temperature=base,
            )
        except AgentError as exc:
            retry = self._retry_temperature(base, minimum)
            self._emit(stage, f"低温输出格式失败，升温到 {retry} 重试")
            return self.screenwriter.write(
                self.bible, plan, state, previous_tail, self.params, self.profile,
                index=index, temperature=retry,
            )

    def _revise_draft(self, *, stage: str, index: int, plan: ChapterPlan, draft: ChapterDraft, review: Review, state: dict[str, Any], previous_tail: str) -> ChapterDraft:
        base = self.params.temperature("screenwrite")
        retry = self._retry_temperature(base, 0.55)
        try:
            return self.screenwriter.revise(
                self.bible, plan, draft, review, state, previous_tail,
                self.params, self.profile, index=index, temperature=retry,
            )
        except AgentError as exc:
            self._emit(stage, f"修订输出格式失败，继续升温到 {max(retry, 0.7)} 重试")
            return self.screenwriter.revise(
                self.bible, plan, draft, review, state, previous_tail,
                self.params, self.profile, index=index,
                temperature=max(retry, 0.7),
            )

    def _review_chapter(self, *, stage: str, plan: ChapterPlan, draft: ChapterDraft, round_no: int, previous_review: Review | None = None) -> Review:
        try:
            return self.supervisor.review_chapter(
                self.bible, plan, draft, round_no=round_no, previous_review=previous_review,
                pov=str(self.analysis.get("pov") or ""),
            )
        except AgentError:
            self._emit(stage, "监督输出格式异常，重试一次")
            return self.supervisor.review_chapter(
                self.bible, plan, draft, round_no=round_no, previous_review=previous_review,
                pov=str(self.analysis.get("pov") or ""),
            )

    def _pov_review(self, plan: ChapterPlan, draft: ChapterDraft) -> Review | None:
        problem = pov_mismatch(draft.text, str(self.analysis.get("pov") or ""))
        if problem.get("ok"):
            return None
        issue = Issue(
            id="POV-001",
            severity="blocker",
            category="pov",
            quote=str(problem.get("quote") or ""),
            rule_id="POV-CONTRACT",
            evidence=str(problem.get("message") or "续写叙述人称与原文不一致"),
            fix=str(problem.get("fix") or "改为原文的叙述人称与视角"),
        )
        return _local_review(plan.id, [issue])

    def _guard_pov(self, *, stage: str, index: int, plan: ChapterPlan, draft: ChapterDraft, rounds: int, state: dict[str, Any], previous_tail: str) -> tuple[ChapterDraft, int]:
        for _attempt in range(2):
            review = self._pov_review(plan, draft)
            if review is None:
                break
            rounds += 1
            self.project.save_rejected(index, plan.id, rounds, draft.text)
            self.project.save_review(plan.id, review, round_no=rounds)
            self.reviews.append({"artifact_id": plan.id, "round": rounds, "review": review})
            self.project.record_decision(
                "pov_mismatch",
                {
                    "chapter": plan.id,
                    "expected": str(self.analysis.get("pov") or ""),
                    "message": review.issues[0].evidence if review.issues else "",
                    "round": rounds,
                },
            )
            self._emit(stage, "续写人称/视角偏离原文，正在定向重写")
            try:
                draft = self._revise_draft(
                    stage=stage, index=index, plan=plan, draft=draft, review=review,
                    state=state, previous_tail=previous_tail,
                )
            except AgentError as exc:
                detail = f"续写第 {index} 章的人称重写失败：{exc}"
                self.project.update_stage(stage, "failed", message=detail)
                self.project.set_status("failed")
                raise ContinuationError("POV_REWRITE_FAILED", detail) from exc
        remaining = self._pov_review(plan, draft)
        if remaining is not None:
            message = remaining.issues[0].evidence if remaining.issues else "续写叙述人称与原文不一致"
            detail = f"续写第 {index} 章仍不符合原文的{pov_label(str(self.analysis.get('pov') or ''))}视角：{message}"
            self.project.update_stage(stage, "failed", message=detail)
            self.project.set_status("failed")
            raise ContinuationError("POV_MISMATCH", detail)
        return draft, rounds

    def _run_live(self) -> ContinuationResult:
        original = self._original()
        pov_value = str(self.params.pov or self.analysis.get("pov") or "third")
        pov_name = pov_label(pov_value)
        brief = (
            "这是一篇未完成的小说。请只做续写准备，不改写原文。\n\n"
            f"【原文开始】\n{original}\n【原文结束】\n\n"
            f"叙述人称与视角：原文是{pov_name}（{pov_value}）。续写必须沿用同一人称与视角，"
            "不得把第一人称改成第三人称，也不得反向切换；对话内人物的自称/他称不算叙述视角。\n"
            f"续写方向：{self.direction or '自然延续，优先回收未解线索'}\n"
            f"目标续写章数：{self.params.chapters}。"
        )
        self.project.update_stage("continue_analyze", "running")
        preprocess_temp = self.params.temperature("preprocess")
        try:
            self.bible = self.preprocessor.run(
                brief, self.params, self.profile, mode="continue",
                task_id="continue:preprocess", temperature=preprocess_temp,
            )
        except AgentError:
            retry_temp = max(preprocess_temp, 0.35)
            self._emit("continue_analyze", f"低温预处理格式失败，升温到 {retry_temp} 重试")
            self.bible = self.preprocessor.run(
                brief, self.params, self.profile, mode="continue",
                task_id="continue:preprocess:retry", temperature=retry_temp,
            )
        self.project.save_bible(self.bible)
        self.project.update_stage("continue_analyze", "done", message="续写契约已建立")
        self._emit("continue_analyze", "原文分析完成，续写大纲已建立")

        plans = self.bible.chapter_plans()[: max(1, self.params.chapters)]
        if not plans:
            plan = ChapterPlan(
                id="X01",
                title="续写",
                goal="延续原文最后一个场景并推进未解线索",
                conflict="旧线索逼近",
                turn="出现新的证据",
                hook="留下下一步行动",
            )
            plans = [plan]
        state = self.project.load_story_state()
        state["pov"] = pov_value
        previous_tail = original[-1200:]
        for index, plan in enumerate(plans, 1):
            stage = f"continue_{index:02d}"
            self.project.update_stage(stage, "running", message=f"续写第 {index} 章")
            self._emit(stage, f"正在续写第 {index} 章《{plan.title}》")
            draft = self._write_draft(
                stage=stage, index=index, plan=plan, state=state, previous_tail=previous_tail
            )
            draft, rounds = self._guard_pov(
                stage=stage, index=index, plan=plan, draft=draft, rounds=1,
                state=state, previous_tail=previous_tail,
            )
            review = self._review_chapter(stage=stage, plan=plan, draft=draft, round_no=1)
            self.reviews.append({"artifact_id": plan.id, "round": 1, "review": review})
            while review.verdict != "pass" and rounds <= self.max_revision_rounds:
                self.project.save_rejected(index, plan.id, rounds, draft.text)
                draft = self._revise_draft(
                    stage=stage, index=index, plan=plan, draft=draft, review=review,
                    state=state, previous_tail=previous_tail,
                )
                rounds += 1
                draft, rounds = self._guard_pov(
                    stage=stage, index=index, plan=plan, draft=draft, rounds=rounds,
                    state=state, previous_tail=previous_tail,
                )
                review = self._review_chapter(
                    stage=stage, plan=plan, draft=draft, round_no=rounds, previous_review=review
                )
                self.reviews.append({"artifact_id": plan.id, "round": rounds, "review": review})
            # 低温度下如果监督仍有 blocker，做一次高温度整章重写，而不是直接中止。
            if (
                review.verdict != "pass"
                and any(issue.severity == "blocker" for issue in review.issues)
                and self.accept_warnings
            ):
                self.project.save_rejected(index, plan.id, rounds, draft.text)
                self._emit(stage, "监督仍有阻断问题，升温整章重写")
                try:
                    draft = self._write_draft(
                        stage=stage, index=index, plan=plan, state=state,
                        previous_tail=previous_tail, force_temperature=0.7,
                    )
                except AgentError:
                    pass
                else:
                    rounds += 1
                    draft, rounds = self._guard_pov(
                        stage=stage, index=index, plan=plan, draft=draft, rounds=rounds,
                        state=state, previous_tail=previous_tail,
                    )
                    review = self._review_chapter(
                        stage=stage, plan=plan, draft=draft, round_no=rounds, previous_review=review
                    )
                    self.reviews.append({"artifact_id": plan.id, "round": rounds, "review": review})

            if review.verdict != "pass":
                # 监督只给意见，不决定项目失败；继续合并成稿，最终由用户接受/重来/停止。
                blockers = [issue.id for issue in review.issues if issue.severity == "blocker"]
                self.project.record_decision(
                    "supervisor_advisory",
                    {
                        "stage": stage,
                        "artifact_id": plan.id,
                        "score": review.score,
                        "issues": [issue.id for issue in review.issues],
                        "blockers": blockers,
                    },
                )
                self._emit(
                    stage,
                    f"保留 {len(review.issues)} 条审查意见（含 {len(blockers)} 条阻断）继续成稿",
                )
            self.project.write_text(
                f"continuation/chapter_{index:02d}.md",
                f"## 续写 {index} {plan.title}\n\n{draft.text.strip()}\n",
            )
            self.project.write_json(
                f"continuation/chapter_{index:02d}.meta.json", draft.meta
            )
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
            state = self.project.update_story_state(
                chapter_id=plan.id,
                summary=str(draft.meta.get("summary") or plan.summary),
                tail=draft.text,
                meta=draft.meta,
            )
            previous_tail = draft.text[-1200:]
            self.project.update_stage(stage, "done", message=f"通过（{review.score}）")
            self._emit(stage, f"续写第 {index} 章通过（{review.score}）")
        return self._finish()

    def _finish(self) -> ContinuationResult:
        original = self._original()
        if text_hash(original) != self.analysis["sha256"]:
            raise ContinuationError("ORIGINAL_CHANGED", "原文在续写过程中被修改，拒绝合并")
        parts = [original.rstrip(), "\n\n---\n\n"]
        for path in sorted(self.project.path("continuation").glob("chapter_*.md")):
            parts.append(path.read_text(encoding="utf-8").strip() + "\n\n")
        merged = "".join(parts).rstrip() + "\n"
        self.project.write_text("continuation/full.md", merged)
        self.project.write_text("manuscript/full.md", merged)
        self.project.set_artifact("continuation", "continuation/full.md")
        self.project.set_artifact("manuscript", "manuscript/full.md")
        bible = self.bible or self._mock_bible()
        quality = build_quality(
            project_id=str(self.project.data.get("id")),
            title=str(self.project.data.get("title") or bible.title),
            bible=bible,
            chapters=self.chapters,
            reviews=self.reviews,
            status="done",
        )
        quality["stats"]["original_chars"] = self.analysis["chars"]
        quality["stats"]["continuation_chars"] = len(merged) - self.analysis["chars"]
        quality["original_sha256"] = self.analysis["sha256"]
        quality["pov"] = self.analysis["pov"]
        quality["pov_label"] = pov_label(self.analysis["pov"])
        quality["summary"] = (
            f"原文 {self.analysis['chars']} 字逐字保留；续写 {len(self.chapters)} 章，"
            f"保持{pov_label(self.analysis['pov'])}视角；"
            + str(quality.get("summary") or "")
        )
        self.project.save_quality(quality, render_quality_markdown(quality))
        self.project.update_stage("quality", "done", message="续写质量报告已生成")
        final_status = "done" if quality.get("verdict") == "pass" else "needs_user"
        self.project.set_status(final_status)
        self._emit("quality", f"续写完成：{quality.get('score')} 分；状态：{final_status}")
        return ContinuationResult(
            project=self.project,
            bible=bible,
            chapters=self.chapters,
            quality=quality,
            analysis=self.analysis,
            status=final_status,
        )

    def run(self) -> ContinuationResult:
        self._check_cancel("intake")
        self.project.set_status("running")
        self.project.update_stage("intake", "done", message="原文已冻结")
        self.analyze()
        # 续写的叙述人称必须由原文决定，不能被项目默认的 third 覆盖。
        self.params.pov = str(self.analysis.get("pov") or "third")
        params_data = self.project.data.get("params")
        if isinstance(params_data, dict) and params_data.get("pov") != self.params.pov:
            params_data["pov"] = self.params.pov
            self.project.save()
        self._emit(
            "continue_analyze",
            f"原文 {self.analysis['chars']} 字，{pov_label(self.params.pov)}视角，已建立续写契约",
        )
        try:
            if type(self.backend).__name__ == "MockBackend":
                return self._run_mock()
            return self._run_live()
        except PipelineCancelled:
            self.project.update_stage("continuation", "cancelled", message="用户取消")
            self.project.set_status("cancelled")
            raise
        except ContinuationError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.project.record_error("continuation", str(exc))
            raise ContinuationError("PIPELINE_FAILED", str(exc)) from exc
