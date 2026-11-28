#!/usr/bin/env python3
"""P2 许愿式创作 CLI：主动澄清、质量闭环与记忆落盘。

默认走 Mock：无密钥、无网络，生成 3 章演示短篇与质量报告。
真实调用加 --live（需要 .env 中的主模型配置）。

用法：
    python scripts/run_wish.py
    python scripts/run_wish.py --brief "写一个失忆剑客在雨夜客栈醒来的仙侠故事"
    python scripts/run_wish.py --brief-file brief.md --dial 70
    python scripts/run_wish.py --profile 网文读者
    python scripts/run_wish.py --interactive-clarify
    python scripts/run_wish.py --answer q1=释然
    python scripts/run_wish.py --live --no-search
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.settings import ConfigError, Settings  # noqa: E402
from studio.llm.backend import LiveBackend, MockBackend  # noqa: E402
from studio.llm.client import LLMError  # noqa: E402
from studio.memory.profile import Profile  # noqa: E402
from studio.memory.project import Project, ProjectError  # noqa: E402
from studio.params import ParamsError, ProjectParams  # noqa: E402
from studio.pipeline.text_mode import PipelineError, WishPipeline  # noqa: E402
from studio.skills_loader import SkillError  # noqa: E402
from studio.tools.registry import build_registry  # noqa: E402

DEFAULT_BRIEF = "写一个失忆剑客在雨夜客栈醒来，发现自己被全城追捕的仙侠故事，三千字左右。"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星辰织影 P2 许愿式创作（澄清 / 质量闭环 / 记忆）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--brief", help="一句愿望/创作简报")
    source.add_argument("--brief-file", type=Path, help="从 UTF-8 文件读取简报")
    parser.add_argument("--chapters", type=int, default=3, help="目标章数")
    parser.add_argument("--dial", type=int, default=50, help="保守—发散滑杆 0–100")
    parser.add_argument("--style", default="auto", help="风格：auto 或自定义描述")
    parser.add_argument("--custom-style", default="", help="自定义风格细节")
    parser.add_argument("--length", choices=("short", "medium", "long"), default="short")
    parser.add_argument("--rating", choices=("general", "mild"), default="general")
    parser.add_argument("--pov", default="third", help="third/first")
    parser.add_argument("--tense", default="past", help="past/present")
    parser.add_argument("--no-search", action="store_true", help="禁用网络搜索工具")
    parser.add_argument("--max-revisions", type=int, default=2, help="每章最多定向重写轮数")
    parser.add_argument("--profile", default="default", help="用户画像：default、预设 ID/名称或 JSON 路径")
    parser.add_argument("--interactive-clarify", action="store_true", help="在终端逐条回答澄清问题")
    parser.add_argument(
        "--no-assume-defaults",
        action="store_true",
        help="澄清问题没有回答时暂停，而不是采用默认值",
    )
    parser.add_argument(
        "--answer",
        action="append",
        default=[],
        metavar="QID=VALUE",
        help="非交互回答澄清问题，可重复",
    )
    parser.add_argument("--live", action="store_true", help="调用真实主模型（默认 Mock）")
    parser.add_argument(
        "--accept-warnings",
        action="store_true",
        help="两轮审查仍有非阻断问题时继续（质量报告会保留问题）",
    )
    parser.add_argument("--base-root", type=Path, help="项目存放目录（默认 data/projects）")
    parser.add_argument("--quiet", action="store_true", help="不打印逐阶段进度")
    return parser


def read_brief(args: argparse.Namespace) -> str:
    if args.brief_file:
        try:
            return args.brief_file.expanduser().read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise SystemExit(f"读取简报失败：{exc}") from exc
    return str(args.brief or DEFAULT_BRIEF).strip()


def load_profile(value: str) -> Profile:
    name = str(value or "default").strip()
    if not name or name == "default":
        return Profile.load()
    path = Path(name).expanduser()
    if path.is_file():
        return Profile.load(path)
    return Profile.from_preset(name)


def parse_answers(values: list[str]) -> dict[str, str]:
    answers: dict[str, str] = {}
    for item in values:
        key, separator, value = str(item).partition("=")
        if not separator or not key.strip():
            raise ValueError(f"--answer 格式应为 QID=VALUE：{item!r}")
        answers[key.strip()] = value.strip()
    return answers


def ask_clarification(questions: list[dict]) -> dict[str, str]:
    if not sys.stdin.isatty():
        print("（非交互环境：澄清问题将使用默认值）", file=sys.stderr)
        return {}
    print("\n开拍前确认：")
    answers: dict[str, str] = {}
    for question in questions:
        print(f"- {question.get('question')}（{question.get('id')}）")
        options = question.get("options") or []
        if options:
            print("  选项：" + " / ".join(str(item) for item in options))
        default = question.get("default")
        if default:
            print(f"  默认：{default}")
        try:
            value = input("  回答（回车用默认）> ").strip()
        except EOFError:
            value = ""
        if value:
            answers[str(question.get("id"))] = value
    return answers


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    brief = read_brief(args)
    if not brief:
        print("简报不能为空。", file=sys.stderr)
        return 2

    try:
        params = ProjectParams(
            dial=args.dial,
            style=args.style,
            length=args.length,
            chapters=args.chapters,
            rating=args.rating,
            search=not args.no_search,
            pov=args.pov,
            tense=args.tense,
            custom_style=args.custom_style,
        )
    except ParamsError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    try:
        profile = load_profile(args.profile)
        answers = parse_answers(args.answer)
    except (ValueError, OSError) as exc:
        print(f"画像/澄清参数错误：{exc}", file=sys.stderr)
        return 2

    project: Project | None = None
    try:
        project = Project.create(
            mode="wish",
            brief=brief,
            params=params,
            base_root=args.base_root,
        )
        print(f"项目：{project.data['id']}")
        print(f"目录：{project.root}")
        print(f"模式：{'真实模型' if args.live else 'Mock 演示'}")
        print(f"画像：{profile.label}")
        if not args.live and args.chapters != 3:
            print("提示：Mock 演示固定为 3 章；真实模式按 --chapters 生成。")
        print()

        if args.live:
            settings = Settings.load()
            backend = LiveBackend.from_settings(settings)
            tools = None if args.no_search else build_registry(settings)
            secrets = (settings.main_api_key,) if settings.main_api_key else ()
        else:
            backend = MockBackend()
            tools = None
            secrets = ()

        def on_event(stage: str, message: str, _data: dict) -> None:
            if not args.quiet:
                print(f"  [{stage}] {message}")

        pipeline = WishPipeline(
            project,
            backend,
            tools=tools,
            max_revision_rounds=max(1, args.max_revisions),
            on_event=on_event,
            secrets=secrets,
            profile=profile,
            clarification_answers=answers,
            assume_defaults=not args.no_assume_defaults,
            on_clarify=ask_clarification if args.interactive_clarify else None,
            accept_warnings=args.accept_warnings,
        )
        result = pipeline.run(brief, params)

        print()
        print(f"状态：{result.status}")
        print(f"质量：{result.quality.get('verdict')} · {result.quality.get('score')} 分")
        for chapter in result.chapters:
            print(
                f"  {chapter['id']}《{chapter['title']}》"
                f" {chapter['score']} 分 / {chapter['rounds']} 轮 / {chapter['chars']} 字"
            )
        print(f"成稿：{project.root / 'manuscript' / 'full.md'}")
        print(f"质量报告：{project.root / 'quality.md'}")
        print(f"审查记录：{project.root / 'review' / 'issues.jsonl'}")
        return 0
    except (ConfigError, LLMError, SkillError, ParamsError) as exc:
        print(f"配置/模型错误：{exc}", file=sys.stderr)
        return 2
    except PipelineError as exc:
        print(f"流水线中止：{exc}", file=sys.stderr)
        print(f"项目：{exc.project_id}（阶段：{exc.stage}）", file=sys.stderr)
        if project is not None:
            print(f"目录：{project.root}", file=sys.stderr)
        if exc.review is not None and exc.review.issues:
            print("未解决问题：", file=sys.stderr)
            for issue in exc.review.issues:
                print(f"  - {issue.id} [{issue.severity}] {issue.evidence}", file=sys.stderr)
        return 1
    except ProjectError as exc:
        print(f"项目错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
