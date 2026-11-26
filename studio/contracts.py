"""文本流水线的数据结构与解析。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass
class ChapterPlan:
    id: str
    title: str
    goal: str = ""
    conflict: str = ""
    turn: str = ""
    hook: str = ""
    summary: str = ""

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ChapterPlan":
        return cls(
            id=str(value.get("id") or ""),
            title=str(value.get("title") or ""),
            goal=str(value.get("goal") or ""),
            conflict=str(value.get("conflict") or ""),
            turn=str(value.get("turn") or ""),
            hook=str(value.get("hook") or ""),
            summary=str(value.get("summary") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "goal": self.goal,
            "conflict": self.conflict,
            "turn": self.turn,
            "hook": self.hook,
            "summary": self.summary,
        }


@dataclass
class Bible:
    title: str
    genre: list[str]
    world: dict[str, Any]
    characters: list[dict[str, Any]]
    style: dict[str, Any]
    outline: dict[str, Any]
    assumptions: list[str] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    research: list[dict[str, Any]] = field(default_factory=list)
    tone: str = ""

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Bible":
        return cls(
            title=str(value.get("title") or "未命名"),
            genre=[str(item) for item in value.get("genre", []) if str(item).strip()],
            world=dict(value.get("world") or {}),
            characters=[dict(item) for item in value.get("characters", []) if isinstance(item, Mapping)],
            style=dict(value.get("style") or {}),
            outline=dict(value.get("outline") or {}),
            assumptions=[str(item) for item in value.get("assumptions", [])],
            questions=[dict(item) for item in value.get("questions", []) if isinstance(item, Mapping)],
            research=[dict(item) for item in value.get("research", []) if isinstance(item, Mapping)],
            tone=str(value.get("tone") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "genre": self.genre,
            "tone": self.tone,
            "world": self.world,
            "characters": self.characters,
            "style": self.style,
            "outline": self.outline,
            "assumptions": self.assumptions,
            "questions": self.questions,
            "research": self.research,
        }

    @property
    def rules(self) -> list[dict[str, Any]]:
        rules = self.world.get("rules") if isinstance(self.world, dict) else None
        return [dict(rule) for rule in rules or [] if isinstance(rule, Mapping)]

    @property
    def characters_by_id(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for character in self.characters:
            identifier = str(character.get("id") or "")
            if identifier:
                result[identifier] = character
        return result

    def chapter_plans(self) -> list[ChapterPlan]:
        chapters = self.outline.get("chapters") if isinstance(self.outline, dict) else None
        return [
            ChapterPlan.from_dict(chapter)
            for chapter in chapters or []
            if isinstance(chapter, Mapping)
        ]


@dataclass
class Issue:
    id: str
    severity: str
    category: str
    quote: str
    rule_id: str
    evidence: str
    fix: str
    status: str = "open"

    @classmethod
    def from_dict(cls, value: Mapping[str, Any], index: int = 0) -> "Issue":
        return cls(
            id=str(value.get("id") or f"ISS-{index:03d}"),
            severity=str(value.get("severity") or "minor"),
            category=str(value.get("category") or "general"),
            quote=str(value.get("quote") or ""),
            rule_id=str(value.get("rule_id") or ""),
            evidence=str(value.get("evidence") or ""),
            fix=str(value.get("fix") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "severity": self.severity,
            "category": self.category,
            "quote": self.quote,
            "rule_id": self.rule_id,
            "evidence": self.evidence,
            "fix": self.fix,
            "status": self.status,
        }


@dataclass
class Review:
    artifact_id: str
    verdict: str
    score: int
    issues: list[Issue]
    summary: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any], *, artifact_id: str = "") -> "Review":
        issues = [
            Issue.from_dict(item, index + 1)
            for index, item in enumerate(value.get("issues", []) or [])
            if isinstance(item, Mapping)
        ]
        return cls(
            artifact_id=str(value.get("artifact_id") or artifact_id),
            verdict=str(value.get("verdict") or "revise"),
            score=int(value.get("score") or 0),
            issues=issues,
            summary=str(value.get("summary") or ""),
            sources=[dict(item) for item in value.get("sources", []) if isinstance(item, Mapping)],
        )

    @property
    def blocking(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity in {"blocker", "major"}]

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "verdict": self.verdict,
            "score": self.score,
            "issues": [issue.to_dict() for issue in self.issues],
            "summary": self.summary,
            "sources": self.sources,
        }


@dataclass
class ChapterDraft:
    text: str
    meta: dict[str, Any]
    raw: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "meta": self.meta}
