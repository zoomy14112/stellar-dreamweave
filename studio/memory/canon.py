"""设定变更审批：编剧提案 → 监督通过的章节 → 编排器写入圣经。

原则：正文里出现的新设定不能直接变成「已确定事实」；它必须作为
``world_updates`` 提案随章节提交，章节审查通过后才由这里落库。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from studio.contracts import Bible
from studio.ids import now_iso


@dataclass
class CanonUpdate:
    kind: str
    statement: str
    source: str = ""
    target: str = ""
    update_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any], *, source: str = "") -> "CanonUpdate":
        known = {"kind", "statement", "source", "target", "character_id", "id", "note"}
        return cls(
            kind=str(value.get("kind") or "fact").strip(),
            statement=str(value.get("statement") or value.get("note") or "").strip(),
            source=str(value.get("source") or source),
            target=str(value.get("target") or value.get("character_id") or ""),
            update_id=str(value.get("id") or ""),
            extra={key: val for key, val in value.items() if key not in known},
        )

    def to_dict(self, *, status: str, chapter_id: str, reason: str = "") -> dict[str, Any]:
        record = {
            "time": now_iso(),
            "chapter_id": chapter_id,
            "kind": self.kind,
            "statement": self.statement,
            "source": self.source,
            "target": self.target,
            "status": status,
        }
        if self.update_id:
            record["id"] = self.update_id
        if reason:
            record["reason"] = reason
        record.update(self.extra)
        return record


@dataclass
class CanonResult:
    applied: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)


def _next_id(prefix: str, existing: set[str]) -> str:
    index = 1
    while f"{prefix}-{index:03d}" in existing:
        index += 1
    return f"{prefix}-{index:03d}"


def apply_updates(
    bible: Bible,
    raw_updates: list[Any],
    *,
    chapter_id: str,
    project: Any,
) -> CanonResult:
    """只应在章节监督通过后调用；通过即视为批准，拒绝的也留痕。"""
    result = CanonResult()
    world = bible.world if isinstance(bible.world, dict) else {}
    bible.world = world
    world.setdefault("canon_facts", [])
    world.setdefault("canon_notes", [])
    world.setdefault("glossary", [])
    rules = world.setdefault("rules", [])
    existing_rules = {
        str(rule.get("id") or "") for rule in rules if isinstance(rule, dict)
    }
    existing_facts = {
        str(fact.get("statement") or "").strip()
        for fact in world.get("canon_facts", [])
        if isinstance(fact, dict)
    }

    for raw in raw_updates or []:
        if not isinstance(raw, Mapping):
            result.rejected.append(
                {"time": now_iso(), "chapter_id": chapter_id, "status": "rejected",
                 "reason": "world_update 不是对象", "raw": str(raw)}
            )
            continue
        update = CanonUpdate.from_dict(raw, source=chapter_id)
        if not update.statement:
            record = update.to_dict(status="rejected", chapter_id=chapter_id, reason="statement 为空")
            result.rejected.append(record)
            project.append_jsonl("bible/canon_updates.jsonl", record)
            continue

        kind = update.kind.lower()
        if kind == "fact":
            if update.statement in existing_facts:
                record = update.to_dict(status="rejected", chapter_id=chapter_id, reason="重复事实")
                result.rejected.append(record)
                project.append_jsonl("bible/canon_updates.jsonl", record)
                continue
            fact_id = update.update_id or _next_id("CF", {f.get("id", "") for f in world["canon_facts"]})
            world["canon_facts"].append(
                {"id": fact_id, "statement": update.statement, "source": update.source}
            )
            existing_facts.add(update.statement)
        elif kind == "rule":
            rule_id = update.update_id or _next_id("WB-RULE", existing_rules)
            if rule_id in existing_rules:
                record = update.to_dict(status="rejected", chapter_id=chapter_id, reason="规则 ID 冲突")
                result.rejected.append(record)
                project.append_jsonl("bible/canon_updates.jsonl", record)
                continue
            rules.append(
                {"id": rule_id, "statement": update.statement, "constraints": [], "source": update.source}
            )
            existing_rules.add(rule_id)
        elif kind == "glossary":
            term = str(update.extra.get("term") or update.statement)
            world["glossary"].append(
                {"term": term, "meaning": update.statement, "source": update.source}
            )
        elif kind == "character_note":
            character = next(
                (item for item in bible.characters if str(item.get("id")) == update.target),
                None,
            )
            if character is None:
                record = update.to_dict(
                    status="rejected", chapter_id=chapter_id,
                    reason=f"人物 {update.target or '?'} 不在圣经中",
                )
                result.rejected.append(record)
                project.append_jsonl("bible/canon_updates.jsonl", record)
                continue
            notes = character.setdefault("notes", [])
            if not isinstance(notes, list):
                notes = []
                character["notes"] = notes
            notes.append({"statement": update.statement, "source": update.source})
        else:
            world["canon_notes"].append(
                {"kind": update.kind, "statement": update.statement, "source": update.source}
            )

        record = update.to_dict(status="approved", chapter_id=chapter_id)
        result.applied.append(record)
        project.append_jsonl("bible/canon_updates.jsonl", record)

    if result.applied:
        project.save_bible(bible)
    return result
