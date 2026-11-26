from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from studio.agents.base import AgentError, SubAgent
from studio.llm.backend import ScriptedBackend
from studio.skills_loader import load_skill
from studio.tools.registry import ToolRegistry, ToolSpec

SKILL_MD = """---
name: demo
description: 测试用角色
role: 测试
version: "1.0"
triggers: [test]
tools: [search.web]
temperature: 0.2
max_tokens: 100
schema: schema.json
---

# Demo Skill

只输出 JSON。
"""

SCHEMA = {
    "type": "object",
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def make_skill(root: Path, *, tools: str = "[search.web]"):
    skill_dir = root / "demo"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        SKILL_MD.replace("[search.web]", tools),
        encoding="utf-8",
    )
    (skill_dir / "schema.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
    return load_skill(skill_dir)


def tool_action(name: str = "search.web") -> str:
    return json.dumps(
        {"action": "tool", "tool": name, "args": {"query": "测试"}},
        ensure_ascii=False,
    )


def final_action(answer: str = "done") -> str:
    return json.dumps(
        {"action": "final", "output": {"answer": answer}},
        ensure_ascii=False,
    )


class ToolLoopTests(unittest.TestCase):
    def test_tool_then_final(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            registry = ToolRegistry()
            registry.register(
                ToolSpec("search.web", "fake search", lambda args: {"results": [{"title": "T"}]})
            )
            backend = ScriptedBackend([tool_action(), final_action("ok")])
            agent = SubAgent(skill, backend, tools=registry, max_tool_steps=2)
            result = agent.run("写点东西", task_id="demo", output_mode="json")
            self.assertEqual(result.output["answer"], "ok")
            self.assertEqual(len(result.tool_trace), 1)
            self.assertEqual(result.tool_trace[0]["status"], "ok")
            self.assertEqual(len(backend.calls), 2)
            self.assertIn("search.web", backend.calls[0]["system"])

    def test_tool_not_allowed_is_observation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            registry = ToolRegistry()
            registry.register(
                ToolSpec("other.tool", "not allowed", lambda args: {"ok": True})
            )
            backend = ScriptedBackend([tool_action("other.tool"), final_action("ok")])
            agent = SubAgent(skill, backend, tools=registry, max_tool_steps=2)
            result = agent.run("写点东西", task_id="demo", output_mode="json")
            self.assertEqual(result.output["answer"], "ok")
            self.assertEqual(result.tool_trace[0]["status"], "error")
            self.assertIn("TOOL_NOT_ALLOWED", result.tool_trace[0]["result"])

    def test_schema_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp), tools="[]")
            backend = ScriptedBackend(['{"wrong": 1}', final_action("ok")])
            agent = SubAgent(skill, backend, max_tool_steps=0)
            result = agent.run("写点东西", task_id="demo", output_mode="json")
            self.assertEqual(result.output["answer"], "ok")
            self.assertEqual(len(backend.calls), 2)

    def test_tool_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            registry = ToolRegistry()
            registry.register(
                ToolSpec("search.web", "fake search", lambda args: {"ok": True})
            )
            backend = ScriptedBackend([tool_action() for _ in range(4)])
            agent = SubAgent(skill, backend, tools=registry, max_tool_steps=1)
            with self.assertRaises(AgentError) as ctx:
                agent.run("写点东西", task_id="demo", output_mode="json")
            self.assertEqual(ctx.exception.code, "TOOL_LIMIT")

    def test_format_retry_then_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp), tools="[]")
            backend = ScriptedBackend(["不是 JSON", "还不是 JSON", "仍然不是 JSON"])
            agent = SubAgent(skill, backend, max_tool_steps=0)
            with self.assertRaises(AgentError) as ctx:
                agent.run("写点东西", task_id="demo", output_mode="json")
            self.assertEqual(ctx.exception.code, "BAD_FORMAT")


if __name__ == "__main__":
    unittest.main()
