"""角色级 LLM 后端：真实客户端 / 确定性 Mock / 脚本化测试后端。"""

from __future__ import annotations

import json
from typing import Any, Mapping, Protocol, Sequence

from studio.llm.client import TextClient, TextResult

MOCK_MODEL = "mock-deepseek"


class LLMBackend(Protocol):
    def complete(
        self,
        *,
        role: str,
        task_id: str,
        messages: Sequence[Mapping[str, Any]],
        system: str | None,
        temperature: float,
        max_tokens: int,
        thinking: str | None = None,
    ) -> TextResult: ...


class BackendError(RuntimeError):
    pass


class LiveBackend:
    def __init__(self, client: TextClient) -> None:
        self.client = client

    @classmethod
    def from_settings(cls, settings: Any) -> "LiveBackend":
        return cls(
            TextClient(
                api_url=settings.main_api_url,
                api_key=settings.main_api_key,
                model=settings.main_model,
                protocol=settings.main_protocol,
                thinking=settings.main_thinking,
                timeout=settings.main_timeout,
                max_tokens=settings.main_max_tokens,
            )
        )

    def complete(
        self,
        *,
        role: str,
        task_id: str,
        messages: Sequence[Mapping[str, Any]],
        system: str | None,
        temperature: float,
        max_tokens: int,
        thinking: str | None = None,
    ) -> TextResult:
        return self.client.complete(
            messages,
            system=system,
            temperature=temperature,
            max_tokens=max_tokens,
            thinking=thinking,
        )


class ScriptedBackend:
    """按队列返回预设文本；用于工具循环、重试等测试。"""

    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        *,
        role: str,
        task_id: str,
        messages: Sequence[Mapping[str, Any]],
        system: str | None,
        temperature: float,
        max_tokens: int,
        thinking: str | None = None,
    ) -> TextResult:
        self.calls.append(
            {
                "role": role,
                "task_id": task_id,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "thinking": thinking,
                "system": system or "",
            }
        )
        text = self._responses.pop(0) if self._responses else "{}"
        return TextResult(
            text=text,
            model="scripted-model",
            protocol="scripted",
            input_tokens=0,
            output_tokens=0,
            finish_reason="stop",
            latency_ms=0,
            endpoint="scripted://",
            warnings=("scripted",),
        )


# ---------------------------------------------------------------------------
# Mock 故事：P1 验收用，不依赖网络，也不代表真实创作质量
# ---------------------------------------------------------------------------

MOCK_BIBLE: dict[str, Any] = {
    "title": "雨夜客栈",
    "genre": ["仙侠", "悬疑"],
    "tone": "冷峻、克制、雨夜",
    "world": {
        "time_place": "架空大曜王朝，南方雨城，三更宵禁",
        "rules": [
            {
                "id": "WB-RULE-001",
                "statement": "剑修以气御剑，气竭则剑落，不能凭空飞行",
                "constraints": ["气竭后至少半炷香不能再用剑"],
                "exceptions": [],
            },
            {
                "id": "WB-RULE-002",
                "statement": "城中宵禁，三更后街上无平民，持巡夜司令牌者例外",
                "constraints": [],
                "exceptions": ["持令牌的巡夜司人员"],
            },
            {
                "id": "WB-RULE-003",
                "statement": "客栈后院枯井的井壁刻着旧剑谱，只有雨夜水位下降时才看得见",
                "constraints": ["只在雨夜可读"],
                "exceptions": [],
            },
        ],
        "factions": [
            {
                "id": "WB-FAC-001",
                "name": "巡夜司",
                "goal": "缉拿逃犯，维持宵禁",
                "resources": ["令牌", "弩手"],
            }
        ],
        "glossary": [
            {"id": "WB-TERM-001", "term": "气竭", "meaning": "剑修真氣耗尽，短时间内无法御剑"}
        ],
    },
    "characters": [
        {
            "id": "CH-001",
            "name": "沈砚",
            "role": "protagonist",
            "gender": "男",
            "age": "二十七",
            "appearance": {
                "hair": "黑发束冠",
                "eyes": "琥珀色",
                "outfit": "洗旧的青衫",
                "build": "清瘦",
            },
            "personality": {
                "traits": ["克制", "记仇", "对弱者心软"],
                "flaw": "把承诺看得比命重",
                "desire": "查清灭门真相",
                "fear": "再次失去同伴",
            },
            "speech": {
                "rhythm": "短句，极少感叹",
                "vocabulary": "文白夹杂，避免现代语",
                "tics": ["说反话前先沉默半拍"],
                "examples": ["“不必。我欠你的，会还。”"],
            },
            "relationships": [
                {"target": "CH-002", "attitude": "警惕但依赖", "history": "雨夜同避追杀"}
            ],
            "knowledge_boundary": ["不知道自己被通缉的真实原因"],
            "secrets": ["佩剑是父亲的遗物"],
            "voice": {"voice_id": "alex", "speed": 1.0, "gain": 0.0},
            "memory": {},
        },
        {
            "id": "CH-002",
            "name": "阿棠",
            "role": "supporting",
            "gender": "女",
            "age": "三十",
            "appearance": {
                "hair": "松松挽起",
                "eyes": "深褐",
                "outfit": "靛蓝布裙",
                "build": "瘦而稳",
            },
            "personality": {
                "traits": ["圆滑", "心软", "消息灵通"],
                "flaw": "不肯欠人情",
                "desire": "守住客栈",
                "fear": "旧事被翻出来",
            },
            "speech": {
                "rhythm": "慢，爱用反问",
                "vocabulary": "市井中带文气",
                "tics": ["擦杯子时看人"],
                "examples": ["“客官，雨大，先把刀放下。”"],
            },
            "relationships": [
                {"target": "CH-001", "attitude": "试探中带旧情", "history": "认得那把剑"}
            ],
            "knowledge_boundary": ["知道剑的来历但不说", "不知道沈砚失忆"],
            "secrets": ["曾受沈父救命之恩"],
            "voice": {"voice_id": "claire", "speed": 1.0, "gain": 0.0},
            "memory": {},
        },
        {
            "id": "CH-003",
            "name": "裴照",
            "role": "antagonist",
            "gender": "男",
            "age": "三十五",
            "appearance": {
                "hair": "一丝不乱",
                "eyes": "冷灰",
                "outfit": "玄色巡夜司服",
                "build": "肩背笔直",
            },
            "personality": {
                "traits": ["冷硬", "守规矩", "记仇"],
                "flaw": "把规矩看得比人重",
                "desire": "为师弟报仇",
                "fear": "承认自己抓错人",
            },
            "speech": {
                "rhythm": "短句，公事公办",
                "vocabulary": "官话",
                "tics": ["说话前先看刀"],
                "examples": ["“巡夜司办案，闲人退避。”"],
            },
            "relationships": [
                {"target": "CH-001", "attitude": "认定其杀人", "history": "师弟死于同式剑伤"}
            ],
            "knowledge_boundary": ["不知道真凶另有其人"],
            "secrets": ["师弟死前曾给他一封信"],
            "voice": {"voice_id": "benjamin", "speed": 1.0, "gain": 0.0},
            "memory": {},
        },
    ],
    "style": {
        "id": "ST-001",
        "label": "冷峻仙侠·雨夜",
        "diction": "文白夹杂，少形容词堆叠",
        "rhythm": "短句为主，动作段落加快",
        "imagery": ["雨", "铁器", "旧灯", "血"],
        "taboos": ["现代网络语", "过度抒情", "解释性旁白"],
        "examples": ["雨声像一层薄铁，罩住了整座客栈。"],
    },
    "outline": {
        "chapters": [
            {
                "id": "C01",
                "title": "雨夜醒客",
                "goal": "沈砚在客栈醒来，确认自己失去记忆并被追捕",
                "conflict": "阿棠试探，巡夜司敲门",
                "turn": "沈砚发现自己左肩中箭却想不起怎么受伤",
                "hook": "门外响起巡夜司的铜锣",
                "summary": "沈砚在客栈醒来，巡夜司上门。",
            },
            {
                "id": "C02",
                "title": "灯下旧剑",
                "goal": "沈砚确认佩剑与自己的身份有关",
                "conflict": "裴照进客栈搜查，沈砚藏身",
                "turn": "阿棠认出剑却不说破",
                "hook": "枯井水位下降，井壁露出剑谱",
                "summary": "裴照搜查客栈，阿棠试探沈砚。",
            },
            {
                "id": "C03",
                "title": "井底剑鸣",
                "goal": "沈砚在井底剑谱前恢复部分记忆，决定离开",
                "conflict": "裴照追至后院，沈砚气竭",
                "turn": "阿棠开门放走沈砚，自己留下应付",
                "hook": "雨停时，裴照在井边捡到一枚旧剑穗",
                "summary": "沈砚在井底恢复部分记忆，阿棠助他脱身。",
            },
        ]
    },
    "assumptions": ["短篇，3 章", "第三人称过去时", "大众分级", "结局偏释然"],
    "questions": [
        {
            "id": "q1",
            "question": "结局更偏释然还是反转？",
            "options": ["释然", "反转"],
            "default": "释然",
            "impact": "影响第三章节拍与结尾留白",
        }
    ],
    "research": [],
}

_C01 = """
雨声像一层薄铁，罩住了整座客栈。

沈砚在一张硬板床上醒来时，左肩先疼了一下。他伸手去摸，摸到一圈湿透的布，布下是箭伤。房间里只有一盏旧灯，灯芯短得快要舔到灯油。

他坐起来，发现自己的剑放在桌上，剑鞘上有一道很深的旧痕。他记得剑的重量，却不记得自己为什么在这里。

门吱呀一声开了。阿棠端着一碗姜汤进来，目光在他脸上停了一瞬，又落到那把剑上。

“客官醒了。”她把姜汤放下，“雨大，路断，先住一晚。”

沈砚没有端碗。他问：“我在这里住了多久？”

“三天。”阿棠擦着杯子，语气很慢，“三天前你倒在门口，身上有血，手里攥着这把剑。”

沈砚看向剑。他试着回忆，脑子里只有一片雨声。

门外忽然响起铜锣，三长两短。阿棠的手停了一下。

“巡夜司。”她说，“客官，把剑收好。”

沈砚握住剑柄，指节发白。他不知道自己为什么要躲，但身体先于记忆做出了反应。
"""

_C02 = """
铜锣声停在门外。阿棠把灯芯挑亮，示意沈砚躲到柜台后。

裴照带着两名弩手进来，玄色官服上全是水。他先看了一圈大堂，才看向阿棠。

“巡夜司办案。”他说，“昨夜城西死了人，剑伤。有人看见一个青衫剑客往这边来。”

阿棠笑了笑：“官爷，雨夜客栈来来往往，青衫客没有十个也有八个。”

裴照没有笑。他走到桌边，手指在桌面上抹了一下，捻到一点未干的血。

“后院查过了？”

“查过。”阿棠说，“一口枯井，几间空房，没有活人。”

沈砚在柜台后屏住呼吸。他能听见自己的心跳，也能听见裴照的靴子一步步靠近。

就在这时，阿棠忽然提高了声音：“官爷，后院的井水退了，你要不要去看看？”

裴照停住。他看了阿棠一眼，转身往后院走。

沈砚松了一口气，却听见阿棠低声说：“你的剑，我认得。”

他抬头。阿棠没有看他，只看着那盏旧灯。

“你父亲当年也用过这把剑。”她说，“但他不该把剑留给你。”

沈砚张了张嘴，脱口而出：“我失忆了，什么都不记得。”

阿棠终于看向他，眼神冷了下来。
"""

_C02_REVISED = """
铜锣声停在门外。阿棠把灯芯挑亮，示意沈砚躲到柜台后。

裴照带着两名弩手进来，玄色官服上全是水。他先看了一圈大堂，才看向阿棠。

“巡夜司办案。”他说，“昨夜城西死了人，剑伤。有人看见一个青衫剑客往这边来。”

阿棠笑了笑：“官爷，雨夜客栈来来往往，青衫客没有十个也有八个。”

裴照没有笑。他走到桌边，手指在桌面上抹了一下，捻到一点未干的血。

“后院查过了？”

“查过。”阿棠说，“一口枯井，几间空房，没有活人。”

沈砚在柜台后屏住呼吸。他能听见自己的心跳，也能听见裴照的靴子一步步靠近。

就在这时，阿棠忽然提高了声音：“官爷，后院的井水退了，你要不要去看看？”

裴照停住。他看了阿棠一眼，转身往后院走。

沈砚松了一口气，却听见阿棠低声说：“你的剑，我认得。”

他抬头。阿棠没有看他，只看着那盏旧灯。

“你父亲当年也用过这把剑。”她说，“但他不该把剑留给你。”

沈砚沉默半拍，把剑往身后藏了半寸。

“你认错了。”他说，“我只欠你一碗姜汤的人情。”

阿棠终于看向他，眼神冷了下来。她没有再追问，只把擦了一半的杯子放回柜上。
"""

_C03 = """
后院的水声比前堂更响。枯井边的青石被雨洗得发亮，井绳垂在半空，像一根绷紧的弦。

沈砚顺着井绳下去时，左肩的伤口又裂开了。井壁湿滑，他用手掌一寸寸摸过去，终于摸到一道刻痕。那是一式剑谱，起手与他记忆里某个模糊的影子重合。

他闭上眼。雨声里，有人叫他的名字，又有人倒在血泊里。他想看清那人的脸，脑子里却只剩下一声剑鸣。

井口忽然传来靴声。

“沈砚。”裴照的声音从上头压下来，“你还要躲到什么时候？”

沈砚握紧剑。剑气刚起，左肩便像被铁钉贯穿，整条手臂瞬间失了力。他单膝跪在井底，听见剑尖磕在石头上。

“气竭。”裴照说，“你跑不了。”

井口的光被阿棠挡住。她端着一盏灯，站在裴照身后，声音很轻：“官爷，井底湿，下去容易，上来难。”

裴照回头的一瞬，阿棠把灯往井里一丢。火在雨里灭得很快，但那一瞬的黑足够沈砚抓住井绳。

他翻上井口时，阿棠已经把后门推开。

“走吧。”她说，“别回头。”

沈砚看了她一眼。雨声太大，他没能说出一句完整的话。

他走进雨里。身后，裴照在井边捡起一枚被水泡旧的剑穗，脸色一点点沉下去。
"""

MOCK_META: dict[str, dict[str, Any]] = {
    "C01": {
        "world_updates": [],
        "continuity_notes": ["沈砚左肩中箭，失去记忆", "阿棠收留沈砚三天", "巡夜司敲锣搜查"],
        "open_threads": ["沈砚为什么被追捕", "阿棠为何认得那把剑"],
        "facts": [
            {"statement": "沈砚左肩中箭，失去记忆", "source": "C01"},
            {"statement": "阿棠收留沈砚三天", "source": "C01"},
        ],
        "summary": "沈砚在雨夜客栈醒来，巡夜司上门搜查。",
    },
    "C02": {
        "world_updates": [],
        "continuity_notes": ["裴照进客栈搜查", "阿棠认出剑与沈父有关"],
        "open_threads": ["沈父与剑的来历", "裴照为何追查剑伤"],
        "facts": [{"statement": "阿棠认得沈砚的剑，并提到沈父", "source": "C02"}],
        "summary": "裴照搜查客栈，阿棠试探沈砚。",
    },
    "C03": {
        "world_updates": [
            {
                "kind": "character_note",
                "character_id": "CH-003",
                "statement": "裴照认得旧剑穗，开始怀疑真凶另有其人",
                "source": "C03",
            }
        ],
        "continuity_notes": ["沈砚在井底看到旧剑谱，恢复部分记忆", "沈砚气竭，阿棠放走他", "裴照捡到旧剑穗"],
        "open_threads": ["旧剑穗的主人是谁", "沈砚何时恢复完整记忆", "阿棠如何应付裴照"],
        "facts": [
            {"statement": "沈砚在枯井井壁看到旧剑谱", "source": "C03"},
            {"statement": "阿棠放走沈砚", "source": "C03"},
        ],
        "summary": "沈砚在井底恢复部分记忆，阿棠助他脱身。",
    },
}


def _with_meta(text: str, meta: dict[str, Any]) -> str:
    return text.strip() + "\n\n<<<META\n" + json.dumps(meta, ensure_ascii=False, indent=2) + "\nMETA>>>"


MOCK_CHAPTER_TEXT = {
    "C01": _with_meta(_C01, MOCK_META["C01"]),
    "C02": _with_meta(_C02, MOCK_META["C02"]),
    "C02_REVISED": _with_meta(_C02_REVISED, MOCK_META["C02"]),
    "C03": _with_meta(_C03, MOCK_META["C03"]),
}


class MockBackend:
    """确定性 Mock：让 P1 在无密钥、无网络时跑完整条文本流水线。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._review_rounds: dict[str, int] = {}

    def _result(self, text: str, role: str, task_id: str) -> TextResult:
        return TextResult(
            text=text,
            model=MOCK_MODEL,
            protocol="mock",
            input_tokens=0,
            output_tokens=0,
            finish_reason="stop",
            latency_ms=0,
            endpoint=f"mock://{role}/{task_id}",
            warnings=("mock",),
        )

    def _review(self, artifact_id: str, *, verdict: str, score: int, issues: list[dict[str, Any]], summary: str) -> str:
        return json.dumps(
            {
                "artifact_id": artifact_id,
                "verdict": verdict,
                "score": score,
                "issues": issues,
                "summary": summary,
                "sources": [],
            },
            ensure_ascii=False,
            indent=2,
        )

    def complete(
        self,
        *,
        role: str,
        task_id: str,
        messages: Sequence[Mapping[str, Any]],
        system: str | None,
        temperature: float,
        max_tokens: int,
        thinking: str | None = None,
    ) -> TextResult:
        self.calls.append(
            {
                "role": role,
                "task_id": task_id,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "thinking": thinking,
            }
        )

        if role == "preprocess":
            return self._result(json.dumps(MOCK_BIBLE, ensure_ascii=False, indent=2), role, task_id)

        if role == "screenwrite":
            chapter_id = task_id.split(":")[1] if ":" in task_id else task_id
            revised = task_id.endswith(":revise")
            if chapter_id == "C02" and revised:
                return self._result(MOCK_CHAPTER_TEXT["C02_REVISED"], role, task_id)
            return self._result(MOCK_CHAPTER_TEXT.get(chapter_id, MOCK_CHAPTER_TEXT["C01"]), role, task_id)

        if role == "supervise":
            if task_id.startswith("bible_review"):
                return self._result(
                    self._review(
                        "bible", verdict="pass", score=92, issues=[],
                        summary="圣经自洽：规则、人物、风格与三章大纲齐全。",
                    ),
                    role,
                    task_id,
                )
            if task_id.startswith("outline_review"):
                return self._result(
                    self._review(
                        "outline", verdict="pass", score=90, issues=[],
                        summary="三章目标、冲突、转折与钩子清楚。",
                    ),
                    role,
                    task_id,
                )
            if task_id.startswith("final_review"):
                return self._result(
                    self._review(
                        "final", verdict="pass", score=88, issues=[],
                        summary="三章结构完整，人物一致，留有余味与未解钩子。",
                    ),
                    role,
                    task_id,
                )
            if task_id.startswith("vn_script_review"):
                return self._result(
                    self._review(
                        "vn_script", verdict="pass", score=90, issues=[],
                        summary="视觉小说脚本通过：人物 ID、场景覆盖与资源引用一致。",
                    ),
                    role,
                    task_id,
                )
            if task_id.startswith("chapter_review"):
                parts = task_id.split(":")
                chapter_id = parts[1] if len(parts) > 1 else "C01"
                round_no = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
                key = f"{chapter_id}:{round_no}"
                self._review_rounds[key] = self._review_rounds.get(key, 0) + 1
                if chapter_id == "C02" and round_no == 1:
                    issue = {
                        "id": "ISS-001",
                        "severity": "major",
                        "category": "character",
                        "quote": "我失忆了，什么都不记得。",
                        "rule_id": "CH-001.speech",
                        "evidence": "沈砚人设克制、不轻易示弱；直接向刚认识的阿棠承认失忆，不符合其防备心与说话方式。",
                        "fix": "改为回避、沉默或用反问替代直接承认，保留信息差。",
                    }
                    return self._result(
                        self._review(
                            chapter_id, verdict="revise", score=74, issues=[issue],
                            summary="人物台词越界，需要定向重写这一句。",
                        ),
                        role,
                        task_id,
                    )
                scores = {"C01": 88, "C02": 89, "C03": 87}
                return self._result(
                    self._review(
                        chapter_id, verdict="pass", score=scores.get(chapter_id, 85), issues=[],
                        summary="本章目标、冲突与钩子成立，人物一致。",
                    ),
                    role,
                    task_id,
                )

        if role == "producer":
            return self._result(
                "（Mock 制作人）我看到了你的消息。当前项目已有成稿、质量报告、审查记录与上下文清单；"
                "P5 的对话仍以只读问答为主，修改指令会记录为决策。你可以问我：某章为什么被打回、"
                "质量分数怎么来的、下一步建议做什么。",
                role,
                task_id,
            )

        if role == "character":
            cid = task_id.split(":", 1)[1] if ":" in task_id else "character"
            return self._result(
                f"（Mock 人物 {cid}）雨声还在窗外，我先听听你要说什么。",
                role,
                task_id,
            )

        if role == "direct":
            scene_id = task_id.split(":", 1)[1] if ":" in task_id else "S01"
            return self._result(
                json.dumps(
                    {
                        "scene_id": scene_id,
                        "beats": ["人物先观察环境，再开口", "对方用一句反话试探"],
                        "dialogue": [
                            {"speaker": "CH-001", "line": "谁？", "action": "按剑", "subtext": "他其实站不稳"},
                            {"speaker": "CH-002", "line": "客官，雨大，先把刀放下。", "action": "擦杯", "subtext": "她知道那把刀是谁的"},
                        ],
                        "staging": {"location": "客栈大堂", "time": "三更", "lighting": "油灯"},
                        "character_memory_updates": [],
                    },
                    ensure_ascii=False,
                ),
                role,
                task_id,
            )

        if role in {"illustrate", "voice"}:
            return self._result('{"assets": [], "cast": []}', role, task_id)

        raise BackendError(f"MockBackend 未实现 role={role!r} task_id={task_id!r}")
