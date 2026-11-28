#!/usr/bin/env python3
"""P2 制作人多轮对话 CLI（只读问答）。

    python scripts/chat_project.py --project 20261126_204132_wish_e176
    python scripts/chat_project.py --project <id> --message "第2章为什么被打回？"
    python scripts/chat_project.py --project <id> --live

默认 Mock；真实模型加 --live。对话写入项目根目录 chat.jsonl。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.settings import ConfigError, Settings  # noqa: E402
from studio.agents.producer import Producer  # noqa: E402
from studio.llm.backend import LiveBackend, MockBackend  # noqa: E402
from studio.llm.client import LLMError  # noqa: E402
from studio.logging import AgentLogger  # noqa: E402
from studio.memory.chat import ChatSession  # noqa: E402
from studio.memory.project import Project, ProjectError  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星辰织影 P2 制作人多轮对话",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--project", required=True, help="项目 ID")
    parser.add_argument("--message", help="单条消息，不进入交互循环")
    parser.add_argument("--live", action="store_true", help="调用真实主模型（默认 Mock）")
    parser.add_argument("--base-root", type=Path, help="项目存放目录（默认 data/projects）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        project = Project.load(args.project, base_root=args.base_root)
    except ProjectError as exc:
        print(f"项目错误：{exc}", file=sys.stderr)
        return 1

    try:
        if args.live:
            settings = Settings.load()
            backend = LiveBackend.from_settings(settings)
            secrets = (settings.main_api_key,) if settings.main_api_key else ()
        else:
            backend = MockBackend()
            secrets = ()
        logger = AgentLogger(project.log_path(), secrets=secrets)
        producer = Producer(project, backend, logger=logger)
        session = ChatSession(project)

        print(f"项目：{project.data.get('title')}（{project.data.get('id')}）")
        print(f"状态：{project.data.get('status')} · 质量：{project.data.get('quality')}")
        print("只读问答：修改指令会记录为决策；自动改写正文仍由用户显式触发。输入 /history 看历史，/exit 退出。\n")
        previous = session.render_history(limit=6)
        if previous != "暂无对话。":
            print(previous)
            print()

        if args.message:
            print("你>", args.message)
            print("制作人>", producer.respond(args.message))
            return 0

        if not sys.stdin.isatty():
            text = sys.stdin.read().strip()
            if text:
                print("你>", text)
                print("制作人>", producer.respond(text))
                return 0
            print("没有输入。", file=sys.stderr)
            return 0

        while True:
            try:
                text = input("你> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                continue
            if text in {"/exit", "/quit"}:
                break
            if text == "/history":
                print(session.render_history(limit=20))
                print()
                continue
            try:
                reply = producer.respond(text)
            except (LLMError, RuntimeError, ValueError) as exc:
                print(f"制作人> [错误] {exc}", file=sys.stderr)
                continue
            print(f"制作人> {reply}")
            print()
        print(f"对话已保存：{project.root / 'chat.jsonl'}")
        return 0
    except (ConfigError, LLMError) as exc:
        print(f"配置/模型错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
