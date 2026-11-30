"""主动澄清：问题归一化、轮次隔离、默认答案、用户回答与决策留痕。"""

from __future__ import annotations

import hashlib
import json
import re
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


def _normalized_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def question_key(question: ClarificationQuestion | Mapping[str, Any]) -> str:
    """按问题内容生成稳定键：与 q1/q2 这类位置 ID 无关。

    上一轮回答只能绑定到内容相同的问题上，避免新一轮重新生成 q1 时
    被上一轮 q1 的答案顶替。
    """
    if isinstance(question, ClarificationQuestion):
        text = question.question
        options = question.options
    else:
        text = str(question.get("question") or "")
        raw_options = question.get("options") or []
        if isinstance(raw_options, str):
            raw_options = [raw_options]
        options = [str(item) for item in raw_options]
    payload = json.dumps(
        {
            "question": _normalized_text(text),
            "options": sorted(_normalized_text(item) for item in options),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def questions_fingerprint(questions: list[ClarificationQuestion]) -> str:
    """整组问题的指纹，用于判断是否仍属于同一轮澄清。

    问题顺序变化不视为新一轮；内容或选项变化才视为新一轮。
    """
    keys = sorted(question_key(question) for question in questions)
    return hashlib.sha256("\n".join(keys).encode("utf-8")).hexdigest()[:16]


def _round_number(value: Any) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def load_clarification(project: Any) -> dict[str, Any]:
    value = project.read_json("state/clarification.json", {})
    return value if isinstance(value, dict) else {}


def build_submission(
    clarification: Mapping[str, Any] | None,
    answers: Mapping[str, str] | None,
) -> dict[str, Any]:
    """把用户这次提交的回答绑定到当时的准确问题上。

    同一轮里已经由用户确认的回答会保留，避免只提交新问题时把旧问题
    重新打回待回答；未知问题 ID 的回答直接丢弃。
    """
    value = clarification if isinstance(clarification, Mapping) else {}
    questions = [dict(item) for item in value.get("questions") or [] if isinstance(item, Mapping)]
    decisions = {
        str(item.get("question_id")): dict(item)
        for item in value.get("decisions") or []
        if isinstance(item, Mapping)
    }
    provided = {
        str(key): str(answer).strip()
        for key, answer in (answers or {}).items()
        if str(answer).strip()
    }
    merged: dict[str, str] = {}
    for question in questions:
        question_id = str(question.get("id") or "")
        if not question_id:
            continue
        answer = provided.get(question_id, "")
        if not answer:
            decision = decisions.get(question_id) or {}
            if decision.get("status") == "resolved" and decision.get("source") == "user":
                answer = str(decision.get("answer") or "").strip()
        if answer:
            merged[question_id] = answer
    return {
        "round": _round_number(value.get("round")),
        "fingerprint": str(value.get("fingerprint") or ""),
        "questions": questions,
        "answers": merged,
    }


def archive_clarification(project: Any, current: Mapping[str, Any] | None = None) -> None:
    """把当前轮次移入历史并清空 `state/clarification.json`。

    新问题出现时归档旧轮次；新一轮不会再继承已被归档轮次的答案。
    """
    value = current if isinstance(current, Mapping) else load_clarification(project)
    if not isinstance(value, Mapping):
        return
    path = project.path("state/clarification.json")
    if value.get("questions"):
        history = project.read_json(
            "state/clarification_history.json", {"schema_version": 1, "rounds": []}
        )
        if not isinstance(history, dict):
            history = {"schema_version": 1, "rounds": []}
        rounds = history.get("rounds")
        if not isinstance(rounds, list):
            rounds = []
        rounds.append({**dict(value), "archived_at": now_iso()})
        history["schema_version"] = 1
        history["rounds"] = rounds[-20:]
        project.write_json("state/clarification_history.json", history)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def prior_clarifications(
    project: Any,
    submission: Mapping[str, Any] | None = None,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """收集此前已经回答的问题，供预处理沿用，避免重复提问。

    这些记录只作为上下文和假设，不会被当成新一轮问题的答案。
    """
    records: list[dict[str, Any]] = []
    for decision in project.load_decisions():
        kind = decision.get("kind")
        if kind == "clarification":
            if decision.get("status") != "resolved":
                continue
            question = _normalized_text(decision.get("question"))
            answer = _normalized_text(decision.get("answer"))
            if question and answer:
                records.append(
                    {
                        "question": question,
                        "answer": answer,
                        "source": str(decision.get("source") or ""),
                        "round": decision.get("round"),
                    }
                )
        elif kind == "clarification_submitted":
            questions = decision.get("questions") or []
            answers = decision.get("answers") or {}
            if not isinstance(questions, list) or not isinstance(answers, Mapping):
                continue
            for question in questions:
                if not isinstance(question, Mapping):
                    continue
                question_id = str(question.get("id") or "")
                answer = _normalized_text(answers.get(question_id))
                if question_id and answer:
                    records.append(
                        {
                            "question": _normalized_text(question.get("question")),
                            "answer": answer,
                            "source": "user",
                            "round": decision.get("round"),
                        }
                    )
    if isinstance(submission, Mapping):
        questions = {
            str(item.get("id")): item
            for item in submission.get("questions") or []
            if isinstance(item, Mapping)
        }
        for question_id, answer in (submission.get("answers") or {}).items():
            question = questions.get(str(question_id))
            if not question or not str(answer).strip():
                continue
            records.append(
                {
                    "question": _normalized_text(question.get("question")),
                    "answer": _normalized_text(answer),
                    "source": "user",
                    "round": submission.get("round"),
                }
            )

    # 同一问题只保留最新一条；用户明确回答优先于默认答案。
    merged: dict[str, dict[str, Any]] = {}
    for record in records:
        question = _normalized_text(record.get("question"))
        answer = _normalized_text(record.get("answer"))
        if not question or not answer:
            continue
        key = question_key({"question": question, "options": []})
        existing = merged.get(key)
        if existing is None:
            merged[key] = {**record, "question": question, "answer": answer}
        elif record.get("source") == "user" and existing.get("source") != "user":
            merged[key] = {**record, "question": question, "answer": answer}
        elif record.get("source") == existing.get("source"):
            merged[key] = {**record, "question": question, "answer": answer}
    return list(merged.values())[-max(1, int(limit)) :]


def resolve_questions(
    questions: list[ClarificationQuestion],
    answers: Mapping[str, str] | None = None,
    *,
    assume_defaults: bool = True,
    answer_scope: list[ClarificationQuestion | Mapping[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[ClarificationQuestion]]:
    """返回 (决策列表, 仍待回答的问题)。

    默认答案不是用户回答，要标明来源。传入 `answer_scope` 时，回答只按
    问题内容绑定到该作用域内的问题；新一轮的 q1 即使与上一轮同名，只要
    内容不同就不会继承旧答案。
    """
    provided = {str(key): str(value).strip() for key, value in (answers or {}).items() if str(value).strip()}
    scoped_answers: dict[str, str] | None = None
    if answer_scope is not None:
        scoped_answers = {}
        for item in answer_scope:
            scoped = (
                item
                if isinstance(item, ClarificationQuestion)
                else ClarificationQuestion.from_dict(item)
            )
            answer = provided.get(scoped.id, "") or provided.get(question_key(scoped), "")
            if answer:
                scoped_answers.setdefault(question_key(scoped), answer)

    decisions: list[dict[str, Any]] = []
    pending: list[ClarificationQuestion] = []

    for question in questions:
        if scoped_answers is not None:
            answer = scoped_answers.get(question_key(question), "")
        else:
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
    round_no: int = 1,
    fingerprint: str = "",
) -> None:
    project.write_json(
        "state/clarification.json",
        {
            "schema_version": 2,
            "round": _round_number(round_no),
            "fingerprint": fingerprint or questions_fingerprint(questions),
            "status": status,
            "questions": [question.to_dict() for question in questions],
            "decisions": decisions,
            "updated_at": now_iso(),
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
