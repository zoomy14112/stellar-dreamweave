"""不依赖模型的确定性检查：先抓格式、长度、ID 与明显的自相矛盾。"""

from __future__ import annotations

from typing import Any

from studio.contracts import Bible, Issue, Review

MIN_CHAPTER_CHARS = 150
MAX_CHAPTER_CHARS = 30000
_META_PHRASES = ("作为AI", "作为 AI", "以下是", "希望你喜欢", "字数：", "本章完")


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
    for character in bible.characters:
        character_id = str(character.get("id") or "")
        if not character_id:
            add("character", "存在没有 ID 的人物", "为每个人物分配 CH-### ID")
        elif character_id in character_ids:
            add("character", f"人物 ID 重复：{character_id}", "保证人物 ID 唯一")
        character_ids.add(character_id)
        if not str(character.get("name") or "").strip():
            add("character", f"人物 {character_id or '?'} 没有名字", "补人物名")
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
