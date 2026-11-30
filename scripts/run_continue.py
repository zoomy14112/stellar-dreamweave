#!/usr/bin/env python3
"""残篇续写 CLI：原文冻结 → 风格指纹 → 续写契约 → 逐章续写 → 合并 → 质量报告。"""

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
from studio.pipeline.continuation import ContinuationError, ContinuationPipeline  # noqa: E402
from studio.skills_loader import SkillError  # noqa: E402
from studio.tools.registry import build_registry  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星辰织影 P3 残篇续写",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--original", help="直接粘贴原文")
    source.add_argument("--original-file", type=Path, help="原文文件（UTF-8）")
    parser.add_argument("--direction", default="", help="续写方向/结局倾向")
    parser.add_argument("--title", default="", help="作品标题（默认取原文首行/自动）")
    parser.add_argument("--chapters", type=int, default=2, help="续写章数")
    parser.add_argument("--dial", type=int, default=50, help="保守—发散滑杆 0–100")
    parser.add_argument("--style", default="auto", help="风格：auto 或描述")
    parser.add_argument("--length", choices=("short", "medium", "long"), default="short")
    parser.add_argument("--rating", choices=("general", "mild"), default="general")
    parser.add_argument("--pov", default="third")
    parser.add_argument("--tense", default="past")
    parser.add_argument("--no-search", action="store_true")
    parser.add_argument("--max-revisions", type=int, default=2)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--live", action="store_true", help="真实模型（默认 Mock）")
    parser.add_argument("--accept-warnings", action="store_true", default=True, help="非阻断审查问题继续（默认）")
    parser.add_argument("--strict", action="store_true", help="审查有非阻断问题也中止")
    parser.add_argument("--base-root", type=Path)
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.original_file:
        try:
            original = args.original_file.expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            print(f"读取原文失败：{exc}", file=sys.stderr)
            return 2
    else:
        original = str(args.original or "")
    original = original.strip()
    if not original:
        print("原文不能为空。", file=sys.stderr)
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
        )
        profile = Profile.load() if args.profile == "default" else Profile.from_preset(args.profile)
    except (ParamsError, ValueError) as exc:
        print(f"参数/画像错误：{exc}", file=sys.stderr)
        return 2

    project: Project | None = None
    try:
        title = args.title.strip() or next(
            (line.strip("# ").strip() for line in original.splitlines() if line.strip()), "续写作品"
        )[:40]
        project = Project.create(
            mode="continue",
            brief=f"续写：{args.direction or '自然延续'}",
            params=params,
            title=title,
            base_root=args.base_root,
            original_text=original,
        )
        print(f"项目：{project.data['id']}")
        print(f"目录：{project.root}")
        print(f"模式：{'真实模型' if args.live else 'Mock 演示'}")
        print(f"原文：{len(original)} 字（SHA-256 已冻结）")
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

        pipeline = ContinuationPipeline(
            project,
            backend,
            tools=tools,
            profile=profile,
            params=params,
            direction=args.direction,
            max_revision_rounds=max(1, args.max_revisions),
            accept_warnings=args.accept_warnings and not args.strict,
            on_event=on_event,
            secrets=secrets,
        )
        result = pipeline.run()
        print()
        print(f"状态：{result.status}")
        print(f"质量：{result.quality.get('verdict')} · {result.quality.get('score')} 分")
        for chapter in result.chapters:
            print(f"  {chapter['id']}《{chapter['title']}》 {chapter['score']} 分 / {chapter['chars']} 字")
        print(f"合并稿：{project.root / 'continuation' / 'full.md'}")
        print(f"质量报告：{project.root / 'quality.md'}")
        return 0
    except (ConfigError, LLMError, SkillError, ParamsError) as exc:
        print(f"配置/模型错误：{exc}", file=sys.stderr)
        return 2
    except ContinuationError as exc:
        print(f"续写中止（{exc.code}）：{exc.message}", file=sys.stderr)
        return 1
    except ProjectError as exc:
        print(f"项目错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
