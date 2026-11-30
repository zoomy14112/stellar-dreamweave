"""文本流水线的三个角色 Agent：预处理、编剧、监督。"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from studio.agents.base import AgentError, SubAgent
from studio.contracts import Bible, ChapterDraft, ChapterPlan, Review
from studio.memory.context import ContextBlock
from studio.memory.profile import Profile
from studio.params import ProjectParams
from studio.skills_loader import Skill


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def format_bible(bible: Bible, *, include_outline: bool = True) -> str:
    lines = [
        f"# 圣经：{bible.title}",
        f"题材：{'、'.join(bible.genre)}；基调：{bible.tone}",
        f"时代地点：{bible.world.get('time_place', '')}",
        "",
        "## 世界规则",
    ]
    for rule in bible.rules:
        lines.append(
            f"- {rule.get('id', '')}：{rule.get('statement', '')}"
            + (
                "；约束：" + "、".join(_as_list(rule.get("constraints")))
                if rule.get("constraints")
                else ""
            )
        )
    locations = bible.world.get("locations") if isinstance(bible.world, dict) else None
    if isinstance(locations, list) and locations:
        lines.extend(["", "## 场景地点"])
        for item in locations:
            if not isinstance(item, Mapping):
                continue
            aliases = "、".join(_as_list(item.get("aliases")))
            bits = [
                f"- {item.get('id', '')} {item.get('name', '')}",
                f"别名 {aliases or '无'}",
            ]
            for key, label in (("time", "时间"), ("lighting", "光线"), ("description", "描述")):
                if str(item.get(key) or "").strip():
                    bits.append(f"{label} {item[key]}")
            lines.append("：".join([bits[0], "；".join(bits[1:])]))
    lines.extend(["", "## 人物"])
    for character in bible.characters:
        personality = character.get("personality")
        speech = character.get("speech")
        personality = personality if isinstance(personality, dict) else {}
        speech = speech if isinstance(speech, dict) else {}
        appearance = character.get("appearance")
        appearance = appearance if isinstance(appearance, dict) else {}
        placeholders = {"原文未描写", "未描写", "未知", "未提及", "无", "不详", "未说明"}
        appearance_text = "、".join(
            f"{key}:{value}"
            for key, value in appearance.items()
            if str(value).strip() and str(value).strip() not in placeholders
        )
        aliases = "、".join(_as_list(character.get("aliases")))
        lines.append(
            f"- {character.get('id', '')} {character.get('name', '')}"
            f"（{character.get('role', '')}，{character.get('age', '')}）："
            f"别名 {aliases or '无'}；外观 {appearance_text or '未填写'}；"
            f"特质 {'、'.join(_as_list(personality.get('traits')))}；"
            f"缺陷 {personality.get('flaw', '')}；"
            f"说话 {speech.get('rhythm', '')} / {speech.get('vocabulary', '')}；"
            f"知识边界 {'、'.join(_as_list(character.get('knowledge_boundary')))}"
        )
    lines.extend(["", "## 风格卡"])
    style = bible.style
    lines.append(
        f"- {style.get('id', '')} {style.get('label', '')}："
        f"用词 {style.get('diction', '')}；句式 {style.get('rhythm', '')}；"
        f"意象 {'、'.join(_as_list(style.get('imagery')))}；"
        f"禁忌 {'、'.join(_as_list(style.get('taboos')))}"
    )
    if include_outline:
        lines.extend(["", "## 分章大纲"])
        for chapter in bible.chapter_plans():
            lines.append(
                f"- {chapter.id}《{chapter.title}》：目标 {chapter.goal}；"
                f"冲突 {chapter.conflict}；转折 {chapter.turn}；钩子 {chapter.hook}"
            )
    if bible.assumptions:
        lines.extend(["", "## 已做假设", *[f"- {item}" for item in bible.assumptions]])
    return "\n".join(lines)


def format_state(state: dict[str, Any]) -> str:
    if not state:
        return "暂无故事状态。"
    lines = [f"当前章节：{state.get('chapter') or '无'}"]
    chapters = state.get("chapters") or []
    if chapters:
        lines.append("前情摘要：")
        for item in chapters[-3:]:
            if isinstance(item, dict):
                lines.append(f"- {item.get('id', '')}：{item.get('summary', '')}")
    facts = state.get("facts") or []
    if facts:
        lines.append("已确定事实：")
        for fact in facts[-8:]:
            if isinstance(fact, dict):
                lines.append(f"- {fact.get('statement', '')}")
    threads = state.get("threads") or []
    if threads:
        lines.append("未解线索：")
        for thread in threads[-8:]:
            if isinstance(thread, dict):
                lines.append(f"- {thread.get('note', '')}")
    return "\n".join(lines)


def format_issues(review: Review) -> str:
    if not review.issues:
        return "无问题。"
    return "\n".join(
        f"- [{issue.severity}] {issue.id}（{issue.category}，规则 {issue.rule_id}）："
        f"引用「{issue.quote}」；证据：{issue.evidence}；修复：{issue.fix}"
        for issue in review.issues
    )


class PreprocessorAgent:
    def __init__(
        self,
        skill: Skill,
        backend: Any,
        *,
        tools: Any = None,
        logger: Any = None,
        project: Any = None,
    ) -> None:
        self.agent = SubAgent(
            skill, backend, tools=tools, logger=logger, project=project,
            context_budget=6000,
        )

    def run(
        self,
        brief: str,
        params: ProjectParams,
        profile: Profile,
        *,
        mode: str = "wish",
        task_id: str = "preprocess",
        temperature: float | None = None,
        prior_clarifications: list[dict[str, Any]] | None = None,
    ) -> Bible:
        blocks = [
            ContextBlock("USER-BRIEF", "brief", brief, priority=0),
            ContextBlock("PROFILE", "profile", profile.summary(), priority=2),
            ContextBlock("PARAMS", "params", _json(params.to_dict()), priority=1),
        ]
        if prior_clarifications:
            blocks.append(
                ContextBlock(
                    "PRIOR-CLARIFICATIONS",
                    "clarification",
                    _json(prior_clarifications),
                    priority=0,
                )
            )
        mode_label = {"wish": "许愿式创作", "continue": "残篇续写", "vn": "视觉小说"}.get(mode, mode)
        task = (
            f"请为「{mode_label}」模式建立创作契约。\n"
            f"用户简报见 USER-BRIEF。目标章数：{params.chapters}；长度：{params.length}；"
            f"内容分级：{params.rating}；POV：{params.pov}；时态：{params.tense}。\n"
            "输出符合 schema 的圣经 JSON；需要提问时放进 questions，替用户做的决定放进 assumptions。\n"
        )
        if prior_clarifications:
            task += (
                "PRIOR-CLARIFICATIONS 是用户此前已经回答、接受默认或确认过的事项："
                "必须作为既定约束沿用，不要重复提问，也不要让新问题覆盖这些决定；"
                "只有确实尚未解决、且会影响创作的新歧义才放进 questions。\n"
            )
        task += (
            "人物提取硬要求：\n"
            "- name 必须是原文中真实出现的人名；不得把「他/她/我/你/掌柜/声音/众人」等代词或称谓当人名；\n"
            "- 同一人物的别名、昵称、称谓合并到 aliases，不要拆成多个角色；id 使用 CH-### 且唯一；\n"
            "- appearance 必须是具体可见特征（hair/eyes/outfit/build/age 等），不要只写气质；\n"
            "- 原文没有明确描写时，请给出与时代/身份/气质一致、可跨图复用的具体设计，不要写「原文未描写」「未知」；\n"
            "- speech 要写句长、用词、语气词、回避方式；关系写到具体对象；\n"
            "- 视觉小说模式：在 world.locations 列出可复用地点（id/name/aliases/description），"
            "同一地点的别名必须合并；每个地点只对应一个背景概念，供导演与作画复用，"
            "不要为每个场景或情绪拆出新的地点。\n"
            "- 视觉小说模式还要列出场景/地点与人物出场关系，供导演分镜。"
        )
        result = self.agent.run(
            task,
            context_blocks=blocks,
            task_id=task_id,
            output_mode="json",
            temperature=(
                float(temperature)
                if temperature is not None
                else params.temperature("preprocess")
            ),
        )
        if not isinstance(result.output, dict):
            raise AgentError("preprocess", "BAD_OUTPUT", "预处理输出不是 JSON 对象")
        bible = Bible.from_dict(result.output)
        if not bible.chapter_plans():
            raise AgentError("preprocess", "EMPTY_OUTLINE", "预处理没有产出分章大纲")
        return bible

    def revise(self, bible: Bible, review: Review, params: ProjectParams, profile: Profile) -> Bible:
        blocks = [
            ContextBlock("BIBLE", "bible", _json(bible.to_dict()), priority=0),
            ContextBlock("FEEDBACK", "feedback", format_issues(review), priority=0),
            ContextBlock("PROFILE", "profile", profile.summary(), priority=2),
        ]
        task = (
            "上一版圣经被监督打回。请根据 FEEDBACK 逐条修正，保留已通过的部分；"
            "输出完整的新圣经 JSON，而不是补丁。"
        )
        result = self.agent.run(
            task,
            context_blocks=blocks,
            task_id="preprocess:revise",
            output_mode="json",
            temperature=params.temperature("preprocess"),
        )
        if not isinstance(result.output, dict):
            raise AgentError("preprocess", "BAD_OUTPUT", "预处理修订输出不是 JSON 对象")
        return Bible.from_dict(result.output)

    def refine(self, bible: Bible, decisions: list[dict[str, Any]], params: ProjectParams, profile: Profile) -> Bible:
        """用户已回答澄清问题后，按回答修订圣经。"""
        blocks = [
            ContextBlock("BIBLE", "bible", _json(bible.to_dict()), priority=0),
            ContextBlock("CLARIFICATIONS", "decisions", _json(decisions), priority=0),
            ContextBlock("PROFILE", "profile", profile.summary(), priority=2),
        ]
        task = (
            "用户已回答澄清问题。请根据 CLARIFICATIONS 修订圣经（世界观/人物/大纲/风格），"
            "保留已通过的部分；输出完整的新圣经 JSON。用户明确回答优先于默认假设。"
        )
        result = self.agent.run(
            task,
            context_blocks=blocks,
            task_id="preprocess:clarify",
            output_mode="json",
            temperature=params.temperature("preprocess"),
        )
        if not isinstance(result.output, dict):
            raise AgentError("preprocess", "BAD_OUTPUT", "澄清修订输出不是 JSON 对象")
        return Bible.from_dict(result.output)


class ScreenwriterAgent:
    def __init__(
        self,
        skill: Skill,
        backend: Any,
        *,
        tools: Any = None,
        logger: Any = None,
        project: Any = None,
    ) -> None:
        self.agent = SubAgent(
            skill, backend, tools=tools, logger=logger, project=project,
            context_budget=8000,
        )

    def _blocks(
        self,
        bible: Bible,
        plan: ChapterPlan,
        state: dict[str, Any],
        previous_tail: str,
        profile: Profile,
        params: ProjectParams,
        *,
        draft: ChapterDraft | None = None,
        review: Review | None = None,
    ) -> list[ContextBlock]:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("CHAPTER-PLAN", "outline", _json(plan.to_dict()), priority=0),
            ContextBlock("STORY-STATE", "state", format_state(state), priority=1),
            ContextBlock("PROFILE", "profile", profile.summary(), priority=2),
            ContextBlock("PARAMS", "params", _json(params.to_dict()), priority=2),
        ]
        if previous_tail.strip():
            blocks.append(ContextBlock("PREVIOUS", "recent_text", previous_tail[-1600:], priority=2))
        if draft is not None:
            blocks.append(ContextBlock("DRAFT", "draft", draft.text, priority=0))
        if review is not None:
            blocks.append(ContextBlock("FEEDBACK", "feedback", format_issues(review), priority=0))
        return blocks

    def write(
        self,
        bible: Bible,
        plan: ChapterPlan,
        state: dict[str, Any],
        previous_tail: str,
        params: ProjectParams,
        profile: Profile,
        *,
        index: int,
        temperature: float | None = None,
    ) -> ChapterDraft:
        task = (
            f"写第 {index} 章《{plan.title}》。\n"
            f"本章目标：{plan.goal}\n冲突：{plan.conflict}\n转折：{plan.turn}\n钩子：{plan.hook}\n"
            "只写本章；遵守圣经与风格卡；正文末尾必须带 <<<META ... META>>> 元信息块。"
        )
        result = self.agent.run(
            task,
            context_blocks=self._blocks(bible, plan, state, previous_tail, profile, params),
            task_id=f"chapter:{plan.id}",
            output_mode="prose_meta",
            temperature=(
                float(temperature)
                if temperature is not None
                else params.temperature("screenwrite")
            ),
        )
        return self._draft(result)

    def revise(
        self,
        bible: Bible,
        plan: ChapterPlan,
        draft: ChapterDraft,
        review: Review,
        state: dict[str, Any],
        previous_tail: str,
        params: ProjectParams,
        profile: Profile,
        *,
        index: int,
        temperature: float | None = None,
    ) -> ChapterDraft:
        task = (
            f"第 {index} 章《{plan.title}》被监督打回。只修改 FEEDBACK 标记的段落，"
            "保留已通过部分，逐条回应问题；输出完整正文 + 元信息块。"
        )
        result = self.agent.run(
            task,
            context_blocks=self._blocks(
                bible, plan, state, previous_tail, profile, params,
                draft=draft, review=review,
            ),
            task_id=f"chapter:{plan.id}:revise",
            output_mode="prose_meta",
            temperature=(
                float(temperature)
                if temperature is not None
                else params.temperature("screenwrite")
            ),
        )
        return self._draft(result)

    @staticmethod
    def _draft(result: Any) -> ChapterDraft:
        output = result.output
        if not isinstance(output, dict) or not isinstance(output.get("text"), str):
            raise AgentError("screenwrite", "BAD_OUTPUT", "编剧输出不是正文+元信息")
        meta = output.get("meta")
        if not isinstance(meta, dict):
            raise AgentError("screenwrite", "BAD_META", "编剧输出缺少元信息对象")
        text = output["text"].strip()
        if not text:
            raise AgentError("screenwrite", "EMPTY_TEXT", "编剧输出为空")
        return ChapterDraft(text=text, meta=meta, raw=result.raw)


class SupervisorAgent:
    def __init__(
        self,
        skill: Skill,
        backend: Any,
        *,
        tools: Any = None,
        logger: Any = None,
        project: Any = None,
    ) -> None:
        self.agent = SubAgent(
            skill, backend, tools=tools, logger=logger, project=project,
            context_budget=9000,
        )

    def _review(
        self,
        *,
        artifact_id: str,
        task: str,
        blocks: Iterable[ContextBlock],
        task_id: str,
        temperature: float = 0.1,
    ) -> Review:
        result = self.agent.run(
            task,
            context_blocks=list(blocks),
            task_id=task_id,
            output_mode="json",
            temperature=temperature,
        )
        if not isinstance(result.output, dict):
            raise AgentError("supervise", "BAD_OUTPUT", "监督输出不是 JSON 对象")
        review = Review.from_dict(result.output, artifact_id=artifact_id)
        if not review.artifact_id:
            review.artifact_id = artifact_id
        return review

    def review_bible(self, bible: Bible) -> Review:
        blocks = [ContextBlock("BIBLE", "bible", _json(bible.to_dict()), priority=0)]
        return self._review(
            artifact_id="bible",
            task="审查世界观圣经：规则、人物、风格、分章大纲是否自洽；每条问题必须引用原文与规则 ID。",
            blocks=blocks,
            task_id="bible_review",
        )

    def review_outline(self, bible: Bible) -> Review:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=False), priority=0),
            ContextBlock("OUTLINE", "outline", _json(bible.outline), priority=0),
        ]
        return self._review(
            artifact_id="outline",
            task="审查分章大纲：每章是否有目标、冲突、转折、钩子；三章之间是否有递进。",
            blocks=blocks,
            task_id="outline_review",
        )

    def review_chapter(
        self,
        bible: Bible,
        plan: ChapterPlan,
        draft: ChapterDraft,
        *,
        round_no: int = 1,
        previous_review: Review | None = None,
    ) -> Review:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("CHAPTER-PLAN", "outline", _json(plan.to_dict()), priority=0),
            ContextBlock("CHAPTER-TEXT", "chapter", draft.text, priority=0),
            ContextBlock("CHAPTER-META", "meta", _json(draft.meta), priority=1),
        ]
        if previous_review is not None:
            blocks.append(
                ContextBlock("PREVIOUS-ISSUES", "feedback", format_issues(previous_review), priority=0)
            )
        return self._review(
            artifact_id=plan.id,
            task=(
                f"审查第 {round_no} 轮《{plan.title}》草稿。"
                "检查人物/设定/连续性/风格/格式；每条问题必须引用原文与规则 ID；"
                "若 CHAPTER-META 含 world_updates，逐条判断是否与圣经兼容；"
                "通过即视为批准，不通过则在 issues 中打回。"
                "若为复审，逐条核对上一轮问题是否解决，并检查是否引入新问题。"
            ),
            blocks=blocks,
            task_id=f"chapter_review:{plan.id}:{round_no}",
        )

    def review_final(self, bible: Bible, full_text: str) -> Review:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("FULL-TEXT", "chapter", full_text, priority=0),
        ]
        return self._review(
            artifact_id="final",
            task="终审全文：结构是否完整、人物是否一致、伏笔是否留下、风格是否漂移；给最终裁决。",
            blocks=blocks,
            task_id="final_review",
        )

    def review_vn_script(
        self,
        bible: Bible,
        script: dict[str, Any],
        source_text: str = "",
    ) -> Review:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("VN-SCRIPT", "vn_script", _json(script), priority=0),
        ]
        if source_text.strip():
            blocks.append(
                ContextBlock("SOURCE-NOVEL", "chapter", source_text[:12000], priority=1)
            )
        return self._review(
            artifact_id="vn_script",
            task=(
                "审查视觉小说改编脚本："
                "1) 与原文保真：事件顺序、人物关系、动机与结局未被改变，关键场景与关键台词覆盖；"
                "允许为演出拆分节奏、补调度与旁白，但不得新增改变主线的信息。"
                "2) 展示文本只能有 narration/dialogue；dialogue 的 speaker 必须对应圣经人物 ID；"
                "标记为心声的心理描写必须是 narration + mode=thought + 有效 speaker，且立绘给对应人物，不能给错人；无法绑定人物的内心描写应降级为普通旁白。"
                "3) 每条 dialogue 与 thought 必须有对应人物立绘提示（show 或播放器自动立绘，position 合法），"
                "不能出现说话/思考却没有立绘、或立绘与说话人不一致。"
                "4) 背景复用：staging.location 相同必须使用同一个 background 资源；"
                "不得为每个场景、每个 beat 或每种情绪生成背景差分；只有地点变化才换背景，时间/天气变化默认复用同一背景。"
                "5) 台词是否符合人物说话方式；是否有 HTML/外链/资源缺失。"
                "每条问题必须引用脚本片段、人物 ID 或场景 ID；通过即视为批准改编。"
            ),
            blocks=blocks,
            task_id="vn_script_review",
        )
