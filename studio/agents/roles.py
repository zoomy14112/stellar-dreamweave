"""文本流水线的三个角色 Agent：预处理、编剧、监督。"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Mapping

from studio.agents.base import AgentError, SubAgent, describe_exception
from studio.contracts import Bible, ChapterDraft, ChapterPlan, Review
from studio.memory.context import ContextBlock
from studio.memory.profile import Profile
from studio.params import ProjectParams
from studio.pov import pov_instruction, pov_label
from studio.skills_loader import Skill
from studio.text_clean import clean_source_text
from studio.vn.script import (
    DIALOGUE_MAP_SCHEMA,
    SCENE_REVISION_SCHEMA,
    normalize_script,
    normalize_steps,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)

SOURCE_CLEAN_SCHEMA = {
    "type": "object",
    "required": ["cleaned_text"],
    "properties": {
        "cleaned_text": {"type": "string", "minLength": 1},
        "discarded": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
    },
}




def _source_chunks(text: str, *, limit: int = 6000) -> list[str]:
    """按段落/句子切成模型清洗块，避免超长输入或输出被截断。"""
    paragraphs = [item.strip() for item in re.split(r"\n\s*\n", text) if item.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= limit:
            pieces.append(paragraph)
            continue
        sentences = [
            item.strip()
            for item in re.split(r"(?<=[。！？!?…])", paragraph)
            if item.strip()
        ]
        for sentence in sentences or [paragraph]:
            while len(sentence) > limit:
                pieces.append(sentence[:limit])
                sentence = sentence[limit:]
            if sentence:
                pieces.append(sentence)
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) + 1 > limit:
            chunks.append(current)
            current = piece
        else:
            current = f"{current}\n{piece}".strip() if current else piece
    if current:
        chunks.append(current)
    return chunks or [text[:limit]]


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
            if key != "gender"
            and str(value).strip() and str(value).strip() not in placeholders
        )
        aliases = "、".join(_as_list(character.get("aliases")))
        gender = str(
            character.get("gender")
            or appearance.get("gender")
            or "未明确"
        ).strip()
        lines.append(
            f"- {character.get('id', '')} {character.get('name', '')}"
            f"（{character.get('role', '')}，{character.get('age', '')}，性别 {gender}）："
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
    pov = str(state.get("pov") or "").strip()
    if pov:
        lines.append(f"叙述人称：{pov_label(pov)}（{pov}）；续写不得切换")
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
        brief = clean_source_text(brief)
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
            "- name 必须是原文中真实出现的人名；有姓名时不得把「他/她/我/你/掌柜/声音/众人」等代词或称谓当人名；\n"
            "- 若原文没有给出姓名、但稳定使用「我/他/她」指代角色，必须为这些角色建人物卡："
            "name 使用「叙述者」「同行者」等稳定称谓，把 我/他/她 放入 aliases；不要因为“不是人名”而丢弃；\n"
            "- 绝不能把「高考/时候/应该/高中/任何」等普通词、抽象词、时间词当人名；\n"
            "- 同一人物的别名、昵称、称谓合并到 aliases，不要拆成多个角色；id 使用 CH-### 且唯一；\n"
            "- 每个人物必须有 gender 字段，取「男」「女」「其他」「未明确」之一；\n"
            "- 性别优先依据原文明确称谓、代词、亲属/关系与叙述线索；原文未直接说明时也要根据这些线索推断，"
            "并把推断写入 assumptions；确实无法判断时才写「未明确」，绝不能省略；\n"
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
            # 完整小说/原文不能被 6000 token 的默认预算截断；
            # 预算不足时宁可让模型端点明确报错，也不静默丢原文。
            budget=max(self.agent.context_budget, sum(block.tokens for block in blocks) + 500),
            max_tokens=16000,
        )
        if not isinstance(result.output, dict):
            raise AgentError("preprocess", "BAD_OUTPUT", "预处理输出不是 JSON 对象")
        bible = Bible.from_dict(result.output)
        if not bible.chapter_plans():
            raise AgentError("preprocess", "EMPTY_OUTLINE", "预处理没有产出分章大纲")
        return bible

    def clean_source(
        self,
        text: str,
        params: ProjectParams,
        profile: Profile,
    ) -> str:
        """用 preprocess SKILL 清洗原文，并按内容判断删除后记/附录等非正文。"""
        value = str(text or "").strip()
        if not value:
            return ""
        chunks = _source_chunks(value)
        cleaned_parts: list[str] = []
        for index, chunk in enumerate(chunks, 1):
            blocks = [
                ContextBlock("RAW-SOURCE", "chapter", chunk, priority=0),
                ContextBlock("PROFILE", "profile", profile.summary(), priority=2),
                ContextBlock("PARAMS", "params", _json(params.to_dict()), priority=1),
            ]
            result = self.agent.run(
                "你是预处理编辑。请清洗 RAW-SOURCE 这段小说原文，只保留叙事正文：\n"
                "- 删除 HTML、Markdown 标记、章节号/页码/目录、版权/致谢/作者说明等排版或非正文内容；\n"
                "- 可以删除明显的后记、附录、番外说明、广告、评论区等不影响正文叙事的文本；\n"
                "- 保留人物、事件、对话、伏笔与结局，不得改写情节、人物关系、台词或叙述视角；\n"
                "- 合并不自然的软换行；原文没有明显段落时按句意补段落；\n"
                "- 输出 JSON：{\"cleaned_text\": \"清洗后的正文\", \"discarded\": [\"删除的内容类型\"], \"notes\": \"说明\"}。\n"
                f"这是第 {index}/{len(chunks)} 段；只清洗本段，不要扩写。",
                context_blocks=blocks,
                task_id=f"preprocess:clean:{index}",
                output_mode="json",
                schema_override=SOURCE_CLEAN_SCHEMA,
                temperature=params.temperature("preprocess"),
                budget=max(self.agent.context_budget, sum(block.tokens for block in blocks) + 500),
                max_tokens=16000,
            )
            output = result.output
            if not isinstance(output, dict) or not str(output.get("cleaned_text") or "").strip():
                raise AgentError("preprocess", "BAD_CLEANED_TEXT", "输入清洗没有返回正文")
            cleaned_parts.append(str(output["cleaned_text"]).strip())
        return "\n\n".join(cleaned_parts)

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
            max_tokens=16000,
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
        instruction = pov_instruction(params.pov)
        if instruction:
            blocks.append(ContextBlock("POV-CONTRACT", "constraints", instruction, priority=0))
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
            "只写本章；遵守圣经与风格卡；严格遵守 POV-CONTRACT 的叙述人称与视角，不得中途切换；"
            "正文末尾必须带 <<<META ... META>>> 元信息块。"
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
            "保留已通过部分，逐条回应问题；重写时仍须严格遵守 POV-CONTRACT，不得改变原文叙述人称；"
            "输出完整正文 + 元信息块。"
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

    def annotate_vn_dialogues(
        self,
        bible: Bible,
        script: dict[str, Any],
        source_text: str,
        *,
        batch_size: int = 40,
    ) -> dict[str, Any]:
        """编剧逐句确认说话人并补 source；一次只输出台词归属表，不改演出。"""
        value = json.loads(json.dumps(script, ensure_ascii=False))
        scenes = [scene for scene in (value.get("scenes") or []) if isinstance(scene, dict)]
        entries: list[dict[str, Any]] = []
        excerpts: dict[str, str] = {}
        for scene in scenes:
            sid = str(scene.get("id") or "")
            excerpts[sid] = str(scene.get("source_excerpt") or "")
            for index, step in enumerate(scene.get("steps") or [], 1):
                if not isinstance(step, Mapping) or step.get("type") != "dialogue":
                    continue
                entries.append(
                    {
                        "scene_id": sid,
                        "step_index": index,
                        "text": str(step.get("text") or ""),
                        "current_speaker": str(step.get("speaker") or ""),
                        "current_source": str(step.get("source") or ""),
                    }
                )
        if not entries:
            return value
        mapping: dict[tuple[str, int], Mapping[str, Any]] = {}
        for start in range(0, len(entries), max(1, batch_size)):
            batch = entries[start : start + max(1, batch_size)]
            scene_ids = {str(item["scene_id"]) for item in batch}
            source_excerpt = "\n\n".join(
                f"【{sid}】\n{excerpts.get(sid) or source_text}"
                for sid in sorted(scene_ids)
            )
            blocks = [
                ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=False), priority=0),
                ContextBlock("DIALOGUES", "vn_dialogues", _json(batch), priority=0),
                ContextBlock("SOURCE-EXCERPTS", "chapter", source_excerpt, priority=0),
            ]
            result = self.agent.run(
                "你是编剧。逐句确认 DIALOGUES 中每句台词由谁说，并补 source。"
                "判定顺序：A. 原文有明显标注（某某说/问/答/喊/道、动作主语、明确指代）时，"
                "严格按明显标注；B. 没有明显标注时，检查相邻台词是否一问一答或双人交替，"
                "若前句 A、后句 B 形成轮换，则按轮换判断下一句；C. 仍无法确定时留空并标 uncertain=true，"
                "不要仅凭性别、语气或想象硬猜。"
                "可以开启思考模式在内部推演，但只输出一句简短 evidence，不输出思维链。"
                "speaker 必须是圣经人物 ID；source 必须是 SOURCE-EXCERPTS 中"
                "包含该台词与说话人归属的原文原句/原段，逐字引用；交替推断时"
                "source 要带上前一句/后一句的相邻上下文，evidence 写明“按相邻对话交替推断”。"
                "无法确定说话人时 speaker 留空并标 uncertain=true，不要猜；"
                "不得改台词文字，不得改非 dialogue 步骤。输出 dialogues 数组，"
                "scene_id/step_index 必须与输入一一对应。",
                context_blocks=blocks,
                task_id=f"vn:attribute:{start // max(1, batch_size) + 1}",
                output_mode="json",
                schema_override=DIALOGUE_MAP_SCHEMA,
                temperature=0.2,
                thinking="on",
                budget=max(8000, sum(block.tokens for block in blocks) + 500),
                max_tokens=6000,
            )
            output = result.output
            if isinstance(output, Mapping):
                for item in output.get("dialogues") or []:
                    if not isinstance(item, Mapping) or item.get("uncertain"):
                        continue
                    try:
                        step_index = int(item.get("step_index"))
                    except (TypeError, ValueError):
                        continue
                    mapping[(str(item.get("scene_id") or ""), step_index)] = item
        for scene in scenes:
            sid = str(scene.get("id") or "")
            for index, step in enumerate(scene.get("steps") or [], 1):
                item = mapping.get((sid, index))
                if not item or not isinstance(step, dict):
                    continue
                speaker = str(item.get("speaker") or "")
                if speaker in value.get("characters", {}):
                    step["speaker"] = speaker
                source = str(item.get("source") or "").strip()
                if source:
                    step["source"] = source[:2000]
                evidence = str(item.get("evidence") or "").strip()
                if evidence:
                    step["speaker_evidence"] = evidence[:300]
        return value

    def _log_revision_failure(
        self, role: str, scene_id: str, round_no: int, exc: BaseException
    ) -> None:
        logger = getattr(self.agent, "logger", None)
        if logger is None:
            return
        logger.log(
            {
                "event": "revision_error",
                "role": role,
                "task_id": f"vn_revise:{role}:{scene_id}:{round_no}",
                "scene_id": scene_id,
                "round": round_no,
                "message": describe_exception(exc),
            }
        )

    def revise_vn_scene(
        self,
        bible: Bible,
        scene: Mapping[str, Any],
        review: Review,
        source_text: str,
        *,
        round_no: int = 1,
        scene_id: str = "",
    ) -> dict[str, Any] | None:
        """按监督意见修订单个 VN 场景，重点补齐每句台词的 speaker/source。"""
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=False), priority=0),
            ContextBlock("SCENE-SCRIPT", "vn_script", _json(dict(scene)), priority=0),
            ContextBlock("REVIEW-ISSUES", "feedback", format_issues(review), priority=0),
            ContextBlock(
                "SOURCE-EXCERPT",
                "chapter",
                str(scene.get("source_excerpt") or source_text),
                priority=0,
            ),
        ]
        try:
            result = self.agent.run(
                "你是编剧。逐条阅读 REVIEW-ISSUES，修订本场景："
                "1) 每句 dialogue 必须有 speaker 和 source；source 必须是 SOURCE-EXCERPT 中"
                "包含该台词与说话人归属的原文原句/原段，逐字引用，不得改写；"
                "有显式说话标注时严格按标注；无标注时按相邻台词的双方交替轮换推断；"
                "2) 说话人必须由来源或轮换证据支持；无法确定说话人时改为 narration，不要硬猜；"
                "3) 保留非对话步骤与剧情，不新增、删除或调换事件；"
                "4) steps.type 仅用 narration/dialogue/show/hide/background/wait/bgm/sfx/end/"
                "choice/jump；停顿用 wait，不要输出 pause/emote；background 步骤必须填写 asset；"
                "5) 输出完整场景 JSON：scene_id、steps、staging；dialogue.source 必填。"
                f"\n场景：{scene_id or scene.get('id')}；这是第 {round_no} 轮修订。",
                context_blocks=blocks,
                task_id=f"vn_revise:screenwrite:{scene_id or scene.get('id')}:{round_no}",
                output_mode="json",
                schema_override=SCENE_REVISION_SCHEMA,
                temperature=max(0.3, float(self.agent.skill.temperature)),
                budget=max(self.agent.context_budget, sum(block.tokens for block in blocks) + 500),
            )
        except AgentError as exc:
            self._log_revision_failure("screenwrite", scene_id or str(scene.get("id") or ""), round_no, exc)
            return None
        except Exception as exc:  # noqa: BLE001 - 单场景模型失败不能中止整轮修订
            self._log_revision_failure("screenwrite", scene_id or str(scene.get("id") or ""), round_no, exc)
            return None
        output = result.output
        if not isinstance(output, dict) or not isinstance(output.get("steps"), list):
            return None
        return {
            "steps": output["steps"],
            "staging": output.get("staging") if isinstance(output.get("staging"), Mapping) else None,
        }

    def revise_vn_script(
        self,
        bible: Bible,
        script: dict[str, Any],
        review: Review,
        source_text: str,
        *,
        round_no: int = 1,
    ) -> dict[str, Any]:
        value = json.loads(json.dumps(script, ensure_ascii=False))
        for scene in value.get("scenes") or []:
            if not isinstance(scene, dict):
                continue
            scene_json = json.dumps(scene, ensure_ascii=False)
            scene_id = str(scene.get("id") or "")
            relevant = []
            for issue in review.issues:
                haystack = f"{issue.quote} {issue.evidence} {issue.fix}"
                if (issue.quote and issue.quote in scene_json) or (
                    scene_id and scene_id in haystack
                ):
                    relevant.append(issue)
            if not relevant:
                continue
            scene_review = Review(
                artifact_id=review.artifact_id,
                verdict=review.verdict,
                score=review.score,
                issues=relevant,
                summary=review.summary,
            )
            revised = self.revise_vn_scene(
                bible, scene, scene_review, source_text,
                round_no=round_no, scene_id=str(scene.get("id") or ""),
            )
            if revised:
                scene["steps"] = normalize_steps(revised["steps"])
                if revised.get("staging"):
                    scene["staging"] = revised["staging"]
        return normalize_script(value)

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
        budget: int | None = None,
        max_tokens: int | None = None,
    ) -> Review:
        result = self.agent.run(
            task,
            context_blocks=list(blocks),
            task_id=task_id,
            output_mode="json",
            temperature=temperature,
            budget=budget,
            max_tokens=max_tokens,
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
        pov: str = "",
    ) -> Review:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("CHAPTER-PLAN", "outline", _json(plan.to_dict()), priority=0),
            ContextBlock("CHAPTER-TEXT", "chapter", draft.text, priority=0),
            ContextBlock("CHAPTER-META", "meta", _json(draft.meta), priority=1),
        ]
        instruction = pov_instruction(pov)
        if instruction:
            blocks.append(ContextBlock("POV-CONTRACT", "constraints", instruction, priority=0))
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
                "若提供 POV-CONTRACT，必须检查叙述人称与视角是否一致；"
                "第一人称原文不得续写成第三人称，第三人称原文不得续写成第一人称；"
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
        sources: list[str] = []
        for scene in script.get("scenes") or []:
            if not isinstance(scene, Mapping):
                continue
            sid = str(scene.get("id") or "?")
            for index, step in enumerate(scene.get("steps") or [], 1):
                if not isinstance(step, Mapping) or step.get("type") != "dialogue":
                    continue
                sources.append(
                    f"[{sid}#{index}] speaker={step.get('speaker') or '?'} "
                    f"text={step.get('text') or ''} || source={step.get('source') or '（缺失）'}"
                    f" || evidence={step.get('speaker_evidence') or ''}"
                )
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(bible, include_outline=True), priority=0),
            ContextBlock("VN-SCRIPT", "vn_script", _json(script), priority=0),
        ]
        if source_text.strip():
            blocks.append(
                ContextBlock("SOURCE-NOVEL", "chapter", source_text, priority=0)
            )
        if sources:
            blocks.append(
                ContextBlock(
                    "DIALOGUE-SOURCES",
                    "vn_sources",
                    "\n".join(sources),
                    priority=0,
                )
            )
        return self._review(
            artifact_id="vn_script",
            task=(
                "审查视觉小说改编脚本："
                "1) 与原文保真：事件顺序、人物关系、动机与结局未被改变，关键场景与关键台词覆盖；"
                "允许为演出拆分节奏、补调度与旁白，但不得新增改变主线的信息。"
                "2) 展示文本只能有 narration/dialogue；dialogue 的 speaker 必须对应圣经人物 ID；"
                "标记为心声的心理描写必须是 narration + mode=thought + 有效 speaker，且立绘给对应人物，不能给错人；无法绑定人物的内心描写应降级为普通旁白。"
                "3) **每句 dialogue 都必须有 source，并由监督核对**：source 必须是 SOURCE-NOVEL 中"
                "包含该台词与说话人归属的原句/原段，逐字引用；有显式说话标注时优先按标注；"
                "无标注时，若相邻台词形成双人交替轮换，source 带相邻上下文且 evidence 说明"
                "“按相邻对话交替推断”，可按轮换关系核对通过；source 缺失、来源改写、"
                "或既无标注也无轮换证据时判 blocker/revise。每句都要检查，不能抽样。"
                "DIALOGUE-SOURCES 是脚本声称的来源清单，用来逐句对照。"
                "4) 每条 dialogue 与 thought 必须有对应人物立绘提示（show 或播放器自动立绘，position 合法），"
                "不能出现说话/思考却没有立绘、或立绘与说话人不一致。"
                "5) 背景复用：staging.location 相同必须使用同一个 background 资源；"
                "不得为每个场景、每个 beat 或每种情绪生成背景差分；只有地点变化才换背景，时间/天气变化默认复用同一背景。"
                "6) 台词是否符合人物说话方式；旁白是否沿用原文叙述人称（第一人称原文保留「我」）；"
                "是否有 HTML/外链/资源缺失。"
                "每条问题必须引用脚本片段、人物 ID 或场景 ID；通过即视为批准改编。"
            ),
            blocks=blocks,
            task_id="vn_script_review",
            budget=max(9000, sum(block.tokens for block in blocks) + 500),
            max_tokens=6000,
        )
