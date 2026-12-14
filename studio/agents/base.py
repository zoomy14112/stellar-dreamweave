"""角色 SubAgent 运行时：上下文包、工具循环、schema 校验与日志。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from studio.agents.prompts import (
    PromptFormatError,
    build_system_prompt,
    build_user_prompt,
    parse_prose_meta,
    tool_result_block,
    try_extract_json,
)
from studio.ids import new_run_id
from studio.logging import AgentLogger, text_hash
from studio.memory.context import ContextBlock, ContextPackage, build_package
from studio.schema import validate_schema
from studio.skills_loader import Skill
from studio.tools.registry import ToolError, ToolRegistry


def describe_exception(exc: BaseException) -> str:
    """把角色修订/模型调用异常压缩成可排障的一句话。"""
    kind = type(exc).__name__
    code = str(getattr(exc, "code", "") or "").strip()
    status = getattr(exc, "status", None)
    message = str(exc).strip() or "空响应"
    meta = [kind]
    if code:
        meta.append(code)
    if status:
        meta.append(f"HTTP {status}")
    return f"{' / '.join(meta)}：{message}"[:500]


class AgentError(RuntimeError):
    def __init__(
        self,
        role: str,
        code: str,
        message: str,
        *,
        task_id: str = "",
        errors: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.role = role
        self.code = code
        self.message = message
        self.task_id = task_id
        self.errors = errors or []


@dataclass
class AgentResult:
    role: str
    task_id: str
    run_id: str
    output: Any
    text: str
    temperature: float
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    context_manifest: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    raw: str = ""


def _short(value: Any, limit: int = 500) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text[:limit]


class SubAgent:
    def __init__(
        self,
        skill: Skill,
        backend: Any,
        *,
        tools: ToolRegistry | None = None,
        logger: AgentLogger | None = None,
        project: Any = None,
        max_tool_steps: int = 3,
        context_budget: int = 6000,
    ) -> None:
        self.skill = skill
        self.backend = backend
        self.tools = tools
        self.logger = logger
        self.project = project
        self.max_tool_steps = max(0, int(max_tool_steps))
        self.context_budget = max(500, int(context_budget))
        self.last_result: AgentResult | None = None

    def _log(self, event: dict[str, Any]) -> None:
        if self.logger is not None:
            self.logger.log(event)

    def _cost(self) -> None:
        if self.project is not None and hasattr(self.project, "add_cost"):
            self.project.add_cost("text_calls", 1)

    def run(
        self,
        task: str,
        *,
        context_blocks: Sequence[ContextBlock] | None = None,
        task_id: str = "",
        output_mode: str = "json",
        system_extra: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        budget: int | None = None,
        schema_override: Mapping[str, Any] | None = None,
        thinking: str | None = None,
    ) -> AgentResult:
        if output_mode not in {"json", "prose_meta"}:
            raise ValueError("output_mode 只能是 json 或 prose_meta")
        output_schema = schema_override if schema_override is not None else self.skill.schema

        run_id = new_run_id(self.skill.name)
        package: ContextPackage = build_package(
            list(context_blocks or []),
            budget=budget or self.context_budget,
        )
        manifest = package.manifest()
        if self.project is not None and hasattr(self.project, "save_context_manifest"):
            self.project.save_context_manifest(run_id, manifest)

        tool_specs = (
            self.tools.specs_for_prompt(self.skill.tools) if self.tools is not None else []
        )
        system = build_system_prompt(
            self.skill,
            output_mode=output_mode,
            tools=tool_specs,
            max_tool_steps=self.max_tool_steps,
            schema_override=schema_override,
        )
        if system_extra.strip():
            system += "\n\n" + system_extra.strip()

        messages: list[dict[str, Any]] = [
            {"role": "user", "content": build_user_prompt(task, package.render())}
        ]
        effective_temperature = (
            float(temperature) if temperature is not None else float(self.skill.temperature)
        )
        effective_max_tokens = int(max_tokens or self.skill.max_tokens)
        tool_trace: list[dict[str, Any]] = []
        warnings: list[str] = []
        total_input = total_output = total_latency = 0
        tool_steps = 0
        format_retries = 0
        max_calls = self.max_tool_steps + 3
        call_count = 0

        while True:
            if call_count >= max_calls:
                raise AgentError(
                    self.skill.name,
                    "CALL_LIMIT",
                    "模型调用次数超过上限",
                    task_id=task_id,
                )
            call_count += 1
            call_kwargs = {
                "role": self.skill.name,
                "task_id": task_id,
                "messages": messages,
                "system": system,
                "temperature": effective_temperature,
                "max_tokens": effective_max_tokens,
            }
            if thinking is not None:
                call_kwargs["thinking"] = thinking
            result = self.backend.complete(**call_kwargs)
            self._cost()
            total_input += int(result.input_tokens or 0)
            total_output += int(result.output_tokens or 0)
            total_latency += int(result.latency_ms or 0)
            warnings.extend(result.warnings or ())
            raw = str(result.text or "").strip()
            self._log(
                {
                    "event": "model_call",
                    "run_id": run_id,
                    "role": self.skill.name,
                    "task_id": task_id,
                    "model": result.model,
                    "temperature": effective_temperature,
                    "max_tokens": effective_max_tokens,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "latency_ms": result.latency_ms,
                    "output_hash": text_hash(raw),
                }
            )

            stripped = raw.lstrip()
            if output_mode == "json":
                data = try_extract_json(raw)
            else:
                data = try_extract_json(raw) if stripped.startswith(("{", "```")) else None

            # 工具动作
            if isinstance(data, dict) and data.get("action") == "tool":
                tool_name = str(data.get("tool") or "").strip()
                args = data.get("args")
                if not isinstance(args, dict):
                    args = {}
                if tool_steps >= self.max_tool_steps:
                    raise AgentError(
                        self.skill.name,
                        "TOOL_LIMIT",
                        f"工具步数超过上限（{self.max_tool_steps}）",
                        task_id=task_id,
                    )
                tool_steps += 1
                started = time.monotonic()
                try:
                    if self.tools is None:
                        raise ToolError("TOOL_UNAVAILABLE", "当前没有可用工具")
                    tool_result = self.tools.invoke(
                        tool_name,
                        args,
                        allowed=self.skill.tools,
                    )
                    status = "ok"
                except ToolError as exc:
                    tool_result = {"error": exc.code, "message": exc.message}
                    status = "error"
                duration_ms = int((time.monotonic() - started) * 1000)
                tool_trace.append(
                    {
                        "tool": tool_name,
                        "args": args,
                        "status": status,
                        "duration_ms": duration_ms,
                        "result": _short(tool_result),
                    }
                )
                self._log(
                    {
                        "event": "tool_call",
                        "run_id": run_id,
                        "role": self.skill.name,
                        "task_id": task_id,
                        "tool": tool_name,
                        "status": status,
                        "duration_ms": duration_ms,
                    }
                )
                messages.append({"role": "assistant", "content": raw})
                messages.append(
                    {"role": "user", "content": tool_result_block(tool_name, tool_result)}
                )
                continue

            # 最终结构化输出
            if output_mode == "json":
                output: Any = None
                if isinstance(data, dict) and data.get("action") == "final":
                    output = data.get("output")
                elif isinstance(data, dict):
                    output = data
                else:
                    output = None

                if output is None:
                    format_retries += 1
                    if format_retries > 2:
                        raise AgentError(
                            self.skill.name,
                            "BAD_FORMAT",
                            "模型没有输出可解析的 JSON",
                            task_id=task_id,
                        )
                    messages.append({"role": "assistant", "content": raw})
                    messages.append(
                        {
                            "role": "user",
                            "content": '输出不是合法的 JSON。请只输出 {"action":"final","output":{...}}，不要 Markdown 围栏。',
                        }
                    )
                    continue

                errors = validate_schema(output, output_schema)
                if errors:
                    format_retries += 1
                    if format_retries > 2:
                        raise AgentError(
                            self.skill.name,
                            "SCHEMA_INVALID",
                            "输出未通过 schema 校验",
                            task_id=task_id,
                            errors=errors,
                        )
                    messages.append({"role": "assistant", "content": raw})
                    messages.append(
                        {
                            "role": "user",
                            "content": "输出未通过 schema 校验：\n- "
                            + "\n- ".join(errors[:12])
                            + "\n请修正后只输出合法 JSON。",
                        }
                    )
                    continue

                return self._finish(
                    role=self.skill.name,
                    task_id=task_id,
                    run_id=run_id,
                    output=output,
                    text=raw,
                    temperature=effective_temperature,
                    model=result.model,
                    input_tokens=total_input,
                    output_tokens=total_output,
                    latency_ms=total_latency,
                    tool_trace=tool_trace,
                    manifest=manifest,
                    warnings=warnings,
                    raw=raw,
                )

            # 正文 + 元信息块
            if isinstance(data, dict) and data.get("action") == "final":
                candidate = data.get("output")
                if isinstance(candidate, dict) and isinstance(candidate.get("text"), str):
                    prose = str(candidate["text"]).strip()
                    meta = candidate.get("meta")
                    if not isinstance(meta, dict):
                        meta = None
                else:
                    prose, meta = "", None
            else:
                try:
                    prose, meta = parse_prose_meta(raw)
                except PromptFormatError:
                    prose, meta = "", None

            if not prose or meta is None:
                format_retries += 1
                if format_retries > 2:
                    raise AgentError(
                        self.skill.name,
                        "BAD_PROSE_FORMAT",
                        "正文缺少可解析的元信息块",
                        task_id=task_id,
                    )
                messages.append({"role": "assistant", "content": raw})
                messages.append(
                    {
                        "role": "user",
                        "content": "正文末尾缺少可解析的 <<<META ... META>>> 元信息块。请保留正文，补上合法 JSON 元信息块。",
                    }
                )
                continue

            errors = validate_schema(meta, output_schema)
            if errors:
                format_retries += 1
                if format_retries > 2:
                    raise AgentError(
                        self.skill.name,
                        "SCHEMA_INVALID",
                        "元信息块未通过 schema 校验",
                        task_id=task_id,
                        errors=errors,
                    )
                messages.append({"role": "assistant", "content": raw})
                messages.append(
                    {
                        "role": "user",
                        "content": "元信息块未通过 schema 校验：\n- "
                        + "\n- ".join(errors[:12])
                        + "\n请修正元信息块，正文可保留。",
                    }
                )
                continue

            output = {"text": prose, "meta": meta}
            return self._finish(
                role=self.skill.name,
                task_id=task_id,
                run_id=run_id,
                output=output,
                text=prose,
                temperature=effective_temperature,
                model=result.model,
                input_tokens=total_input,
                output_tokens=total_output,
                latency_ms=total_latency,
                tool_trace=tool_trace,
                manifest=manifest,
                warnings=warnings,
                raw=raw,
            )

    def _finish(self, **kwargs: Any) -> AgentResult:
        kwargs["context_manifest"] = kwargs.pop("manifest", {})
        kwargs["warnings"] = tuple(kwargs.get("warnings") or ())
        result = AgentResult(**kwargs)
        self.last_result = result
        self._log(
            {
                "event": "agent_run",
                "run_id": result.run_id,
                "role": result.role,
                "task_id": result.task_id,
                "model": result.model,
                "temperature": result.temperature,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "latency_ms": result.latency_ms,
                "tool_calls": len(result.tool_trace),
                "output_hash": text_hash(result.text),
                "context_manifest": result.context_manifest,
            }
        )
        return result
