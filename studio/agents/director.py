"""导演与人物 subagent：场景节拍、台词、调度与人物记忆。

人物 subagent 的上下文相互隔离：每个 CharacterAgent 只拿到自己的人物卡、
关系、知识边界与记忆。导演负责合并，不替人物说话。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from studio.agents.base import AgentError, SubAgent, describe_exception
from studio.agents.roles import format_bible, format_issues
from studio.contracts import Bible, Review
from studio.memory.context import ContextBlock
from studio.params import ProjectParams
from studio.skills_loader import Skill
from studio.vn.script import (
    SCENE_REVISION_SCHEMA,
    normalize_script,
    normalize_source_text,
    normalize_steps,
    source_payload,
)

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
    "心理描写使用 narration + mode=thought + speaker，展示该人物立绘；"
    "旁白必须沿用原文叙述人称（第一人称原文保留「我」）；"
    "同一地点只使用同一个背景资源，不要为每个场景或每种情绪生成背景差分。"
)

_THOUGHT_MARKERS = (
    "心想",
    "暗想",
    "想道",
    "暗道",
    "心中",
    "心里",
    "心底",
    "思绪",
    "念头",
    "默念",
    "自问",
    "盘算",
    "记得",
    "回忆起",
    "意识到",
    "明白过来",
    "不知道",
    "只觉得",
)

_LOCATION_WORDS = (
    "客栈大堂",
    "客栈",
    "大堂",
    "客房",
    "卧房",
    "房间",
    "后院",
    "前院",
    "院子",
    "井底",
    "枯井",
    "厨房",
    "走廊",
    "楼梯",
    "门口",
    "街道",
    "巷子",
    "城门",
    "城墙",
    "集市",
    "酒楼",
    "茶馆",
    "书房",
    "宫殿",
    "大殿",
    "寝宫",
    "庭院",
    "花园",
    "山崖",
    "悬崖",
    "山洞",
    "树林",
    "竹林",
    "河边",
    "湖畔",
    "渡口",
    "码头",
    "马车",
    "船舱",
    "寺庙",
    "佛堂",
    "道观",
    "衙门",
    "牢房",
    "校场",
    "演武场",
    "屋顶",
    "房顶",
    "地下室",
    "密室",
    "墓室",
    "地宫",
    "雪地",
    "沙漠",
    "草原",
    "战场",
)

_TIME_WORDS = (
    "清晨",
    "早晨",
    "上午",
    "中午",
    "午后",
    "下午",
    "黄昏",
    "傍晚",
    "入夜",
    "深夜",
    "午夜",
    "三更",
    "夜里",
    "夜晚",
    "雨夜",
    "天亮",
)

_LIGHT_WORDS = (
    "油灯",
    "烛光",
    "月光",
    "日光",
    "火光",
    "灯笼",
    "灯火",
    "晨光",
    "暮色",
    "昏暗",
    "幽暗",
    "明亮",
)

_GENERIC_TITLE_RE = re.compile(
    r"^(第[0-9一二三四五六七八九十百千两]+[章节回卷幕]?|chapter\s*\d+|开场|序章|楔子|尾声|后记|番外)",
    re.IGNORECASE,
)

_STOP_NAMES = {
    "他们", "她们", "我们", "你们", "自己", "有人", "众人", "声音", "门外",
    "掌柜", "男人", "女人", "少年", "少女", "老人", "对方", "两人", "一人",
    "雨声", "客栈", "姜汤", "旧灯", "剑柄", "门口", "肩膀", "三天", "天亮",
}
_COMMON_WORDS = {
    "高考", "时候", "应该", "高中", "任何", "和你", "现在", "什么", "没有",
    "自己", "知道", "一个", "可能", "感受", "这一", "也不", "继续", "我的",
    "一点", "自由", "喜欢", "不是", "我们", "他们", "她们", "你的", "他的",
    "的人", "不会", "也有", "还是", "已经", "因为", "所以", "如果", "但是",
    "然后", "而且", "虽然", "可以", "这个", "那个", "这样", "那样", "只是",
    "就是", "其实", "真的", "开始", "看到", "看着", "说出", "回答", "问道",
    "说道", "笑道", "低声", "轻声", "走出", "走进", "站在", "坐下", "起来",
    "过去", "回来", "东西", "时间", "地方", "事情", "世界", "生活", "学校",
    "父母", "老师", "同学", "朋友", "孩子", "眼睛", "声音", "心里", "手中",
}
_NAME_ACTION = re.compile(
    r"([\u4e00-\u9fff]{2,3})(?=(?:走进|走出|站在|坐在|停下|转身|看着|看向|望向|"
    r"点头|摇头|微笑|笑道|抬头|低头|伸手|握住|接过|掏出|牵着|抱住|松开|迈开|"
    r"说道|问道|答道|喊道|开口|回答|沉默|皱眉|叹气))"
)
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


def _plausible_name(name: str) -> bool:
    if not 2 <= len(name) <= 3:
        return False
    if any(char in name for char in "我你他她它这那哪谁"):
        return False
    if name in _STOP_NAMES or name in _COMMON_WORDS:
        return False
    if name[-1] in "的了着过中上下里外后前时":
        return False
    # 降级抽取只接受像人名的候选：姓氏开头，或阿/小/老等昵称前缀。
    if name[0] not in _SURNAMES and name[0] not in "阿小老":
        return False
    return True


def _pronoun_names(value: str) -> list[str]:
    """无姓名小说里的第一/第三人称说话人。"""
    first = len(re.findall(r"我", value))
    he = len(re.findall(r"他", value))
    she = len(re.findall(r"她", value))
    names: list[str] = []
    if first >= 1:
        names.append("我")
    if he >= 1 and he >= she:
        names.append("他")
    elif she >= 1:
        names.append("她")
    return names


def _infer_gender(name: str, value: str, aliases: list[str]) -> str:
    """本地降级抽取也给出性别；代词/上下文不足时保留「未明确」。"""
    if "她" in aliases:
        return "女"
    if "他" in aliases:
        return "男"
    if not name or name in {"叙述者", "我"}:
        return "未明确"
    he = she = 0
    for match in re.finditer(re.escape(name), value):
        window = value[max(0, match.start() - 40) : match.end() + 60]
        he += window.count("他")
        she += window.count("她")
    if she > he:
        return "女"
    if he > she:
        return "男"
    return "未明确"


def extract_characters(text: str, *, limit: int = 6) -> dict[str, dict[str, Any]]:
    """从完整小说里抽取出场人物，作为无圣经时的 VN 降级角色表。

    优先使用显式说话标注/动作主语；没有姓名时，按第一/第三人称代词
    建立“我 / 他 / 她”人物卡。绝不再把高考、时候这类普通词当人名。
    """
    value = str(text or "")
    counts: dict[str, int] = {}
    for pattern in (_NAME_BEFORE, _NAME_AFTER, _NAME_ACTION):
        for match in pattern.finditer(value):
            name = _clean_name(match.group(1))
            if _plausible_name(name):
                counts[name] = counts.get(name, 0) + 1
    names = [
        name
        for name, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    ]
    pronoun_aliases: dict[str, str] = {}
    if not names:
        for pronoun in _pronoun_names(value):
            label = "叙述者" if pronoun == "我" else "同行者"
            names.append(label)
            pronoun_aliases[label] = pronoun
    voices = ["claire", "alex", "benjamin", "anna", "david", "emma"]
    result: dict[str, dict[str, Any]] = {}
    for index, name in enumerate(names[:limit], 1):
        cid = f"CH-{index:03d}"
        aliases = [pronoun_aliases[name]] if name in pronoun_aliases else []
        result[cid] = {
            "id": cid,
            "name": name,
            "role": "narrator" if pronoun_aliases.get(name) == "我" else "character",
            "gender": _infer_gender(name, value, aliases),
            "aliases": aliases,
            "appearance": {},
            "personality": {},
            "speech": {},
            "voice": {"voice_id": voices[(index - 1) % len(voices)]},
        }
    return result


def _clean_line(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _is_quote_attribution(text: str) -> bool:
    value = _clean_line(text)
    if not value:
        return True
    if value.endswith(("：", ":")):
        return True
    if re.search("[" + SPEECH_VERBS + "]", value) and len(value) <= 24:
        return True
    return False


def _normalize_location(value: Any) -> str:
    text = str(value or "").strip()
    return re.sub(r"[\s\[\]【】（）()「」『』“”\"'·•,，。.、;；:：!?！？]+", "", text)


def _first_keyword(text: str, words: tuple[str, ...]) -> str:
    for word in sorted(words, key=len, reverse=True):
        if word in text:
            return word
    return ""


def _is_generic_title(title: str) -> bool:
    return bool(_GENERIC_TITLE_RE.match(_normalize_location(title)))


def _paragraphs_location(paragraphs: list[str]) -> str:
    for paragraph in paragraphs[:3]:
        found = _first_keyword(paragraph, _LOCATION_WORDS)
        if found:
            return found
    return ""


def _chapter_location(title: str, paragraphs: list[str]) -> str:
    base = re.sub(r"\s*[·•]\s*\d+\s*$", "", str(title or "")).strip()
    if base and not _is_generic_title(base):
        return base
    return _paragraphs_location(paragraphs) or base or "未命名场景"


def _chapter_time(paragraphs: list[str]) -> str:
    text = " ".join(paragraphs)
    return _first_keyword(text, _TIME_WORDS)


def _chapter_lighting(paragraphs: list[str]) -> str:
    text = " ".join(paragraphs)
    return _first_keyword(text, _LIGHT_WORDS)


def _background_asset(location: str) -> str:
    key = _normalize_location(location) or "scene"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return f"backgrounds/bg_{digest}.png"


def _strip_quote_marks(value: str) -> str:
    return re.sub(r"[“”\"]", "", value).strip()


def _strip_thought_attribution(value: str) -> str:
    text = _strip_quote_marks(value)
    for marker in ("心想", "暗想", "想道", "暗道", "默念", "自问", "盘算"):
        index = text.find(marker)
        if 0 <= index <= 8:
            rest = text[index + len(marker) :]
            if not rest:
                text = ""
            elif rest[0] in "：:，, ":
                text = rest.lstrip("：:，, ")
            break
    return text.strip()


def _paragraph_is_thought(paragraph: str) -> bool:
    if not any(marker in paragraph for marker in _THOUGHT_MARKERS):
        return False
    if QUOTE_RE.search(paragraph):
        # 有引号时只认紧邻引号的强心理标记；否则“心中/心里”这类
        # 叙述词会把正常对话误吞成旁白。
        strong = ("心想", "暗想", "想道", "暗道", "默念", "自问", "盘算")
        for match in QUOTE_RE.finditer(paragraph):
            before = paragraph[max(0, match.start() - 16) : match.start()]
            after = paragraph[match.end() : match.end() + 16]
            if re.search("[" + SPEECH_VERBS + "]", before + after):
                return False
            if any(marker in before or marker in after for marker in strong):
                return True
        return False
    return True


def _normalize_steps(steps: list[dict[str, Any]]) -> None:
    """LLM 修订有时把 show/hide 的人物写成 speaker；这里统一为 character。"""
    steps[:] = normalize_steps(steps)
    for step in steps:
        if not isinstance(step, dict):
            continue
        kind = str(step.get("type") or "")
        if kind in {"show", "hide"}:
            if not step.get("character") and step.get("speaker"):
                step["character"] = step["speaker"]
            step.pop("speaker", None)
        elif kind == "narration" and str(step.get("mode") or "") != "thought":
            # 旁白不是人物视角：去掉 LLM 误加的 speaker/position/emotion。
            for key in ("speaker", "position", "emotion"):
                step.pop(key, None)


def _unify_backgrounds(scenes: list[dict[str, Any]]) -> None:
    """同一规范化地点强制共用一个背景，避免 scene/staging/background 三者漂移。"""
    by_location: dict[str, str] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        staging = scene.get("staging") if isinstance(scene.get("staging"), Mapping) else {}
        location = str(staging.get("location") or scene.get("title") or "未命名场景")
        key = _normalize_location(location) or "未命名场景"
        if key not in by_location:
            by_location[key] = _background_asset(location)
        scene["background"] = by_location[key]
        staging = dict(staging)
        staging["background"] = scene["background"]
        scene["staging"] = staging


def _assign_positions(
    steps: list[dict[str, Any]], characters: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """给同场人物分配 left/center/right，避免立绘在中央重叠。"""
    order: list[str] = []
    for step in steps:
        kind = str(step.get("type") or "")
        cid = ""
        if kind == "show":
            cid = str(step.get("character") or "")
        elif kind == "dialogue":
            cid = str(step.get("speaker") or "")
        elif kind == "narration" and step.get("speaker"):
            cid = str(step.get("speaker") or "")
        if cid and cid in characters and cid not in order:
            order.append(cid)
    if not order:
        return steps
    if len(order) == 1:
        positions = {order[0]: "center"}
    elif len(order) == 2:
        positions = {order[0]: "left", order[1]: "right"}
    else:
        positions = {order[0]: "left", order[1]: "center", order[2]: "right"}
        for cid in order[3:]:
            positions[cid] = "center"
    for step in steps:
        kind = str(step.get("type") or "")
        if kind == "show" and step.get("character"):
            step.setdefault("position", positions.get(str(step["character"]), "center"))
        elif kind == "dialogue" and step.get("speaker"):
            step.setdefault("position", positions.get(str(step["speaker"]), "center"))
        elif kind == "narration" and step.get("speaker"):
            step.setdefault("position", positions.get(str(step["speaker"]), "center"))
    return steps


def _source_units(source_text: str) -> list[str]:
    value = str(source_text or "").replace("\r\n", "\n")
    paragraphs = [item.strip() for item in re.split(r"\n\s*\n", value) if item.strip()]
    sentences: list[str] = []
    for paragraph in paragraphs:
        sentences.extend(
            item.strip() for item in re.split(r"(?<=[。！？!?…])", paragraph) if item.strip()
        )
    seen: set[str] = set()
    units: list[str] = []
    for unit in paragraphs + sentences:
        if unit and unit not in seen:
            seen.add(unit)
            units.append(unit[:2000])
    return units


def _repair_scene_sources(
    scene: Mapping[str, Any],
    source_text: str,
    characters: Mapping[str, Any],
    *,
    units: list[str] | None = None,
    original: str | None = None,
) -> None:
    """为缺失/无法核对的 dialogue.source 从原文中回填最近的原句/原段。"""
    steps = scene.get("steps")
    if not isinstance(steps, list):
        return
    units = units if units is not None else _source_units(source_text)
    original = original if original is not None else normalize_source_text(source_text)
    for step in steps:
        if not isinstance(step, dict) or step.get("type") != "dialogue":
            continue
        speaker_id = str(step.get("speaker") or "")
        card = characters.get(speaker_id) or {}
        names = [str(card.get("name") or "")]
        aliases = card.get("aliases")
        if isinstance(aliases, list):
            names.extend(str(alias) for alias in aliases)
        names = [item for item in names if item.strip()]
        current = str(step.get("source") or "").strip()
        current_ok = bool(
            current and normalize_source_text(source_payload(current)) in original
        )
        if current_ok and any(name in current for name in names):
            continue
        line = normalize_source_text(step.get("text"))
        candidates = [
            unit for unit in units
            if line and line in normalize_source_text(unit)
        ]
        with_speaker = [
            unit for unit in candidates
            if any(name in unit for name in names)
        ]
        if with_speaker:
            step["source"] = with_speaker[0]
            continue
        # 无显式说话人的台词：source 至少带相邻原句，供监督按轮换核对。
        if candidates:
            index = units.index(candidates[0])
            context = "\n".join(units[max(0, index - 1) : index + 2])
            step["source"] = context[:2000]
            continue
        speaker_units = [
            unit for unit in units
            if any(name in unit for name in names)
        ]
        if speaker_units:
            step["source"] = speaker_units[0]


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
        location = _chapter_location(chapter["title"], paragraphs)
        generic_chapter = _is_generic_title(chapter["title"])
        time = _chapter_time(paragraphs)
        lighting = _chapter_lighting(paragraphs)
        groups = [paragraphs[i : i + 3] for i in range(0, len(paragraphs), 3)] or [[]]
        current_location = location
        for index, group in enumerate(groups, 1):
            if generic_chapter:
                detected = _paragraphs_location(group)
                if detected:
                    current_location = detected
            scenes.append(
                {
                    "title": chapter["title"] + (f" · {index}" if len(groups) > 1 else ""),
                    "location": current_location,
                    "time": time,
                    "lighting": lighting,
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
        revision_llm: bool | None = None,
    ) -> None:
        self.skill = skill
        self.bible = bible
        self.backend = backend
        self.params = params or ProjectParams()
        self.use_llm = bool(use_llm and backend is not None)
        # 首轮改编可以是确定性；监督打回后的演出修订默认允许用 LLM。
        self.revision_llm = bool(
            (use_llm if revision_llm is None else revision_llm) and backend is not None
        )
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

    def _pronoun_character(self, pronoun: str) -> str:
        for cid, card in self.characters.items():
            names = [str(card.get("name") or "")]
            aliases = card.get("aliases")
            if isinstance(aliases, list):
                names.extend(str(alias) for alias in aliases)
            if pronoun in names:
                return cid
        return ""

    def _pronoun_in_clause(self, text: str, *, reverse: bool = False) -> str:
        """在无姓名叙述中找当前小句的说话人代词。

        before 语境从后往前找（离引号最近的主语），after 语境从前往后找。
        “向他说”里的“他”是宾语，不能当说话人。
        """
        chunks = [
            chunk.strip()
            for chunk in re.split(r"[，。！？；:!?;\n]", str(text or ""))
            if chunk.strip()
        ]
        if reverse:
            chunks.reverse()
        pattern = re.compile(
            r"(我|他|她)[^，。！？；:!?;\n]{0,24}(?:[" + SPEECH_VERBS + r"]|命令|嘟囔)"
        )
        for chunk in chunks:
            if chunk[0] in {"我", "他", "她"}:
                return chunk[0]
            match = pattern.search(chunk)
            if not match:
                continue
            prefix = chunk[max(0, match.start() - 1) : match.start()]
            if prefix in {"向", "对", "跟", "和", "与", "给"}:
                continue
            if prefix in {"见", "看", "听", "察", "注", "发", "感", "想", "知", "意"}:
                continue
            return match.group(1)
        return ""

    def _character_for(self, paragraph: str, previous: str = "") -> str:
        current_candidates: list[tuple[int, str]] = []
        previous_candidates: list[tuple[int, str]] = []
        for cid, card in self.characters.items():
            names = [str(card.get("name") or "")]
            aliases = card.get("aliases")
            if isinstance(aliases, list):
                names.extend(str(alias) for alias in aliases)
            names = [item.strip() for item in names if item.strip()]
            matched = False
            for name in names:
                index = paragraph.find(name)
                if index >= 0:
                    current_candidates.append((index, cid))
                    matched = True
                    break
            if matched:
                continue
            for name in names:
                index = previous.find(name)
                if index >= 0:
                    previous_candidates.append((index, cid))
                    break
        # 当前段落提到的人物优先；只有当前段落完全没有人物时才回退到上一段。
        if current_candidates:
            return sorted(current_candidates)[0][1]
        if previous_candidates:
            return sorted(previous_candidates)[0][1]
        for pronoun in ("我", "他", "她"):
            if pronoun in paragraph:
                cid = self._pronoun_character(pronoun)
                if cid:
                    return cid
        return ""

    def _name_mentions(self, text: str) -> list[tuple[int, int, str]]:
        found: dict[tuple[int, int, str], None] = {}
        for cid, card in self.characters.items():
            names = [str(card.get("name") or "")]
            aliases = card.get("aliases")
            if isinstance(aliases, list):
                names.extend(str(alias) for alias in aliases)
            for name in [item.strip() for item in names if item.strip()]:
                if name in {"我", "你", "他", "她"}:
                    continue
                for match in re.finditer(re.escape(name), text):
                    found[(match.start(), match.end(), cid)] = None
        return sorted(found)

    def _active_characters(self, paragraphs: list[str], previous: str = "") -> list[str]:
        """本场景实际出现的人物；用于无标注台词的双人轮换。"""
        text = "\n".join(str(item or "") for item in paragraphs) + "\n" + str(previous or "")
        active: list[str] = []
        for cid, card in self.characters.items():
            names = [str(card.get("name") or "")]
            aliases = card.get("aliases")
            if isinstance(aliases, list):
                names.extend(str(alias) for alias in aliases)
            if any(name and name not in {"我", "你", "他", "她"} and name in text for name in names):
                active.append(cid)
        return active

    @staticmethod
    def _has_speech(text: str) -> bool:
        return bool(re.search("[" + SPEECH_VERBS + "]", text))

    def _dialogue_source(self, paragraph: str, previous: str, speaker: str) -> str:
        """source 要能证明说话人：当前段没点名时，把上一段一并纳入引用。"""
        card = self.characters.get(speaker) or {}
        names = [str(card.get("name") or "")]
        aliases = card.get("aliases")
        if isinstance(aliases, list):
            names.extend(str(alias) for alias in aliases)
        names = [item for item in names if item.strip()]
        if not any(name in paragraph for name in names) and previous:
            # 无标注台词必须带上相邻对话/叙述，让监督能按轮换关系核对。
            return _clean_line(f"{previous}\n{paragraph}")[:2000]
        return _clean_line(paragraph)[:2000]

    def _quote_speaker(
        self,
        paragraph: str,
        match: re.Match[str],
        previous: str,
        last_named: str,
        last_speaker: str,
        fallback: str,
        alternate: str = "",
    ) -> str:
        before = paragraph[max(0, match.start() - 40) : match.start()]
        after = paragraph[match.end() : match.end() + 40]
        prefix = self._name_mentions(paragraph[: match.start()])
        if prefix:
            last_named = prefix[-1][2]
        before_mentions = self._name_mentions(before)
        before_candidates = [
            (len(before) - end, cid)
            for _start, end, cid in before_mentions
            if self._has_speech(before[end:])
        ]
        if before_candidates:
            return min(before_candidates)[1]
        after_mentions = self._name_mentions(after)
        after_candidates = [
            (start, cid)
            for start, _end, cid in after_mentions
            if self._has_speech(after[:start]) or self._has_speech(after[start : start + 6])
        ]
        if after_candidates:
            return min(after_candidates)[1]
        # 引号后的动作主语：“……”阿棠擦着杯子
        if after_mentions:
            nearest_after = min(after_mentions, key=lambda item: item[0])
            if nearest_after[0] <= 12:
                return nearest_after[2]
        # 引号前的动作主语
        if before_mentions:
            nearest_before = max(before_mentions, key=lambda item: item[1])
            if len(before) - nearest_before[1] <= 12:
                return nearest_before[2]
        # 无姓名小说：明显代词 + 说话/动作动词同样视为明确标注。
        pronoun = self._pronoun_in_clause(before, reverse=True) or self._pronoun_in_clause(after)
        if pronoun:
            cid = self._pronoun_character(pronoun)
            if cid:
                return cid
        # 没有明显标注时，只按双人对话的交替轮换推断；
        # 当前段落完全没点名才启用，避免覆盖段落内的动作主语。
        if not self._name_mentions(paragraph) and alternate:
            return alternate
        return fallback or last_named or last_speaker

    def _scene_steps(
        self,
        scene: dict[str, Any],
        *,
        scene_id: str,
        previous_paragraph: str = "",
        previous_speaker: str = "",
    ) -> tuple[list[dict[str, Any]], str]:
        steps: list[dict[str, Any]] = []
        previous = previous_paragraph
        last_speaker = previous_speaker
        last_named = self._character_for(previous, "") if previous else ""
        shown: set[str] = set()
        active = self._active_characters(scene.get("paragraphs") or [], previous)
        # 只有两个人物的项目里，即使本场景只点了一个人的名字，
        # 也能确定另一个说话人；三人以上不猜。
        if len(active) < 2 and len(self.characters) == 2:
            active = list(self.characters)
        if previous_speaker and previous_speaker not in active:
            active.append(previous_speaker)
        speaker_history = [previous_speaker] if previous_speaker else []

        def alternate_for(last: str) -> str:
            """无标注时按最近的双人发言顺序轮流；不足两人则不猜。"""
            if not last or len(active) < 2:
                return ""
            for cid in reversed(speaker_history):
                if cid != last and cid in active:
                    return cid
            for cid in active:
                if cid != last:
                    return cid
            return ""

        for paragraph in scene.get("paragraphs", []):
            matches = list(QUOTE_RE.finditer(paragraph))
            fallback = self._character_for(paragraph, previous)
            if fallback and _paragraph_is_thought(paragraph):
                if fallback not in shown:
                    steps.append({"type": "show", "character": fallback})
                    shown.add(fallback)
                steps.append(
                    {
                        "type": "narration",
                        "mode": "thought",
                        "speaker": fallback,
                        "text": _clean_line(_strip_thought_attribution(paragraph)),
                    }
                )
                last_named = fallback
            elif matches:
                speakers: list[str] = []
                for match in matches:
                    speaker = self._quote_speaker(
                        paragraph,
                        match,
                        previous,
                        last_named,
                        last_speaker,
                        fallback,
                        alternate=alternate_for(last_speaker),
                    )
                    speakers.append(speaker)
                    if speaker:
                        last_speaker = speaker
                        last_named = speaker
                        if speaker not in speaker_history:
                            speaker_history.append(speaker)
                if not any(speakers):
                    steps.append({"type": "narration", "text": _clean_line(paragraph)})
                    mentions = self._name_mentions(paragraph)
                    if mentions:
                        last_named = mentions[-1][2]
                else:
                    cursor = 0
                    for index, (match, speaker) in enumerate(zip(matches, speakers)):
                        prefix = paragraph[cursor : match.start()]
                        prefix_mentions = self._name_mentions(prefix)
                        if prefix_mentions:
                            last_named = prefix_mentions[-1][2]
                        if prefix.strip() and not _is_quote_attribution(prefix):
                            steps.append({"type": "narration", "text": _clean_line(prefix)})
                        if speaker:
                            if speaker not in shown:
                                steps.append({"type": "show", "character": speaker})
                                shown.add(speaker)
                            source = self._dialogue_source(paragraph, previous, speaker)
                            step = {
                                "type": "dialogue",
                                "speaker": speaker,
                                "text": _clean_line(match.group(1)),
                                "emotion": "neutral",
                                "source": source,
                            }
                            card = self.characters.get(speaker) or {}
                            names = [str(card.get("name") or "")]
                            aliases = card.get("aliases")
                            if isinstance(aliases, list):
                                names.extend(str(alias) for alias in aliases)
                            if any(name and name in source for name in names):
                                step["speaker_evidence"] = "source 中包含说话人或人物代词，可核对"
                            else:
                                step["speaker_evidence"] = (
                                    "原文没有显式说话标注；按相邻对话双方交替推断"
                                )
                            steps.append(step)
                            last_speaker = speaker
                            last_named = speaker
                        else:
                            steps.append(
                                {"type": "narration", "text": _clean_line(match.group(1))}
                            )
                        next_start = matches[index + 1].start() if index + 1 < len(matches) else len(paragraph)
                        tail_mentions = self._name_mentions(paragraph[match.end() : next_start])
                        if tail_mentions:
                            last_named = tail_mentions[-1][2]
                        cursor = match.end()
                    suffix = paragraph[cursor:]
                    suffix_mentions = self._name_mentions(suffix)
                    if suffix_mentions:
                        last_named = suffix_mentions[-1][2]
                    if suffix.strip() and not _is_quote_attribution(suffix):
                        steps.append({"type": "narration", "text": _clean_line(suffix)})
            else:
                steps.append({"type": "narration", "text": _clean_line(paragraph)})
                mentions = self._name_mentions(paragraph)
                if mentions:
                    last_named = mentions[-1][2]
            previous = paragraph
        if not steps:
            steps.append({"type": "narration", "text": "（这一幕没有文本）"})
        return _assign_positions(steps, self.characters), last_speaker

    def _llm_scene(self, scene: dict[str, Any], scene_id: str) -> dict[str, Any] | None:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(self.bible), priority=0),
            ContextBlock("SCENE", "scene", "\n".join(scene.get("paragraphs", [])), priority=0),
        ]
        try:
            result = self.agent.run(
                f"把场景 {scene_id} 改写成视觉小说演出脚本：输出 scene_id、beats、dialogue"
                "（speaker 用人物 ID）、staging（地点/时间/光线）与 character_memory_updates。"
                "beats 每项可以是字符串，或对象 {type: narration|thought, text, speaker, position, emotion}；"
                "心理描写用 type=thought、speaker=人物 ID，并让该人物立绘上场；"
                "dialogue 补 position（left/center/right），同一说话人已上场时不要重复 show；"
                "每句 dialogue 必须给出 speaker：有显式说话标注时严格按标注；"
                "没有标注时，看相邻台词是否双人交替轮换；不能确定就降级为旁白，不要硬猜；"
                "每句 dialogue 必须给出 source：原文中包含该台词和说话人归属的原句/原段，"
                "交替推断时带上相邻上下文，逐字引用，不得改写；"
                "同一 staging.location 只对应一个背景，不要为每个 beat 或情绪换背景。"
                "旁白保留原文叙述人称；第一人称原文不要改成第三人称。"
                "不要新增改变主线的情节。" + VN_ADAPTATION_RULES,
                context_blocks=blocks,
                task_id=f"direct:{scene_id}",
                output_mode="json",
                temperature=self.params.temperature("direct"),
                budget=max(self.agent.context_budget, sum(block.tokens for block in blocks) + 500),
            )
        except AgentError:
            return None
        output = result.output
        if not isinstance(output, dict):
            return None
        steps: list[dict[str, Any]] = []
        shown: set[str] = set()

        def ensure_show(character: str) -> None:
            if character and character not in shown:
                steps.append({"type": "show", "character": character})
                shown.add(character)

        for beat in output.get("beats") or []:
            if isinstance(beat, str):
                if beat.strip():
                    steps.append({"type": "narration", "text": _clean_line(beat)})
                continue
            if not isinstance(beat, Mapping):
                continue
            text = _clean_line(str(beat.get("text") or beat.get("line") or ""))
            if not text:
                continue
            kind = str(beat.get("type") or beat.get("mode") or "narration").strip().lower()
            speaker = str(beat.get("speaker") or "")
            if speaker and speaker not in self.characters:
                speaker = ""
            position = str(beat.get("position") or "")
            if position not in {"left", "center", "right"}:
                position = ""
            emotion = str(beat.get("emotion") or "")
            if kind == "thought" and speaker:
                ensure_show(speaker)
                step = {
                    "type": "narration",
                    "mode": "thought",
                    "speaker": speaker,
                    "text": text,
                }
                if position:
                    step["position"] = position
                if emotion:
                    step["emotion"] = emotion
                steps.append(step)
            elif kind == "dialogue" and speaker:
                ensure_show(speaker)
                step = {
                    "type": "dialogue",
                    "speaker": speaker,
                    "text": text,
                    "source": _clean_line(str(beat.get("source") or ""))[:2000],
                }
                if position:
                    step["position"] = position
                if emotion:
                    step["emotion"] = emotion
                steps.append(step)
            else:
                step = {"type": "narration", "text": text}
                if speaker:
                    step["speaker"] = speaker
                    ensure_show(speaker)
                if position:
                    step["position"] = position
                if emotion:
                    step["emotion"] = emotion
                steps.append(step)
        for item in output.get("dialogue") or []:
            if not isinstance(item, Mapping):
                continue
            speaker = str(item.get("speaker") or "")
            if speaker not in self.characters:
                continue
            line = _clean_line(str(item.get("line") or item.get("text") or ""))
            if not line:
                continue
            ensure_show(speaker)
            step = {
                "type": "dialogue",
                "speaker": speaker,
                "text": line,
                "emotion": str(item.get("emotion") or "neutral"),
                "source": _clean_line(str(item.get("source") or ""))[:2000],
            }
            position = str(item.get("position") or "")
            if position in {"left", "center", "right"}:
                step["position"] = position
            steps.append(step)
        if not steps:
            return None
        _normalize_steps(steps)
        return {
            "steps": _assign_positions(steps, self.characters),
            "staging": output.get("staging") if isinstance(output.get("staging"), Mapping) else {},
        }

    def _best_location(self, text: str) -> str:
        """用圣经地点别名匹配场景原文，避免 LLM 把西门场景标成花坛。"""
        locations = self.bible.world.get("locations") if isinstance(self.bible.world, dict) else None
        if not isinstance(locations, list) or not locations:
            return ""
        body = str(text or "")
        best_name = ""
        best_score = 0
        for item in locations:
            if not isinstance(item, Mapping):
                continue
            name = str(item.get("name") or "").strip()
            candidates = [name, str(item.get("id") or "").strip()]
            aliases = item.get("aliases")
            if isinstance(aliases, list):
                candidates.extend(str(alias) for alias in aliases)
            score = sum(body.count(candidate) for candidate in candidates if candidate)
            if score > best_score:
                best_score = score
                best_name = name
        return best_name

    def _canonical_location(self, value: Any, fallback: str = "") -> str:
        text = str(value or "").strip() or str(fallback or "").strip()
        if not text:
            return "未命名场景"
        normalized = _normalize_location(text)
        locations = self.bible.world.get("locations") if isinstance(self.bible.world, dict) else None
        if isinstance(locations, list):
            for item in locations:
                if not isinstance(item, Mapping):
                    continue
                name = str(item.get("name") or "").strip()
                names = [name, str(item.get("id") or "").strip()]
                aliases = item.get("aliases")
                if isinstance(aliases, list):
                    names.extend(str(alias) for alias in aliases)
                for candidate in [name, *names]:
                    candidate_norm = _normalize_location(candidate)
                    if not candidate_norm:
                        continue
                    if (
                        candidate_norm == normalized
                        or (len(candidate_norm) >= 3 and candidate_norm in normalized)
                        or (len(normalized) >= 3 and normalized in candidate_norm)
                    ):
                        return name or candidate
        return text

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

    def _llm_revise_scene(
        self,
        scene: Mapping[str, Any],
        review: Review,
        source_text: str,
        *,
        round_no: int = 1,
        scene_id: str = "",
    ) -> dict[str, Any] | None:
        blocks = [
            ContextBlock("BIBLE", "bible", format_bible(self.bible), priority=0),
            ContextBlock("SCENE-SCRIPT", "vn_script", json.dumps(dict(scene), ensure_ascii=False), priority=0),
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
                "你是导演。根据 REVIEW-ISSUES 调整本场景的演出效果：立绘上场/退场、"
                "left/center/right 站位、表情、停顿、转场与背景复用；"
                "不得改台词文本、speaker 与 source（编剧已按监督意见修正，必须保留）；"
                "同一 staging.location 只用一个背景；steps.type 仅用 narration/dialogue/show/hide/"
                "background/wait/bgm/sfx/end/choice/jump；停顿用 wait，不要输出 pause 或 emote；"
                "background 步骤必须填写 asset，且只能使用本场景背景；不需要转场时省略该步骤；"
                "输出完整场景 JSON：scene_id、steps、staging。"
                f"\n场景：{scene_id or scene.get('id')}；这是第 {round_no} 轮修订。",
                context_blocks=blocks,
                task_id=f"vn_revise:direct:{scene_id or scene.get('id')}:{round_no}",
                output_mode="json",
                schema_override=SCENE_REVISION_SCHEMA,
                temperature=self.params.temperature("direct"),
            )
        except AgentError as exc:
            self._log_revision_failure("direct", scene_id or str(scene.get("id") or ""), round_no, exc)
            return None
        except Exception as exc:  # noqa: BLE001 - 单场景模型失败不能中止整轮修订
            self._log_revision_failure("direct", scene_id or str(scene.get("id") or ""), round_no, exc)
            return None
        output = result.output
        if not isinstance(output, dict) or not isinstance(output.get("steps"), list):
            return None
        return {
            "steps": output["steps"],
            "staging": output.get("staging") if isinstance(output.get("staging"), Mapping) else None,
        }

    def revise_script(
        self,
        script: dict[str, Any],
        review: Review,
        source_text: str,
        *,
        round_no: int = 1,
    ) -> dict[str, Any]:
        value = json.loads(json.dumps(script, ensure_ascii=False))
        source_units = _source_units(source_text)
        source_original = normalize_source_text(source_text)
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
            scene_review = Review(
                artifact_id=review.artifact_id,
                verdict=review.verdict,
                score=review.score,
                issues=relevant,
                summary=review.summary,
            )
            if self.revision_llm and scene_review.issues:
                revised = self._llm_revise_scene(
                    scene, scene_review, source_text,
                    round_no=round_no, scene_id=str(scene.get("id") or ""),
                )
                if revised:
                    _normalize_steps(revised["steps"])
                    scene["steps"] = revised["steps"]
                    if revised.get("staging"):
                        scene["staging"] = revised["staging"]
            steps = scene.get("steps")
            if isinstance(steps, list):
                _repair_scene_sources(
                    {"steps": steps}, source_text, self.characters,
                    units=source_units, original=source_original,
                )
                scene["steps"] = _assign_positions(steps, self.characters)
            staging = scene.get("staging")
            staging = dict(staging) if isinstance(staging, Mapping) else {}
            location = self._canonical_location(
                staging.get("location"), scene.get("title") or ""
            )
            staging["location"] = location
            scene["staging"] = staging
            scene["background"] = _background_asset(location)
        _unify_backgrounds(list(value.get("scenes") or []))
        return normalize_script(value)

    def repair_script_sources(self, script: dict[str, Any], source_text: str) -> dict[str, Any]:
        """归属后重新核对每句 source；避免 LLM 只回填台词本身。"""
        units = _source_units(source_text)
        original = normalize_source_text(source_text)
        for scene in script.get("scenes") or []:
            if isinstance(scene, dict):
                _repair_scene_sources(
                    scene, source_text, self.characters,
                    units=units, original=original,
                )
        return script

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
            appearance = card.get("appearance") if isinstance(card.get("appearance"), dict) else {}
            characters[cid] = {
                "name": str(card.get("name") or cid),
                "gender": str(
                    card.get("gender") or appearance.get("gender") or "未明确"
                ).strip(),
                "color": _character_color(index),
                "voice": str((card.get("voice") or {}).get("voice_id") or ""),
                "sprite": f"characters/{cid}.png",
                "appearance": appearance,
                "aliases": list(card.get("aliases") or []) if isinstance(card.get("aliases"), list) else [],
            }
        if not characters:
            characters["CH-001"] = {
                "name": "旁白",
                "gender": "未明确",
                "color": "#b23a2b",
                "voice": "claire",
                "sprite": "characters/CH-001.png",
            }
        scenes: list[dict[str, Any]] = []
        source_units = _source_units(manuscript)
        source_original = normalize_source_text(manuscript)
        previous_paragraph = ""
        previous_speaker = ""
        previous_location = ""
        for index, chunk in enumerate(scene_chunks, 1):
            scene_id = f"S{index:02d}"
            steps, previous_speaker = self._scene_steps(
                chunk,
                scene_id=scene_id,
                previous_paragraph=previous_paragraph,
                previous_speaker=previous_speaker,
            )
            if chunk.get("paragraphs"):
                previous_paragraph = chunk["paragraphs"][-1]
            staging: dict[str, Any] = {
                "location": self._canonical_location(
                    chunk.get("location"), chunk.get("title") or ""
                ),
            }
            for key in ("time", "lighting"):
                if chunk.get(key):
                    staging[key] = chunk[key]
            if self.use_llm:
                llm = self._llm_scene(chunk, scene_id)
                if llm:
                    steps = llm["steps"]
                    llm_staging = llm.get("staging") or {}
                    if isinstance(llm_staging, Mapping):
                        for key in ("location", "time", "lighting"):
                            if llm_staging.get(key):
                                staging[key] = llm_staging[key]
                    staging["location"] = self._canonical_location(
                        staging.get("location"), chunk.get("location") or chunk.get("title") or ""
                    )
            best_location = self._best_location(
                "\n".join(chunk.get("paragraphs") or [])
            )
            if best_location:
                staging["location"] = best_location
            elif previous_location and (
                isinstance(self.bible.world.get("locations"), list)
                and self.bible.world.get("locations")
            ):
                staging["location"] = previous_location
            _repair_scene_sources(
                {"steps": steps}, manuscript, self.characters,
                units=source_units, original=source_original,
            )
            background = _background_asset(str(staging.get("location") or ""))
            previous_location = str(staging.get("location") or "")
            scenes.append(
                {
                    "id": scene_id,
                    "title": chunk["title"],
                    "background": background,
                    "staging": staging,
                    "source_excerpt": "\n".join(chunk.get("paragraphs") or []),
                    "steps": steps,
                }
            )
        _unify_backgrounds(scenes)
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
                "backgrounds_total": len({scene["background"] for scene in scenes}),
            },
            "characters": characters,
            "scenes": scenes,
        }
