"""导演与人物 subagent：场景节拍、台词、调度与人物记忆。

人物 subagent 的上下文相互隔离：每个 CharacterAgent 只拿到自己的人物卡、
关系、知识边界与记忆。导演负责合并，不替人物说话。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from studio.agents.base import AgentError, SubAgent
from studio.agents.roles import format_bible
from studio.contracts import Bible
from studio.memory.context import ContextBlock
from studio.params import ProjectParams
from studio.skills_loader import Skill

QUOTE_RE = re.compile(r"[“\"]([^”\"]{1,500})[”\"]")
HEADING_RE = re.compile(r"^\s*(#{1,4})\s*(.+?)\s*$")
SPEECH_VERBS = "说道问答喊叫笑叹开口回答低声轻声"
_NAME_BEFORE = re.compile(
    r"([\u4e00-\u9fff]{2,4})\s*(?:[" + SPEECH_VERBS + r"]{1,3})\s*[：:]?\s*[“\"]"
)
_NAME_AFTER = re.compile(
    r"[”\"]\s*([\u4e00-\u9fff]{2,4})\s*(?:[" + SPEECH_VERBS + r"]{1,3})"
)
VN_ADAPTATION_RULES = (
    "视觉小说改编硬约束：不改变情节、事件顺序、人物关系、动机与结局；"
    "每一条展示文本只能是 narration 或 dialogue；动作/表情/站位放进字段，"
    "不要写进 text；不新增原文没有的台词；speaker 必须是圣经中真实人物 ID；"
    "长段落按语义拆分，不把多条独立台词塞进同一个 text。"
)

_STOP_NAMES = {
    "他们", "她们", "我们", "你们", "自己", "有人", "众人", "声音", "门外",
    "掌柜", "男人", "女人", "少年", "少女", "老人", "对方", "两人", "一人",
    "雨声", "客栈", "姜汤", "旧灯", "剑柄", "门口", "肩膀", "三天", "天亮",
}
_SURNAMES = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
    "戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费"
    "廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和"
    "穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜"
    "阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞"
    "万支柯昝管卢莫经房裘缪干解应宗丁宣邓郁单杭洪包诸左石崔吉钮龚程嵇"
    "邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗"
    "山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘斜厉戎祖武符刘景詹束龙叶幸"
    "司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党"
    "翟谭贡劳逄姬申扶堵冉宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄"
    "晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文"
    "寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙"
    "乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公"
)


_VERB_TOKENS = ["低声", "轻声", "笑道", "说道", "问道", "答道", "喊道", "开口", "回答", "说", "道", "问", "答", "喊", "叫", "笑", "叹"]


def _clean_name(raw: str) -> str:
    name = str(raw or "").strip()
    changed = True
    while changed:
        changed = False
        for verb in _VERB_TOKENS:
            if name.endswith(verb) and len(name) > len(verb):
                name = name[: -len(verb)]
                changed = True
                break
    return name


def extract_characters(text: str, *, limit: int = 6) -> dict[str, dict[str, Any]]:
    """从完整小说里抽取出场人物，作为无圣经时的 VN 降级角色表。"""
    counts: dict[str, int] = {}
    value = str(text or "")
    for pattern in (_NAME_BEFORE, _NAME_AFTER):
        for match in pattern.finditer(value):
            name = _clean_name(match.group(1))
            if name in _STOP_NAMES or len(name) < 2:
                continue
            counts[name] = counts.get(name, 0) * 3 + 1
    # 无直接“某某说”时，用中文姓氏/昵称前缀做保守候选；
    # 仅在候选出现至少两次时采用，避免把普通名词当人物。
    surname_counts: dict[str, int] = {}
    for size in (2, 3):
        for start in range(0, max(0, len(value) - size + 1)):
            token = value[start : start + size]
            if not all("\u4e00" <= char <= "\u9fff" for char in token):
                continue
            if token[0] in _SURNAMES or token[0] in "阿小老":
                if token not in _STOP_NAMES:
                    surname_counts[token] = surname_counts.get(token, 0) + 1
    for token, count in surname_counts.items():
        if count >= 2:
            counts[token] = counts.get(token, 0) + count
    names = [
        name
        for name, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    ]
    voices = ["claire", "alex", "benjamin", "anna", "david", "emma"]
    return {
        f"CH-{index:03d}": {
            "id": f"CH-{index:03d}",
            "name": name,
            "role": "character",
            "appearance": {},
            "personality": {},
            "speech": {},
            "voice": {"voice_id": voices[(index - 1) % len(voices)]},
        }
        for index, name in enumerate(names, 1)
    }


def _clean_line(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _split_scenes(text: str, *, max_scenes: int) -> list[dict[str, Any]]:
    """把正文切成场景：章节标题优先，否则按段落 3 段一组。"""
    lines = str(text or "").replace("\r\n", "\n").splitlines()
    chapters: list[dict[str, Any]] = []
    current = {"title": "开场", "paragraphs": []}
    for line in lines:
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) <= 2:
            if current["paragraphs"]:
                chapters.append(current)
            current = {"title": match.group(2).strip(), "paragraphs": []}
            continue
        stripped = line.strip()
        if stripped:
            current["paragraphs"].append(stripped)
        elif current["paragraphs"] and current["paragraphs"][-1] != "":
            current["paragraphs"].append("")
    if current["paragraphs"]:
        chapters.append(current)
    if not chapters:
        chapters = [{"title": "开场", "paragraphs": [p for p in lines if p.strip()]}]

    scenes: list[dict[str, Any]] = []
    for chapter in chapters:
        paragraphs = [p for p in chapter["paragraphs"] if p.strip()]
        groups = [paragraphs[i : i + 3] for i in range(0, len(paragraphs), 3)] or [[]]
        for index, group in enumerate(groups, 1):
            scenes.append(
                {
                    "title": chapter["title"] + (f" · {index}" if len(groups) > 1 else ""),
                    "paragraphs": group,
                }
            )
    return scenes[:max_scenes]


def _character_color(index: int) -> str:
    palette = ["#b23a2b", "#3f6b5a", "#7a5c9e", "#a36b2c", "#3c6e8f", "#8b3f5f"]
    return palette[index % len(palette)]


@dataclass
class CharacterAgent:
    """独立人物 subagent：人格、关系、知识边界、记忆相互隔离。"""

    character: dict[str, Any]
    backend: Any
    style: dict[str, Any] = field(default_factory=dict)
    memory: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return str(self.character.get("id") or "")

    def system_prompt(self) -> str:
        card = json.dumps(self.character, ensure_ascii=False, indent=2)
        style = json.dumps(self.style, ensure_ascii=False, indent=2)
        memory = json.dumps(self.memory, ensure_ascii=False, indent=2)
        return (
            f"你是角色 {self.character.get('name', self.id)} 的独立 subagent。\n"
            "只以该人物的视角、知识边界和说话方式回应；不知道的事不要编造；"
            "不写作者旁白，不替其他人物说话。\n\n"
            f"人物卡：\n{card}\n\n风格卡：\n{style}\n\n人物记忆：\n{memory}"
        )

    def speak(self, scene: str, *, instruction: str = "说一句符合本场景的台词。") -> str:
        result = self.backend.complete(
            role="character",
            task_id=f"character:{self.id}",
            messages=[
                {
                    "role": "user",
                    "content": f"场景：{scene}\n\n任务：{instruction}\n只输出台词本身，不要引号以外的解释。",
                }
            ],
            system=self.system_prompt(),
            temperature=0.6,
            max_tokens=400,
        )
        return _clean_line(result.text)


class DirectorAgent:
    def __init__(
        self,
        skill: Skill,
        bible: Bible,
        backend: Any = None,
        *,
        tools: Any = None,
        logger: Any = None,
        project: Any = None,
        params: ProjectParams | None = None,
        use_llm: bool = False,
    ) -> None:
        self.skill = skill
        self.bible = bible
        self.backend = backend
        self.params = params or ProjectParams()
        self.use_llm = bool(use_llm and backend is not None)
        self.agent = SubAgent(
            skill, backend, tools=tools, logger=logger, project=project, context_budget=7000
        )
        self.characters = {
            str(item.get("id")): item
            for item in bible.characters
            if str(item.get("id") or "").strip()
        }
        self.character_agents = {
            cid: CharacterAgent(card, backend, style=bible.style)
            for cid, card in self.characters.items()
        } if backend is not None else {}

    def _character_for(self, paragraph: str, previous: str = "") -> str:
        candidates = []
        for cid, card in self.characters.items():
            names = [str(card.get("name") or "")]
            aliases = card.get("aliases")
            if isinstance(aliases, list):
                names.extend(str(alias) for alias in aliases)
            for name in [item.strip() for item in names if item.strip()]:
                if name in paragraph:
                    candidates.append((paragraph.find(name), cid))
                    break
                if name in previous:
                    candidates.append((previous.find(name), cid))
                    break
        if candidates:
            return sorted(candidates)[0][1]
        return ""

    def _scene_steps(self, scene: dict[str, Any], *, scene_id: str) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        previous = ""
        shown: set[str] = set()
        for paragraph in scene.get("paragraphs", []):
            quotes = QUOTE_RE.findall(paragraph)
            speaker = self._character_for(paragraph, previous)
            if quotes and speaker:
                if speaker not in shown:
                    steps.append(
                        {"type": "show", "character": speaker, "position": "center"}
                    )
                    shown.add(speaker)
                for quote in quotes:
                    steps.append(
                        {
                            "type": "dialogue",
                            "speaker": speaker,
                            "text": _clean_line(quote),
                            "emotion": "neutral",
                        }
                    )
            else:
                steps.append({"type": "narration", "text": _clean_line(paragraph)})
            previous = paragraph
        if not steps:
            steps.append({"type": "narration", "text": "（这一幕没有文本）"})
        return steps

    def _llm_scene(self, scene: dict[str, Any], scene_id: str) -> dict[str, Any] | None:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(self.bible), priority=0),
            ContextBlock("SCENE", "scene", "\n".join(scene.get("paragraphs", [])), priority=0),
        ]
        try:
            result = self.agent.run(
                f"把场景 {scene_id} 改写成视觉小说台词：输出 scene_id、beats、dialogue（speaker 用人物 ID）、"
                "staging（地点/时间/光线）与 character_memory_updates。不要新增改变主线的情节。"
                + VN_ADAPTATION_RULES,
                context_blocks=blocks,
                task_id=f"direct:{scene_id}",
                output_mode="json",
                temperature=self.params.temperature("direct"),
            )
        except AgentError:
            return None
        output = result.output
        if not isinstance(output, dict):
            return None
        steps: list[dict[str, Any]] = []
        for beat in output.get("beats") or []:
            if str(beat).strip():
                steps.append({"type": "narration", "text": _clean_line(str(beat))})
        for item in output.get("dialogue") or []:
            if not isinstance(item, Mapping):
                continue
            speaker = str(item.get("speaker") or "")
            if speaker not in self.characters:
                continue
            steps.append({"type": "show", "character": speaker, "position": "center"})
            steps.append(
                {
                    "type": "dialogue",
                    "speaker": speaker,
                    "text": _clean_line(str(item.get("line") or "")),
                    "emotion": str(item.get("emotion") or "neutral"),
                }
            )
        return {"steps": steps, "staging": output.get("staging") or {}} if steps else None

    def build_script(
        self,
        manuscript: str,
        *,
        title: str | None = None,
        tier: str = "standard",
    ) -> dict[str, Any]:
        tier = str(tier or "standard").lower()
        # 档位只控制作画/配音规模，不截断剧本；否则玩家会在原文中途看到“故事读完了”。
        scene_chunks = _split_scenes(manuscript, max_scenes=10000)
        if not self.characters:
            self.characters = extract_characters(manuscript)
        characters: dict[str, Any] = {}
        for index, (cid, card) in enumerate(self.characters.items()):
            characters[cid] = {
                "name": str(card.get("name") or cid),
                "color": _character_color(index),
                "voice": str((card.get("voice") or {}).get("voice_id") or ""),
                "sprite": f"characters/{cid}.png",
                "appearance": card.get("appearance") or {},
            }
        if not characters:
            characters["CH-001"] = {
                "name": "旁白",
                "color": "#b23a2b",
                "voice": "claire",
                "sprite": "characters/CH-001.png",
            }
        scenes: list[dict[str, Any]] = []
        for index, chunk in enumerate(scene_chunks, 1):
            scene_id = f"S{index:02d}"
            steps = self._scene_steps(chunk, scene_id=scene_id)
            staging: dict[str, Any] = {}
            if self.use_llm:
                llm = self._llm_scene(chunk, scene_id)
                if llm:
                    steps = llm["steps"]
                    staging = llm["staging"]
            scenes.append(
                {
                    "id": scene_id,
                    "title": chunk["title"],
                    "background": f"backgrounds/{scene_id}.png",
                    "staging": staging,
                    "steps": steps,
                }
            )
        if scenes:
            scenes[-1]["steps"].append({"type": "end"})
        return {
            "schema_version": 1,
            "meta": {
                "title": title or self.bible.title or "未命名视觉小说",
                "author": "星辰织影",
                "style": str(self.bible.style.get("label") or ""),
                "source_chars": len(str(manuscript or "")),
                "scenes_total": len(scenes),
            },
            "characters": characters,
            "scenes": scenes,
        }
