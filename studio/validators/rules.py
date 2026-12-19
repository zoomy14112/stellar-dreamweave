"""不依赖模型的确定性检查：先抓格式、长度、ID 与明显的自相矛盾。"""

from __future__ import annotations

from typing import Any

from studio.contracts import Bible, Issue, Review
from studio.pov import pov_label, pov_mismatch

MIN_CHAPTER_CHARS = 150
MAX_CHAPTER_CHARS = 30000
_META_PHRASES = ("作为AI", "作为 AI", "以下是", "希望你喜欢", "字数：", "本章完")
_INVALID_NAMES = {
    "他", "她", "它", "我", "你", "他们", "她们", "我们", "你们", "有人", "众人",
    "声音", "门外", "掌柜", "男人", "女人", "少年", "少女", "老人", "对方",
    "高考", "时候", "应该", "高中", "任何", "和你", "现在", "什么", "没有",
    "自己", "知道", "一个", "可能", "感受", "这一", "也不", "继续", "我的",
    "一点", "自由", "喜欢", "不是", "也有", "还是", "已经", "因为", "所以",
    "如果", "但是", "然后", "而且", "虽然", "可以", "这个", "那个", "这样",
    "那样", "只是", "就是", "其实", "真的", "开始", "看到", "看着", "说出",
    "回答", "问道", "说道", "笑道", "低声", "轻声", "走出", "走进", "站在",
    "坐下", "起来", "过去", "回来", "东西", "时间", "地方", "事情", "世界",
    "生活", "学校", "父母", "老师", "同学", "朋友", "孩子", "眼睛", "心里", "手中",
}
_NAME_VERB_SUFFIXES = ("说道", "问道", "答道", "低声", "轻声", "笑道", "说", "道", "问", "答", "喊", "叫", "笑", "叹")
_APPEARANCE_PLACEHOLDERS = {"原文未描写", "未描写", "未知", "未提及", "无", "不详", "未说明"}


def _issue(index: int, category: str, evidence: str, fix: str, *, severity: str = "major") -> Issue:
    return Issue(
        id=f"LOCAL-{index:03d}",
        severity=severity,
        category=category,
        quote="",
        rule_id=f"LOCAL.{category}",
        evidence=evidence,
        fix=fix,
    )


def validate_bible(bible: Bible) -> list[Issue]:
    issues: list[Issue] = []
    counter = 0

    def add(category: str, evidence: str, fix: str, severity: str = "major") -> None:
        nonlocal counter
        counter += 1
        issues.append(_issue(counter, category, evidence, fix, severity=severity))

    if not bible.title.strip():
        add("format", "作品名为空", "补一个可读的作品名")
    if not bible.genre:
        add("format", "没有题材标签", "至少给出一个题材")
    if not bible.rules:
        add("world", "世界观没有任何规则", "补 1–3 条可执行的世界规则")
    rule_ids: set[str] = set()
    for rule in bible.rules:
        rule_id = str(rule.get("id") or "")
        if not rule_id:
            add("world", "存在没有 ID 的世界规则", "为每条规则分配 WB-RULE-### ID")
        elif rule_id in rule_ids:
            add("world", f"世界规则 ID 重复：{rule_id}", "保证规则 ID 唯一")
        rule_ids.add(rule_id)

    if len(bible.characters) < 2:
        add("character", "关键人物少于 2 个", "至少补一个对手或关系人")
    character_ids: set[str] = set()
    character_names: set[str] = set()
    for character in bible.characters:
        character_id = str(character.get("id") or "")
        if not character_id:
            add("character", "存在没有 ID 的人物", "为每个人物分配 CH-### ID")
        elif character_id in character_ids:
            add("character", f"人物 ID 重复：{character_id}", "保证人物 ID 唯一")
        character_ids.add(character_id)
        name = str(character.get("name") or "").strip()
        if not name:
            add("character", f"人物 {character_id or '?'} 没有名字", "补人物名")
        elif name in _INVALID_NAMES or name.endswith(_NAME_VERB_SUFFIXES) or len(name) < 2:
            add(
                "character",
                f"人物名不像真实人名：{name!r}",
                "把代词/称谓/动作词从 name 移除；同一人物的别名合并到 aliases",
            )
        elif name in character_names:
            add(
                "character",
                f"人物名重复：{name}",
                "同一人物保留一个 ID，把其他称呼放进 aliases",
            )
        character_names.add(name)
        appearance = character.get("appearance")
        appearance_gender = (
            str(appearance.get("gender") or "").strip()
            if isinstance(appearance, dict)
            else ""
        )
        gender = str(character.get("gender") or appearance_gender).strip()
        if not gender:
            add(
                "character",
                f"人物 {name or character_id or '?'} 缺少性别",
                "在人物卡 gender 填「男」「女」「其他」或「未明确」；优先依据原文称谓、代词与关系推断",
            )
        visible = (
            [
                str(value).strip()
                for key, value in appearance.items()
                if key != "gender"
                and str(value).strip() and str(value).strip() not in _APPEARANCE_PLACEHOLDERS
            ]
            if isinstance(appearance, dict)
            else []
        )
        if not visible:
            add(
                "character",
                f"人物 {name or character_id or '?'} 缺少可见外观特征或仍是占位描述",
                "补 appearance.hair / eyes / outfit / build 等具体特征；原文未写时给出可复用的具体设计",
            )
        if not isinstance(character.get("personality"), dict):
            add("character", f"人物 {character_id or '?'} 缺少人格卡", "补 personality 对象")
        if not isinstance(character.get("speech"), dict):
            add("character", f"人物 {character_id or '?'} 缺少说话方式", "补 speech 对象")

    style = bible.style
    for key in ("id", "label", "diction", "rhythm"):
        if not str(style.get(key) or "").strip():
            add("style", f"风格卡缺少 {key}", f"补 style.{key}")

    chapters = bible.chapter_plans()
    if not chapters:
        add("outline", "没有分章大纲", "给出 1–12 章大纲")
    if len(chapters) > 12:
        add("outline", "章节数超过 12", "短篇/中篇先收敛到 12 章以内")
    chapter_ids: set[str] = set()
    for chapter in chapters:
        if not chapter.id:
            add("outline", "存在没有 ID 的章节", "为每章分配 C## ID")
        elif chapter.id in chapter_ids:
            add("outline", f"章节 ID 重复：{chapter.id}", "保证章节 ID 唯一")
        chapter_ids.add(chapter.id)
        if not chapter.title.strip():
            add("outline", f"章节 {chapter.id or '?'} 没有标题", "补章节标题")
        if not chapter.goal.strip():
            add("outline", f"章节 {chapter.id or '?'} 没有目标", "补本章目标")

    return issues


def validate_chapter_text(
    text: str,
    meta: dict[str, Any],
    bible: Bible,
    *,
    chapter_id: str = "",
    pov: str | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    counter = 0

    def add(category: str, evidence: str, fix: str, severity: str = "major") -> None:
        nonlocal counter
        counter += 1
        issues.append(_issue(counter, category, evidence, fix, severity=severity))

    value = str(text or "").strip()
    if len(value) < MIN_CHAPTER_CHARS:
        add("length", f"正文只有 {len(value)} 字，低于最低 {MIN_CHAPTER_CHARS} 字", "扩写场景或补足情节")
    if len(value) > MAX_CHAPTER_CHARS:
        add("length", f"正文 {len(value)} 字，超过单章上限 {MAX_CHAPTER_CHARS}", "拆章或压缩")

    for phrase in _META_PHRASES:
        if phrase in value:
            add("meta", f"正文出现元叙述/助手口吻：{phrase}", "删除元叙述，回到故事内叙述", severity="minor")

    for key in ("world_updates", "continuity_notes", "open_threads"):
        if key not in meta:
            add("format", f"元信息块缺少 {key}", f"补 {key} 数组")
        elif not isinstance(meta[key], list):
            add("format", f"元信息块 {key} 不是数组", f"把 {key} 改为数组")

    summary = str(meta.get("summary") or "").strip()
    if not summary:
        add("format", "元信息块缺少 summary", "补一句话摘要", severity="minor")

    known_names = {
        str(character.get("name") or "").strip()
        for character in bible.characters
        if str(character.get("name") or "").strip()
    }
    if known_names and not any(name in value for name in known_names):
        add("character", "本章没有出现任何已知人物名", "确认是否漏写主角/关键人物", severity="minor")

    if pov:
        problem = pov_mismatch(value, pov)
        if not problem.get("ok"):
            add(
                "pov",
                str(problem.get("message") or "叙述人称与原文不一致"),
                str(problem.get("fix") or f"改为{pov_label(pov)}叙述"),
                severity="blocker",
            )

    return issues


def validate_review(review: Review, *, artifact_id: str = "") -> list[Issue]:
    issues: list[Issue] = []
    counter = 0

    def add(category: str, evidence: str, fix: str, severity: str = "minor") -> None:
        nonlocal counter
        counter += 1
        issues.append(_issue(counter, category, evidence, fix, severity=severity))

    if review.verdict not in {"pass", "revise", "reject"}:
        add("review", f"未知裁决：{review.verdict}", "改为 pass/revise/reject", severity="blocker")
    if not 0 <= review.score <= 100:
        add("review", f"分数越界：{review.score}", "改为 0–100")
    if review.verdict in {"revise", "reject"} and not review.issues:
        add("review", "打回但没有问题清单", "至少给出一条可执行问题", severity="major")
    if review.verdict == "pass" and review.blocking:
        add("review", "判 pass 但仍有 blocker/major", "改为 revise 或降级问题")
    for issue in review.issues:
        if not issue.quote.strip():
            add("review", f"问题 {issue.id} 缺少原文引用", "补 quote")
        if not issue.rule_id.strip():
            add("review", f"问题 {issue.id} 缺少规则 ID", "补 rule_id")
        if issue.severity == "blocker" and not issue.evidence.strip():
            add("review", f"blocker {issue.id} 没有证据", "补 evidence 或降级")
    if review.artifact_id and artifact_id and review.artifact_id != artifact_id:
        add("review", f"artifact_id 不匹配：{review.artifact_id} != {artifact_id}", "修正 artifact_id", severity="minor")
    return issues


def is_blocking(issues: list[Issue]) -> bool:
    return any(issue.severity in {"blocker", "major"} for issue in issues)
