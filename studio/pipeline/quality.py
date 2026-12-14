"""质量报告：汇总审查、修复记录与章节统计。"""

from __future__ import annotations

from typing import Any

from studio.contracts import Bible, Review


def _issue_record(
    artifact_id: str,
    issue: Any,
    *,
    round_no: int,
    status: str = "open",
) -> dict[str, Any]:
    record = issue.to_dict()
    record.update(
        {
            "artifact_id": artifact_id,
            "round": round_no,
            "status": status,
        }
    )
    return record


def build_quality(
    *,
    project_id: str,
    title: str,
    bible: Bible,
    chapters: list[dict[str, Any]],
    reviews: list[dict[str, Any]],
    status: str,
    canon_updates: list[dict[str, Any]] | None = None,
    decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """reviews: [{"artifact_id","round","review": Review}]。"""
    issue_map: dict[tuple[str, str], dict[str, Any]] = {}
    review_records: list[dict[str, Any]] = []
    last_scores: dict[str, int] = {}

    for entry in reviews:
        artifact_id = str(entry["artifact_id"])
        round_no = int(entry.get("round", 1))
        review: Review = entry["review"]
        review_records.append(
            {
                "artifact_id": artifact_id,
                "round": round_no,
                "verdict": review.verdict,
                "score": review.score,
                "summary": review.summary,
            }
        )
        last_scores[artifact_id] = review.score
        for issue in review.issues:
            issue_map[(artifact_id, issue.id)] = _issue_record(
                artifact_id, issue, round_no=round_no, status="open"
            )
        if review.verdict == "pass":
            for key, record in issue_map.items():
                if key[0] == artifact_id and record["status"] == "open":
                    record["status"] = "fixed"

    issues = list(issue_map.values())
    open_blocking = [
        issue
        for issue in issues
        if issue["status"] == "open" and issue["severity"] in {"blocker", "major"}
    ]
    chapter_ids = {chapter["id"] for chapter in chapters}
    scores = [
        last_scores[key]
        for key in ["bible", "outline", *chapter_ids, "final"]
        if key in last_scores
    ]
    average = round(sum(scores) / len(scores)) if scores else 0
    verdict = "pass" if status == "done" and not open_blocking else "needs_user"
    fixed = [issue for issue in issues if issue["status"] == "fixed"]
    open_issues = [issue for issue in issues if issue["status"] == "open"]

    value = {
        "schema_version": 1,
        "project_id": project_id,
        "title": title,
        "verdict": verdict,
        "score": average,
        "chapters": chapters,
        "issues": issues,
        "reviews": review_records,
        "canon_updates": list(canon_updates or []),
        "decisions": list(decisions or []),
        "stats": {
            "chapters": len(chapters),
            "chars": sum(int(chapter.get("chars", 0)) for chapter in chapters),
            "fixed_issues": len(fixed),
            "open_issues": len(open_issues),
            "canon_updates": len(canon_updates or []),
            "decisions": len(decisions or []),
        },
        "summary": (
            f"{len(chapters)} 章完成；{len(fixed)} 个问题在复审中修复；"
            f"{len(open_issues)} 个问题未解决。"
        ),
    }
    return value


def render_quality_markdown(value: dict[str, Any]) -> str:
    lines = [
        f"# 质量报告 · {value.get('title', '')}",
        "",
        f"- 项目：`{value.get('project_id', '')}`",
        f"- 裁决：**{value.get('verdict', '')}**",
        f"- 平均分：{value.get('score', 0)}",
        f"- 统计：{value.get('stats', {}).get('chapters', 0)} 章 / "
        f"{value.get('stats', {}).get('chars', 0)} 字 / "
        f"修复 {value.get('stats', {}).get('fixed_issues', 0)} 项 / "
        f"未解决 {value.get('stats', {}).get('open_issues', 0)} 项",
    ]
    if value.get("pov_label"):
        lines.append(f"- 叙述人称：**{value.get('pov_label')}**（{value.get('pov', '')}）")
    lines.extend([
        "",
        "## 章节",
        "",
        "| 章节 | 标题 | 轮次 | 分数 | 字数 |",
        "|---|---|---:|---:|---:|",
    ])
    for chapter in value.get("chapters", []):
        lines.append(
            f"| {chapter.get('id', '')} | {chapter.get('title', '')} | "
            f"{chapter.get('rounds', 1)} | {chapter.get('score', '')} | "
            f"{chapter.get('chars', '')} |"
        )

    lines.extend(["", "## 问题", ""])
    issues = value.get("issues", [])
    if not issues:
        lines.append("无问题。")
    else:
        lines.append("| 状态 | 级别 | 章节 | 规则 | 问题 |")
        lines.append("|---|---|---|---|---|")
        for issue in issues:
            lines.append(
                f"| {issue.get('status', '')} | {issue.get('severity', '')} | "
                f"{issue.get('artifact_id', '')} | {issue.get('rule_id', '')} | "
                f"{str(issue.get('evidence', '')).replace('|', ' ')} |"
            )
    lines.extend(["", "## 设定变更", ""])
    canon_updates = value.get("canon_updates", [])
    if not canon_updates:
        lines.append("无。")
    else:
        lines.append("| 状态 | 类型 | 章节 | 内容 |")
        lines.append("|---|---|---|---|")
        for update in canon_updates:
            lines.append(
                f"| {update.get('status', '')} | {update.get('kind', '')} | "
                f"{update.get('chapter_id', '')} | "
                f"{str(update.get('statement', '')).replace('|', ' ')} |"
            )

    lines.extend(["", "## 澄清决策", ""])
    decisions = value.get("decisions", [])
    if not decisions:
        lines.append("无。")
    else:
        lines.append("| 问题 | 回答 | 来源 |")
        lines.append("|---|---|---|")
        for decision in decisions:
            lines.append(
                f"| {str(decision.get('question', '')).replace('|', ' ')} | "
                f"{str(decision.get('answer') or '').replace('|', ' ')} | "
                f"{decision.get('source', '')} |"
            )

    lines.extend(["", "## 审查记录", ""])
    for record in value.get("reviews", []):
        lines.append(
            f"- {record.get('artifact_id', '')} 第 {record.get('round', 1)} 轮："
            f"{record.get('verdict', '')}（{record.get('score', '')} 分）"
        )
    lines.append("")
    lines.append(f"> {value.get('summary', '')}")
    return "\n".join(lines) + "\n"
