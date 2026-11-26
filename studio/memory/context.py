"""上下文块、预算裁剪与注入清单。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_CJK = re.compile(r"[㐀-䶿一-鿿]")
_NON_CJK = re.compile(r"[^㐀-䶿一-鿿\s]+")


def estimate_tokens(text: str) -> int:
    """粗略估算：CJK 约 1 字 1 token；其余按 4 字符 1 token。"""
    value = str(text or "")
    cjk = len(_CJK.findall(value))
    non_cjk_chars = sum(len(match) for match in _NON_CJK.findall(value))
    non_cjk_tokens = (non_cjk_chars + 3) // 4 if non_cjk_chars else 0
    return max(1, cjk + non_cjk_tokens)


@dataclass
class ContextBlock:
    id: str
    kind: str
    content: str
    priority: int = 2
    untrusted: bool = False
    tokens: int = field(init=False)

    def __post_init__(self) -> None:
        self.tokens = estimate_tokens(self.content)

    def to_manifest(self) -> dict[str, Any]:
        preview = re.sub(r"\s+", " ", str(self.content)).strip()[:240]
        return {
            "id": self.id,
            "kind": self.kind,
            "priority": self.priority,
            "untrusted": self.untrusted,
            "tokens": self.tokens,
            "chars": len(self.content),
            "preview": preview,
        }


@dataclass
class ContextPackage:
    blocks: list[ContextBlock]
    budget: int = 6000
    dropped: list[dict[str, Any]] = field(default_factory=list)

    def trim(self) -> "ContextPackage":
        """按优先级保留；core（priority<=1）放不下时截断，低优先级直接丢弃。"""
        remaining = max(1, int(self.budget))
        kept: list[ContextBlock] = []
        self.dropped = []
        for block in sorted(self.blocks, key=lambda item: (item.priority, item.id)):
            if block.tokens <= remaining:
                kept.append(block)
                remaining -= block.tokens
                continue
            if block.priority <= 1 and remaining > 20:
                # 以字符数逐步收缩，保证截断后的估算 token 不超过剩余预算。
                chars = max(10, remaining - 20)
                content = block.content[:chars] + "\n[上下文已截断]"
                truncated = ContextBlock(
                    id=block.id,
                    kind=block.kind,
                    content=content,
                    priority=block.priority,
                    untrusted=block.untrusted,
                )
                while truncated.tokens > remaining and chars > 10:
                    chars = max(10, chars - 10)
                    content = block.content[:chars] + "\n[上下文已截断]"
                    truncated = ContextBlock(
                        id=block.id,
                        kind=block.kind,
                        content=content,
                        priority=block.priority,
                        untrusted=block.untrusted,
                    )
                kept.append(truncated)
                remaining = 0
                continue
            self.dropped.append(
                {"id": block.id, "kind": block.kind, "tokens": block.tokens, "reason": "budget"}
            )
        self.blocks = kept
        return self

    def render(self) -> str:
        parts: list[str] = []
        for block in self.blocks:
            marker = ' untrusted="true"' if block.untrusted else ""
            parts.append(
                f'<block id="{block.id}" kind="{block.kind}"{marker}>\n'
                f"{block.content.strip()}\n"
                f"</block>"
            )
        return "\n\n".join(parts)

    def manifest(self) -> dict[str, Any]:
        total = sum(block.tokens for block in self.blocks)
        return {
            "blocks": [block.to_manifest() for block in self.blocks],
            "total_tokens": total,
            "budget": self.budget,
            "dropped": self.dropped,
        }


def build_package(blocks: list[ContextBlock], budget: int = 6000) -> ContextPackage:
    return ContextPackage(list(blocks), budget=budget).trim()
