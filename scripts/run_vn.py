#!/usr/bin/env python3
"""视觉小说 CLI：输入完整小说全文，改编、作画、配音并构建离线播放器。

输入必须是完整小说：
  --novel / --novel-file 直接提供全文；
  --project 复用已完成的许愿/续写项目成稿。
不会把一句愿望自动扩写成小说。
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
from studio.memory.project import Project, ProjectError  # noqa: E402
from studio.params import ParamsError, ProjectParams  # noqa: E402
from studio.pipeline.vn_mode import VNMode  # noqa: E402
from studio.skills_loader import SkillError  # noqa: E402
from studio.tools.registry import build_registry  # noqa: E402
from studio.vn.script import VNError  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星辰织影 P3 视觉小说构建（输入完整小说全文）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--project", help="已完成项目 ID（读取 manuscript/full.md）")
    source.add_argument("--novel", help="完整小说全文")
    source.add_argument("--novel-file", type=Path, help="完整小说文件（UTF-8）")
    parser.add_argument("--title", default="", help="作品标题（默认取项目标题/全文首行）")
    parser.add_argument("--tier", choices=("preview", "standard", "full"), default="preview")
    parser.add_argument("--voice", choices=("off", "key", "full"), default="key")
    parser.add_argument("--live", action="store_true", help="真实文本/生图/配音（默认 Mock）")
    parser.add_argument("--director-llm", action="store_true", help="让导演用 LLM 改编场景（更慢）")
    parser.add_argument("--no-search", action="store_true")
    parser.add_argument("--base-root", type=Path)
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    base_root = args.base_root

    settings = None
    if args.live:
        try:
            settings = Settings.load()
        except ConfigError as exc:
            print(f"配置错误：{exc}", file=sys.stderr)
            return 2

    try:
        if args.project:
            project = Project.load(args.project, base_root=base_root)
            novel = ""
        else:
            if args.novel_file:
                novel = args.novel_file.expanduser().read_text(encoding="utf-8")
            else:
                novel = str(args.novel or "")
            novel = novel.strip()
            if len(novel) < 200:
                print("视觉小说需要完整小说全文（至少 200 字）；不接受一句愿望。", file=sys.stderr)
                return 2
            title = args.title.strip() or next(
                (line.strip("# ").strip() for line in novel.splitlines() if line.strip()), "视觉小说"
            )[:40]
            params = ProjectParams(
                vn_tier=args.tier,
                voice_mode=args.voice,
                search=False,
            )
            project = Project.create(
                mode="vn",
                brief="根据用户提供的完整小说改编视觉小说",
                params=params,
                title=title,
                base_root=base_root,
                original_text=novel,
            )
            print(f"项目：{project.data['id']}")
            print(f"目录：{project.root}")
            print(f"全文：{len(novel)} 字（已冻结）")
            print(f"模式：{'真实模型' if args.live else 'Mock 演示'}")

        if not args.quiet:
            print(f"视觉小说档位：{args.tier} / 配音：{args.voice}")

        backend = LiveBackend.from_settings(settings) if args.live else MockBackend()
        tools = None if (not args.live or args.no_search) else build_registry(settings)
        secrets = (settings.main_api_key,) if settings and settings.main_api_key else ()
        image_ready = bool(settings and settings.public().get("image", {}).get("configured"))
        voice_ready = bool(
            settings and settings.voice_api_url and settings.voice_api_key and settings.voice_model_1
        )
        voice_mode = args.voice if (not args.live or voice_ready) else "off"
        if args.live and args.voice != "off" and not voice_ready:
            print("提示：语音配置不完整，本次不配音。", file=sys.stderr)
        if args.live and not image_ready:
            print("提示：图像配置不完整，本次使用占位图。", file=sys.stderr)

        def on_event(stage: str, message: str, _data: dict) -> None:
            if not args.quiet:
                print(f"  [{stage}] {message}")

        result = VNMode(
            project,
            backend,
            settings=settings if args.live else None,
            mock=not args.live,
            tier=args.tier,
            voice_mode=voice_mode,
            director_llm=args.director_llm,
            art_mock=not args.live or not image_ready,
            voice_mock=not args.live or not voice_ready,
            tools=tools,
            on_event=on_event,
            secrets=secrets,
        ).run()

        print()
        print(f"状态：{result.status}")
        print(f"场景：{result.build['stats']['scenes']} · 台词：{result.build['stats']['dialogue']}")
        print(f"资产：{result.art['count']} · 配音：{len(result.voice.get('items', []))}")
        print(f"打开：{project.root / 'vn' / 'index.html'}")
        print(f"资源清单：{project.root / 'vn' / 'assets.json'}")
        return 0
    except (ConfigError, LLMError, SkillError, ParamsError, VNError) as exc:
        print(f"配置/模型/VN 错误：{exc}", file=sys.stderr)
        return 2
    except ProjectError as exc:
        print(f"项目错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
