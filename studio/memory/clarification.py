"""主动澄清：问题归一化、默认答案、用户回答与决策留痕。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from studio.ids import now_iso


@dataclass
class ClarificationQuestion:
    id: str
    question: str
    options: list[str] = field(default_factory=list)
    default: str = ""
    impact: str = ""

    @classmethod
    def from_dict(cls, value: Mapping[str, Any], index: int = 1) -> "ClarificationQuestion":
        options = value.get("options") or []
        if isinstance(options, str):
            options = [options]
        return cls(
            id=str(value.get("id") or f"q{index}"),
            question=str(value.get("question") or "").strip(),
            options=[str(item) for item in options if str(item).strip()],
            default=str(value.get("default") or "").strip(),
            impact=str(value.get("impact") or "").strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "options": self.options,
            "default": self.default,
            "impact": self.impact,
        }


def normalize_questions(raw: list[Any]) -> list[ClarificationQuestion]:
    questions: list[ClarificationQuestion] = []
    seen: set[str] = set()
    for index, item in enumerate(raw or [], 1):
        if not isinstance(item, Mapping):
            continue
        question = ClarificationQuestion.from_dict(item, index)
        if not question.question:
            continue
        if question.id in seen:
            question.id = f"{question.id}_{index}"
        seen.add(question.id)
        questions.append(question)
    return questions


def resolve_questions(
    questions: list[ClarificationQuestion],
    answers: Mapping[str, str] | None = None,
    *,
    assume_defaults: bool = True,
) -> tuple[list[dict[str, Any]], list[ClarificationQuestion]]:
    """返回 (决策列表, 仍待回答的问题)。默认答案不是用户回答，要标明来源。"""
    provided = {str(key): str(value).strip() for key, value in (answers or {}).items() if str(value).strip()}
    decisions: list[dict[str, Any]] = []
    pending: list[ClarificationQuestion] = []

    for question in questions:
        answer = provided.get(question.id, "")
        source = "user" if answer else ""
        if not answer and assume_defaults and question.default:
            answer = question.default
            source = "default"
        status = "resolved" if answer else "pending"
        if not answer:
            pending.append(question)
        decisions.append(
            {
                "time": now_iso(),
                "question_id": question.id,
                "question": question.question,
                "answer": answer or None,
                "source": source or "pending",
                "impact": question.impact,
                "status": status,
            }
        )
    return decisions, pending


def write_clarification(
    project: Any,
    questions: list[ClarificationQuestion],
    decisions: list[dict[str, Any]],
    *,
    status: str,
) -> None:
    project.write_json(
        "state/clarification.json",
        {
            "schema_version": 1,
            "status": status,
            "questions": [question.to_dict() for question in questions],
            "decisions": decisions,
        },
    )


def record_decisions(project: Any, decisions: list[dict[str, Any]]) -> None:
    for decision in decisions:
        if hasattr(project, "record_decision"):
            project.record_decision(
                "clarification",
                {
                    "question_id": decision.get("question_id"),
                    "question": decision.get("question"),
                    "answer": decision.get("answer"),
                    "source": decision.get("source"),
                    "impact": decision.get("impact"),
                    "status": decision.get("status"),
                },
            )
