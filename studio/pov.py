"""叙述人称与视角检测：续写契约、写作约束与确定性校验共用。"""

from __future__ import annotations

import re
from typing import Any

POV_LABELS = {
    "first": "第一人称",
    "second": "第二人称",
    "third": "第三人称",
}

_FIRST_RE = re.compile(r"我们|咱们|咱|我")
_THIRD_RE = re.compile(r"他们|她们|(?<!其)他|她")
_SECOND_RE = re.compile(r"你们|你")
_SENTENCE_RE = re.compile(r"[^。！？!?…\n]+[。！？!?…]?")
_SPEECH_VERB = r"(?:说道|问道|答道|说|道|问|答|喊|叫|笑|叹|低声|轻声|开口|回答)"
_FIRST_SPEECH_RE = re.compile(r"(?:我们|咱们|咱|我)" + _SPEECH_VERB)
_THIRD_SPEECH_RE = re.compile(r"(?:他们|她们|(?<!其)他|她)" + _SPEECH_VERB)
_SECOND_SPEECH_RE = re.compile(r"(?:你们|你)" + _SPEECH_VERB)


def pov_label(pov: str | None) -> str:
    return POV_LABELS.get(str(pov or "").strip(), "第三人称")


def strip_dialogue(text: str) -> str:
    """去掉引号内台词，只看叙述层；嵌套引号做有限次剥离。"""
    value = str(text or "")
    previous = None
    while previous != value:
        previous = value
        value = re.sub(r"[“「『][^”」』]*[”」』]", "", value)
        value = re.sub(r'"[^"\n]*"', "", value)
    return value


def pov_counts(text: str, *, narration_only: bool = True) -> dict[str, int]:
    value = strip_dialogue(text) if narration_only else str(text or "")
    return {
        "first": len(_FIRST_RE.findall(value)),
        "third": len(_THIRD_RE.findall(value)),
        "second": len(_SECOND_RE.findall(value)),
    }


def narrative_counts(text: str) -> dict[str, int]:
    """区分叙述句里的代词与「他说/我说」这类对话标签。"""
    counts = pov_counts(text, narration_only=True)
    counts["first_narrative"] = max(0, counts["first"] - len(_FIRST_SPEECH_RE.findall(strip_dialogue(text))))
    counts["third_narrative"] = max(0, counts["third"] - len(_THIRD_SPEECH_RE.findall(strip_dialogue(text))))
    counts["second_narrative"] = max(0, counts["second"] - len(_SECOND_SPEECH_RE.findall(strip_dialogue(text))))
    return counts


def detect_pov(text: str, *, narration_only: bool = True) -> dict[str, Any]:
    """返回叙述人称判断；第一人称信号比第三人称更容易被对话干扰，故先剥离引号。"""
    value = strip_dialogue(text) if narration_only else str(text or "")
    counts = narrative_counts(value)
    first = counts["first_narrative"]
    third = counts["third_narrative"]
    second = counts["second_narrative"]
    total = first + third + second
    if total == 0:
        return {"pov": "third", "confidence": "low", "counts": counts, "narration_chars": len(value)}
    if second >= 2 and second > first and second >= third:
        pov, confidence = "second", "high"
    elif second == 1 and first == 0 and third == 0:
        pov, confidence = "second", "medium"
    elif first == 0:
        pov, confidence = "third", "high" if third else "low"
    elif third == 0:
        pov, confidence = "first", "high" if first else "low"
    else:
        ratio = first / (first + third)
        opening = value[:160]
        opening_first = bool(re.match(r"^\s*(?:我|我们|咱们|咱)", opening))
        if first >= 2 and ratio >= 0.3:
            pov = "first"
            confidence = "high" if ratio >= 0.5 else "medium"
        elif first == 1 and third <= 1:
            pov, confidence = "first", "medium"
        elif first == 1 and opening_first:
            pov, confidence = "first", "medium"
        else:
            pov = "third"
            confidence = "high" if ratio < 0.2 else "medium"
    return {"pov": pov, "confidence": confidence, "counts": counts, "narration_chars": len(value)}


def _first_quote(text: str, pattern: re.Pattern[str]) -> str:
    for sentence in _SENTENCE_RE.findall(strip_dialogue(text)):
        if pattern.search(sentence):
            return sentence.strip()[:180]
    return strip_dialogue(text).strip()[:180]


def pov_mismatch(text: str, expected: str | None) -> dict[str, Any]:
    """判断续写文本是否明显偏离原文 POV。

    只抓高置信度的“换人称”：第一人称原文完全没有「我」且出现第三人称叙述，
    或第三人称原文大量用「我」当叙述者。短段落/纯动作段落不轻易判错。
    """
    expected = str(expected or "").strip()
    if expected not in POV_LABELS:
        return {"ok": True, "expected": expected, "detected": "", "counts": {}, "message": "", "quote": ""}
    narration = strip_dialogue(text)
    counts = narrative_counts(narration)
    detected = detect_pov(narration)["pov"]
    first = counts["first"]
    third = counts["third"]
    second = counts["second"]
    first_narrative = counts["first_narrative"]
    third_narrative = counts["third_narrative"]
    second_narrative = counts["second_narrative"]
    message = ""
    if expected == "first":
        if first_narrative == 0 and (
            third_narrative >= 2 or (len(narration) >= 600 and third_narrative >= 1)
        ):
            message = (
                "原文是第一人称，但续写叙述层没有使用「我」，出现了第三人称叙述，"
                "叙述人称被改写。"
            )
    elif expected == "third":
        if first_narrative >= 3 and first_narrative > third_narrative and detected == "first":
            message = (
                "原文是第三人称，但续写叙述层把「我」当成叙述者，"
                "叙述人称被改写。"
            )
    elif expected == "second":
        if second_narrative == 0 and (first_narrative >= 2 or third_narrative >= 3):
            message = "原文是第二人称，但续写叙述层没有使用「你」，叙述人称被改写。"
    if message:
        quote_pattern = _THIRD_RE if expected == "first" else _FIRST_RE
        quote = _first_quote(text, quote_pattern)
        fix = (
            f"改为{pov_label(expected)}叙述；对话内人物的自称/他称可以保留，"
            "但叙述者必须沿用原文人称，不得中途切换。"
        )
    else:
        quote = ""
        fix = ""
    return {
        "ok": not message,
        "expected": expected,
        "detected": detected,
        "counts": counts,
        "message": message,
        "quote": quote,
        "fix": fix,
    }


def pov_instruction(pov: str | None) -> str:
    value = str(pov or "").strip()
    if value == "first":
        return (
            "叙述人称硬约束：沿用原文的第一人称叙述，用「我/我们」讲述主角所见所想；"
            "不得改成第三人称叙述（不得用「他/她/人物名」作为叙述者视角）。"
            "对话中的他称与自称不算叙述视角。"
        )
    if value == "second":
        return (
            "叙述人称硬约束：沿用原文的第二人称叙述，用「你/你们」讲述；"
            "不得改成第一或第三人称叙述。对话中的自称/他称不算叙述视角。"
        )
    if value == "third":
        return (
            "叙述人称硬约束：沿用原文的第三人称叙述，用「他/她/他们」或人物名讲述；"
            "不得改成第一人称叙述（不得让叙述者用「我」讲述）。"
            "对话中的自称/他称不算叙述视角。"
        )
    return ""
