#!/usr/bin/env python3
"""四类外部服务的连通性探针（P0）。

默认只跑便宜的主模型 + 搜索；图像/语音会产生少量费用，需要 ``--all`` 或
``--only image,voice`` 并交互确认（非交互环境需 ``--yes``）。

用法：
    python scripts/probe_models.py --dry-run
    python scripts/probe_models.py                  # text + search
    python scripts/probe_models.py --all --yes      # 四类全跑
    python scripts/probe_models.py --only text --protocol openai
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.settings import ConfigError, Settings  # noqa: E402
from studio.llm.client import LLMError, TextClient  # noqa: E402
from studio.llm.protocols import (  # noqa: E402
    detect_protocol,
    images_endpoint,
    search_endpoint,
    speech_endpoint,
    text_endpoint,
)
from studio.tools.image import ImageError  # noqa: E402
from studio.tools.image_router import build_image_router  # noqa: E402
from studio.tools.search import SearchClient, SearchError  # noqa: E402
from studio.tools.tts import TTSClient, TTSError  # noqa: E402

ALL_SERVICES = ("text", "image", "voice", "search")
PAID_SERVICES = {"image", "voice"}
SERVICE_LABELS = {
    "text": "主模型",
    "image": "图像模型",
    "voice": "语音模型",
    "search": "网络搜索",
}


@dataclass
class ProbeResult:
    service: str
    status: str  # ok / fail / skipped
    latency_ms: int = 0
    detail: str = ""
    notes: list[str] = field(default_factory=list)
    asset: str = ""


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _relative(path: Path) -> str:
    """报告里尽量用项目相对路径，避免把本机用户名写进公开仓库。"""
    try:
        return str(path.resolve().relative_to(ROOT))
    except (OSError, ValueError):
        return str(path)


def _configured(settings: Settings, service: str) -> bool:
    if service == "text":
        return bool(settings.main_api_url and settings.main_api_key and settings.main_model)
    if service == "image":
        if getattr(settings, "image_provider", "gpt") == "ark":
            return bool(settings.ark_api_url and settings.ark_api_key and settings.ark_model)
        return bool(settings.image_api_url and settings.image_api_key and settings.image_model)
    if service == "voice":
        return bool(settings.voice_api_url and settings.voice_api_key and settings.voice_model_1)
    if service == "search":
        return bool(settings.search_api_url and settings.search_api_key)
    return False


def _endpoint_for(settings: Settings, service: str, protocol_override: str) -> str:
    if service == "text":
        try:
            protocol = detect_protocol(settings.main_api_url, protocol_override or settings.main_protocol)
            return text_endpoint(settings.main_api_url, protocol)
        except ValueError:
            return "（无法推断）"
    if service == "image":
        try:
            if getattr(settings, "image_provider", "gpt") == "ark":
                return images_endpoint(settings.ark_api_url)
            return images_endpoint(settings.image_api_url)
        except ValueError:
            return "（未配置）"
    if service == "voice":
        try:
            return speech_endpoint(settings.voice_api_url)
        except ValueError:
            return "（未配置）"
    try:
        return search_endpoint(settings.search_api_url)
    except ValueError:
        return "（未配置）"


def _model_for(settings: Settings, service: str) -> str:
    if service == "text":
        return settings.main_model or "（未配置）"
    if service == "image":
        if getattr(settings, "image_provider", "gpt") == "ark":
            return settings.ark_model or "（未配置）"
        return settings.image_model or "（未配置）"
    if service == "voice":
        return settings.voice_model_1 or "（未配置）"
    return "bocha"


def dry_run(settings: Settings, services: Iterable[str], protocol_override: str) -> int:
    print()
    print("  星辰织影 / Stellar Dreamweave · 探针配置检查")
    print("  （dry-run 不发起任何外部请求）")
    print()
    print(f"  {'服务':<8} {'配置':<6} {'模型':<28} 端点")
    print("  " + "-" * 100)
    for service in services:
        print(
            f"  {SERVICE_LABELS[service]:<8} "
            f"{'是' if _configured(settings, service) else '否':<6} "
            f"{_model_for(settings, service):<28} "
            f"{_endpoint_for(settings, service, protocol_override)}"
        )
    print()
    if settings.missing():
        print("  缺失配置：" + ", ".join(settings.missing()))
    else:
        print("  主模型/图像/语音配置齐全。")
    print("  搜索配置：" + ("已设置" if _configured(settings, "search") else "未设置（可跳过）"))
    print()
    print("  下一步：python scripts/probe_models.py --dry-run 通过后，")
    print("          先跑 text/search：python scripts/probe_models.py；")
    print("          再跑全部：python scripts/probe_models.py --all --yes")
    print()
    return 0


def probe_text(settings: Settings, protocol_override: str) -> ProbeResult:
    if not _configured(settings, "text"):
        return ProbeResult("text", "skipped", detail="主模型配置不完整")
    protocol = protocol_override or settings.main_protocol
    try:
        client = TextClient(
            api_url=settings.main_api_url,
            api_key=settings.main_api_key,
            model=settings.main_model,
            protocol=protocol,
            thinking=settings.main_thinking,
            timeout=min(float(settings.main_timeout), 90.0),
            max_tokens=min(settings.main_max_tokens, 128),
        )
        result = client.complete(
            [{"role": "user", "content": "只回复：pong"}],
            system="你是连通性探针，只回复 pong。",
            temperature=0.0,
            max_tokens=128,
        )
        detail = (
            f"{result.protocol} · {result.model} · {result.latency_ms}ms · "
            f"tokens {result.input_tokens}/{result.output_tokens}"
        )
        notes = list(result.warnings)
        if result.thinking_supported is False:
            notes.append("thinking 字段被端点拒绝，已回退为不带该字段")
        elif result.thinking_supported is True:
            notes.append("thinking 字段已被端点接受")
        preview = result.text.replace("\n", " ")[:120]
        notes.append(f"响应预览：{preview}")
        return ProbeResult("text", "ok", result.latency_ms, detail, notes)
    except LLMError as exc:
        notes = [f"{exc.code}: {exc.message}"]
        if exc.hint:
            notes.append(exc.hint)
        return ProbeResult("text", "fail", 0, "调用失败", notes)
    except Exception as exc:  # noqa: BLE001 - 探针要报告而不是崩掉
        return ProbeResult("text", "fail", 0, "调用异常", [str(exc)])


def probe_image(settings: Settings, out_dir: Path) -> ProbeResult:
    if not _configured(settings, "image"):
        return ProbeResult("image", "skipped", detail="图像模型配置不完整")
    prompt = (
        "A single five-pointed star woven from thin golden lines on a deep navy "
        "background, minimalist, no text, no watermark, no signature."
    )
    try:
        router = build_image_router(settings)
        result = router.generate(
            prompt,
            timeout=min(float(getattr(settings, "ark_timeout", 240)), 300.0)
            if getattr(settings, "image_provider", "gpt") == "ark"
            else min(float(settings.image_timeout), 300.0),
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"probe_image_{_now_stamp()}{result.extension}"
        path.write_bytes(result.data)
        display = _relative(path)
        notes = [f"provider：{result.provider}"]
        if result.fallback_from:
            notes.append(f"主用 {result.fallback_from} 失败，已回退到 {result.provider}")
        if result.degraded:
            notes.append("降级：" + "、".join(result.degraded))
        if result.attempts:
            formatted = []
            for item in result.attempts:
                label = f"{item.get('provider')}: {item.get('status')} {item.get('code')}"
                if item.get("provider_code"):
                    label += f" / {item.get('provider_code')}"
                formatted.append(label)
            notes.append("尝试：" + " → ".join(formatted))
            messages = [
                str(item.get("message"))
                for item in result.attempts
                if item.get("message")
            ]
            if messages:
                notes.append("服务端消息：" + " | ".join(messages))
        if result.status != "ok":
            notes.append("当前返回的是占位图，不是真实生图")
            return ProbeResult("image", "fail", result.latency_ms, "占位图", notes, asset=display)
        detail = (
            f"{result.provider} · {result.model} · "
            f"{len(result.data) / 1024:.1f} KB · {result.latency_ms}ms"
        )
        notes.append(f"已保存：{display}")
        return ProbeResult(
            "image",
            "ok",
            result.latency_ms,
            detail,
            notes,
            asset=display,
        )
    except ImageError as exc:
        notes = [f"{exc.code}: {exc.message}"]
        if exc.provider:
            notes.append(f"provider：{exc.provider}")
        if exc.provider_code:
            notes.append(f"provider_code：{exc.provider_code}")
        if exc.hint:
            notes.append(exc.hint)
        return ProbeResult("image", "fail", 0, "生图失败", notes)
    except Exception as exc:  # noqa: BLE001
        return ProbeResult("image", "fail", 0, "生图异常", [str(exc)])


def probe_voice(settings: Settings, out_dir: Path) -> ProbeResult:
    if not _configured(settings, "voice"):
        return ProbeResult("voice", "skipped", detail="语音模型配置不完整")
    try:
        client = TTSClient(
            api_url=settings.voice_api_url,
            api_key=settings.voice_api_key,
            model_1=settings.voice_model_1,
            model_2=settings.voice_model_2,
            timeout=min(float(settings.voice_timeout), 180.0),
        )
        result = client.synthesize(
            "你好，星辰织影。这是语音探针。",
            model="1",
            voice=None,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"probe_voice_{_now_stamp()}.mp3"
        path.write_bytes(result.data)
        display = _relative(path)
        detail = f"{result.model} · {result.voice} · {len(result.data) / 1024:.1f} KB · {result.latency_ms}ms"
        notes = [f"已保存：{display}"]
        if result.trace_id:
            notes.append(f"trace: {result.trace_id}")
        return ProbeResult(
            "voice",
            "ok",
            result.latency_ms,
            detail,
            notes,
            asset=display,
        )
    except TTSError as exc:
        notes = [f"{exc.code}: {exc.message}"]
        if exc.hint:
            notes.append(exc.hint)
        return ProbeResult("voice", "fail", 0, "语音合成失败", notes)
    except Exception as exc:  # noqa: BLE001
        return ProbeResult("voice", "fail", 0, "语音合成异常", [str(exc)])


def probe_search(settings: Settings) -> ProbeResult:
    if not _configured(settings, "search"):
        return ProbeResult("search", "skipped", detail="搜索未配置（可选）")
    try:
        client = SearchClient(
            api_url=settings.search_api_url,
            api_key=settings.search_api_key,
            count=min(settings.search_count, 3),
            freshness=settings.search_freshness,
            timeout=min(float(settings.search_timeout), 30.0),
        )
        started = time.monotonic()
        results = client.search("视觉小说 互动叙事", count=3)
        latency_ms = int((time.monotonic() - started) * 1000)
        notes = [f"{index + 1}. {item.title}" for index, item in enumerate(results[:3])]
        return ProbeResult(
            "search",
            "ok",
            latency_ms,
            f"返回 {len(results)} 条结果",
            notes or ["接口可达，但本次没有返回结果"],
        )
    except SearchError as exc:
        notes = [f"{exc.code}: {exc.message}"]
        if exc.hint:
            notes.append(exc.hint)
        return ProbeResult("search", "fail", 0, "搜索失败", notes)
    except Exception as exc:  # noqa: BLE001
        return ProbeResult("search", "fail", 0, "搜索异常", [str(exc)])


def _result_line(result: ProbeResult) -> str:
    label = SERVICE_LABELS[result.service]
    return f"{label}：{result.status} · {result.detail}"


def write_report(
    settings: Settings,
    results: list[ProbeResult],
    report_path: Path,
    *,
    protocol_override: str,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    failed = [r for r in results if r.status == "fail"]
    skipped = [r for r in results if r.status == "skipped"]
    if failed:
        conclusion = "存在失败项"
    elif any(r.status == "ok" for r in results):
        conclusion = "所选探针通过"
    else:
        conclusion = "全部跳过"

    lines = [
        "# 模型服务探针记录",
        "",
        f"- 时间：{stamp}",
        "- 项目：星辰织影 / Stellar Dreamweave",
        f"- 结果：**{conclusion}**",
        f"- 失败：{len(failed)} · 跳过：{len(skipped)}",
        "",
        "| 服务 | 状态 | 延迟 | 说明 |",
        "|---|---|---:|---|",
    ]
    for result in results:
        lines.append(
            f"| {SERVICE_LABELS[result.service]} | {result.status} | "
            f"{result.latency_ms}ms | {result.detail} |"
        )

    lines.extend(["", "## 配置快照", ""])
    lines.append("| 服务 | 配置 | 模型 | 端点 |")
    lines.append("|---|---|---|---|")
    for service in ALL_SERVICES:
        lines.append(
            f"| {SERVICE_LABELS[service]} | {'是' if _configured(settings, service) else '否'} | "
            f"{_model_for(settings, service)} | {_endpoint_for(settings, service, protocol_override)} |"
        )

    lines.extend(["", "## 详情", ""])
    for result in results:
        lines.append(f"### {SERVICE_LABELS[result.service]}")
        lines.append("")
        lines.append(f"- 状态：`{result.status}`")
        lines.append(f"- 说明：{result.detail}")
        if result.asset:
            lines.append(f"- 产物：`{result.asset}`")
        for note in result.notes:
            lines.append(f"- {note}")
        lines.append("")

    if results:
        text_result = next((r for r in results if r.service == "text"), None)
        if text_result and text_result.status == "ok":
            joined_notes = " ".join(text_result.notes)
            lines.append("## 主模型结论")
            lines.append("")
            if "已被端点接受" in joined_notes:
                lines.append(
                    "本次探针确认：主模型端点可达，且显式 `thinking` 字段被接受；"
                    "`temperature=0.0` 的调用成功。"
                )
            elif "不接受" in joined_notes or "回退" in joined_notes:
                lines.append(
                    "主模型端点可达；端点不接受显式 `thinking` 字段，客户端已自动回退。"
                    "创作时仍需确认 temperature 是否生效。"
                )
            else:
                lines.append(
                    "主模型端点可达。若后续出现空响应，优先检查 `max_tokens` 是否被 "
                    "reasoning 耗尽。"
                )
            lines.append("")

    if any(r.service == "image" and r.status == "fail" for r in results):
        image_result = next(r for r in results if r.service == "image")
        lines.append("## 图像服务备注")
        lines.append("")
        joined_image = " ".join(image_result.notes)
        if "AuthenticationError" in joined_image or "API key" in joined_image:
            lines.append(
                "方舟鉴权失败：请确认 `ARK_API_KEY` 填的是控制台里的 **Key 值**，"
                "而不是 Key 名称（形如 `api-key-2026...` 的默认名称不是凭证）。"
                "也请确认 Key 属于 `cn-beijing` 项目空间并已开通对应图片模型。"
            )
        elif "ModelNotOpen" in joined_image or "has not activated" in joined_image:
            lines.append(
                "方舟鉴权已通过，但当前账号尚未开通该图片模型。"
                "请到方舟控制台的“开通管理”激活 `ARK_MODEL` 对应的 Seedream 模型；"
                "若账号没有图片额度，继续使用 GPT 主用 + 占位兜底。"
            )
        elif "No available compatible accounts" in joined_image:
            lines.append(
                "本次图像探针失败，服务端返回 `No available compatible accounts`。"
                "这是上游账户池/配额问题，不是客户端协议错误；可稍后重试。"
            )
        else:
            lines.append(
                "本次图像探针失败，请按上方 provider/status/message 排查；"
                "主用与备用通道的尝试记录都保留在 JSON 报告里。"
            )
        lines.append("")
        lines.append("```bash")
        lines.append("python scripts/probe_models.py --only image --yes")
        lines.append("```")
        lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")

    json_path = report_path.with_suffix(".json")
    json_path.write_text(
        json.dumps(
            {
                "time": stamp,
                "conclusion": conclusion,
                "results": [
                    {
                        "service": r.service,
                        "status": r.status,
                        "latency_ms": r.latency_ms,
                        "detail": r.detail,
                        "notes": r.notes,
                        "asset": r.asset,
                    }
                    for r in results
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _parse_services(args: argparse.Namespace) -> list[str]:
    if args.all:
        return list(ALL_SERVICES)
    raw = args.only or "text,search"
    services = [part.strip().lower() for part in raw.split(",") if part.strip()]
    unknown = [service for service in services if service not in ALL_SERVICES]
    if unknown:
        raise SystemExit(f"未知服务：{', '.join(unknown)}；可选 {', '.join(ALL_SERVICES)}")
    # 保序去重
    return list(dict.fromkeys(services))


def _confirm_paid(services: list[str], assume_yes: bool) -> tuple[list[str], list[ProbeResult]]:
    paid = [service for service in services if service in PAID_SERVICES]
    if not paid:
        return services, []
    if assume_yes:
        return services, []
    if not sys.stdin.isatty():
        skipped = [
            ProbeResult(service, "skipped", detail="非交互环境未加 --yes，跳过付费探针")
            for service in paid
        ]
        return [service for service in services if service not in PAID_SERVICES], skipped

    answer = input(
        f"图像/语音探针会产生少量费用（{', '.join(paid)}），继续？[y/N] "
    ).strip().lower()
    if answer in {"y", "yes"}:
        return services, []
    skipped = [ProbeResult(service, "skipped", detail="用户取消付费探针") for service in paid]
    return [service for service in services if service not in PAID_SERVICES], skipped


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星辰织影 P0 四类服务探针",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--only", help="逗号分隔：text,image,voice,search（默认 text,search）")
    parser.add_argument("--all", action="store_true", help="四类全跑")
    parser.add_argument("--yes", action="store_true", help="允许付费探针，不再交互确认")
    parser.add_argument("--dry-run", action="store_true", help="只检查配置，不发请求")
    parser.add_argument(
        "--protocol",
        choices=("auto", "anthropic", "openai"),
        default="auto",
        help="临时覆盖主模型协议",
    )
    parser.add_argument(
        "--image-provider",
        choices=("gpt", "ark"),
        help="临时覆盖生图 provider",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "probe",
        help="图片/音频产物目录",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=ROOT / "docs" / "verification" / "probe.md",
        help="探针报告路径",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    services = _parse_services(args)

    try:
        settings = Settings.load()
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    if args.image_provider:
        settings = replace(settings, image_provider=args.image_provider)

    if args.dry_run:
        return dry_run(settings, services, args.protocol)

    services, skipped = _confirm_paid(services, args.yes)
    results: list[ProbeResult] = list(skipped)
    print()
    print("  星辰织影 / Stellar Dreamweave · 探针")
    print()

    for service in services:
        print(f"  → {SERVICE_LABELS[service]}…", flush=True)
        if service == "text":
            result = probe_text(settings, args.protocol)
        elif service == "image":
            result = probe_image(settings, args.out_dir)
        elif service == "voice":
            result = probe_voice(settings, args.out_dir)
        else:
            result = probe_search(settings)
        results.append(result)
        print(f"    {_result_line(result)}")
        for note in result.notes:
            print(f"    · {note}")

    write_report(settings, results, args.report, protocol_override=args.protocol)
    print()
    print(f"  报告：{args.report}")
    print(f"  结果：{'通过' if not any(r.status == 'fail' for r in results) else '存在失败项'}")
    print()
    return 1 if any(r.status == "fail" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
