"""预设风格：只影响提示词与默认参数，不替代用户的明确描述。"""

from __future__ import annotations

from typing import Any

STYLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "auto",
        "label": "自动匹配",
        "description": "由预处理根据题材与基调选择，不强行套用固定风格。",
        "diction": "",
        "imagery": [],
    },
    {
        "id": "ink-wuxia",
        "label": "水墨仙侠",
        "description": "冷峻、克制、留白，适合雨夜、旧剑、山寺。",
        "diction": "文白夹杂，少形容词堆叠",
        "imagery": ["雨", "旧灯", "铁器", "山水"],
    },
    {
        "id": "urban-mystery",
        "label": "都市悬疑",
        "description": "短句、冷幽默、信息差；避免解释性旁白。",
        "diction": "口语化，克制",
        "imagery": ["霓虹", "监控", "雨棚", "旧照片"],
    },
    {
        "id": "warm-healing",
        "label": "温柔治愈",
        "description": "日常细节、感官描写、轻微幽默。",
        "diction": "朴素、具体",
        "imagery": ["厨房", "灯光", "猫", "旧毛衣"],
    },
    {
        "id": "space-opera",
        "label": "太空歌剧",
        "description": "宏大尺度与个人命运并置，避免伪科学解释。",
        "diction": "冷静、精确",
        "imagery": ["星图", "引擎", "真空", "信标"],
    },
    {
        "id": "gothic",
        "label": "哥特奇谭",
        "description": "阴郁、感官、不可靠叙述；恐怖来自未知。",
        "diction": "长句与短句交替",
        "imagery": ["钟声", "雾", "蜡烛", "旧宅"],
    },
]


def style_choices() -> list[dict[str, Any]]:
    return [dict(item) for item in STYLE_PRESETS]


def style_by_id(style_id: str) -> dict[str, Any] | None:
    value = str(style_id or "").strip()
    for item in STYLE_PRESETS:
        if item["id"] == value or item["label"] == value:
            return dict(item)
    return None
