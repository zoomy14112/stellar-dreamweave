#!/usr/bin/env python3
"""星辰织影 / Stellar Dreamweave —— 本地启动入口。

    python run.py                 # 默认 127.0.0.1:14112，自动打开浏览器
    python run.py --mock          # 不调用任何外部 API 的骨架模式
    python run.py --port 14113    # 临时换端口
    python run.py --no-browser    # 服务器/WSL 环境
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app import APP_NAME, APP_NAME_EN, __version__
from app.server import create_server, serve
from app.settings import ConfigError, Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=f"{APP_NAME} / {APP_NAME_EN} · 本地创作工坊",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--host", help="监听地址（默认取 APP_HOST 或 127.0.0.1）")
    parser.add_argument("--port", type=int, help="监听端口（默认取 APP_PORT 或 14112）")
    parser.add_argument("--env", type=Path, help="指定 .env 文件路径")
    parser.add_argument("--mock", action="store_true", help="Mock 模式：不调用外部 API")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = Settings.load(args.env, mock=args.mock)
        server = create_server(
            settings,
            host=args.host,
            port=args.port,
            mock=args.mock,
        )
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"无法监听端口：{exc}", file=sys.stderr)
        print("提示：换一个 --port，或检查端口是否被占用。", file=sys.stderr)
        return 1

    if not args.mock:
        missing = settings.missing()
        if missing:
            print(
                "提示：以下配置未设置，真实调用会失败（Mock 模式不受影响）："
                + ", ".join(missing),
                file=sys.stderr,
            )
    serve(server, open_browser=not args.no_browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
