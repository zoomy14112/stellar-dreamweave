#!/usr/bin/env python3
"""真实 API 冒烟：三种模式各跑一次，并写 JSON 证据。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.settings import ConfigError, Settings  # noqa: E402
from studio.llm.backend import LiveBackend  # noqa: E402
from studio.memory.project import Project, ProjectError  # noqa: E402
from studio.params import ProjectParams  # noqa: E402
from studio.pipeline.continuation import ContinuationError, ContinuationPipeline  # noqa: E402
from studio.pipeline.text_mode import PipelineError, WishPipeline  # noqa: E402
from studio.pipeline.vn_mode import VNMode  # noqa: E402
from studio.tools.registry import build_registry  # noqa: E402

SAMPLE = """雨声像一层薄铁，罩住了整座客栈。

沈砚在一张硬板床上醒来时，左肩先疼了一下。他伸手去摸，摸到一圈湿透的布，布下是箭伤。

门外忽然响起铜锣，三长两短。楼下的掌柜把灯吹灭了。
"""

SAMPLE_NOVEL = """# 雨夜来客

雨声像一层薄铁，罩住了整座客栈。

沈砚在一张硬板床上醒来时，左肩先疼了一下。他伸手去摸，摸到一圈湿透的布，布下是箭伤。房间里只有一盏旧灯，灯芯短得快要舔到灯油。

他坐起来，发现自己的剑放在桌上，剑鞘上有一道很深的旧痕。他记得剑的重量，却不记得自己为什么在这里。

门吱呀一声开了。阿棠端着一碗姜汤进来，目光在他脸上停了一瞬，又落到那把剑上。

“客官醒了。”阿棠把姜汤放下，“雨大，路断，先住一晚。”

沈砚没有端碗。他问：“我在这里住了多久？”

“三天。”阿棠擦着杯子，语气很慢，“三天前你倒在门口，身上有血，手里攥着这把剑。”

沈砚看向剑。他试着回忆，脑子里只有一片雨声。

门外忽然响起铜锣，三长两短。阿棠的手停了一下。

“巡夜司。”她说，“客官，把剑收好。”

沈砚握住剑柄，指节发白。他不知道自己为什么要躲，但身体先于记忆做出了反应。

裴照带着两名弩手进来，玄色官服上全是水。他先看了一圈大堂，才看向阿棠。

“巡夜司办案。”裴照说，“昨夜城西死了人，剑伤。有人看见一个青衫剑客往这边来。”

阿棠笑了笑：“官爷，雨夜客栈来来往往，青衫客没有十个也有八个。”

裴照没有笑。他走到桌边，手指在桌面上抹了一下，捻到一点未干的血。

“后院查过了？”

“查过。”阿棠说，“一口枯井，几间空房，没有活人。”

沈砚在柜台后屏住呼吸。他能听见自己的心跳，也能听见裴照的靴子一步步靠近。

就在这时，阿棠忽然提高了声音：“官爷，后院的井水退了，你要不要去看看？”

裴照停住。他看了阿棠一眼，转身往后院走。

沈砚松了一口气，却听见阿棠低声说：“你的剑，我认得。”

他抬头。阿棠没有看他，只看着那盏旧灯。

“你父亲当年也用过这把剑。”她说，“但他不该把剑留给你。”

沈砚沉默半拍，把剑往身后藏了半寸。

“你认错了。”他说，“我只欠你一碗姜汤的人情。”

阿棠终于看向他，眼神冷了下来。她没有再追问，只把擦了一半的杯子放回柜上。

---

后院的水声比前堂更响。枯井边的青石被雨洗得发亮，井绳垂在半空，像一根绷紧的弦。

沈砚顺着井绳下去时，左肩的伤口又裂开了。井壁湿滑，他用手掌一寸寸摸过去，终于摸到一道刻痕。那是一式剑谱，起手与他记忆里某个模糊的影子重合。

他闭上眼。雨声里，有人叫他的名字，又有人倒在血泊里。他想看清那人的脸，脑子里却只剩下一声剑鸣。

井口忽然传来靴声。

“沈砚。”裴照的声音从上头压下来，“你还要躲到什么时候？”

沈砚握紧剑。剑气刚起，左肩便像被铁钉贯穿，整条手臂瞬间失了力。他单膝跪在井底，听见剑尖磕在石头上。

“气竭。”裴照说，“你跑不了。”

井口的光被阿棠挡住。她端着一盏灯，站在裴照身后，声音很轻：“官爷，井底湿，下去容易，上来难。”

裴照回头的一瞬，阿棠把灯往井里一丢。火在雨里灭得很快，但那一瞬的黑足够沈砚抓住井绳。

他翻上井口时，阿棠已经把后门推开。

“走吧。”她说，“别回头。”

沈砚看了她一眼。雨声太大，他没能说出一句完整的话。

他走进雨里。身后，裴照在井边捡起一枚被水泡旧的剑穗，脸色一点点沉下去。
"""


def _params(chapters: int = 1) -> ProjectParams:
    return ProjectParams(chapters=chapters, length="short", search=False)


def _record(payload: dict) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = ROOT / "docs" / "verification" / f"smoke_real_{stamp}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def run_wish(settings: Settings, args: argparse.Namespace) -> dict:
    project = Project.create(
        mode="wish",
        brief=args.brief or "写一个 800 字短篇：一个女孩在雨夜便利店门口遇到一只湿透的猫，把它带回家。风格温暖，结局圆满。",
        params=_params(args.chapters),
        base_root=Path(settings.data_root) / "projects",
    )
    started = time.time()
    result = WishPipeline(
        project,
        LiveBackend.from_settings(settings),
        tools=build_registry(settings) if not args.no_search else None,
        secrets=(settings.main_api_key,),
        accept_warnings=args.accept_warnings,
        max_revision_rounds=2,
    ).run(None, _params(args.chapters))
    return {
        "mode": "wish",
        "project_id": project.data["id"],
        "status": result.status,
        "quality": {"verdict": result.quality.get("verdict"), "score": result.quality.get("score")},
        "chapters": result.chapters,
        "cost": project.data.get("cost"),
        "seconds": round(time.time() - started, 1),
        "output": "manuscript/full.md",
    }


def run_continue(settings: Settings, args: argparse.Namespace) -> dict:
    original = SAMPLE
    if args.original_file:
        original = Path(args.original_file).read_text(encoding="utf-8")
    project = Project.create(
        mode="continue",
        brief="续写",
        params=_params(1),
        base_root=Path(settings.data_root) / "projects",
        original_text=original,
    )
    started = time.time()
    result = ContinuationPipeline(
        project,
        LiveBackend.from_settings(settings),
        params=_params(1),
        direction=args.direction or "延续原文氛围，优先回收未解线索，结局偏释然",
        accept_warnings=args.accept_warnings,
        max_revision_rounds=1,
        secrets=(settings.main_api_key,),
    ).run()
    return {
        "mode": "continue",
        "project_id": project.data["id"],
        "status": result.status,
        "quality": {"verdict": result.quality.get("verdict"), "score": result.quality.get("score")},
        "original_chars": result.analysis["chars"],
        "chapters": result.chapters,
        "cost": project.data.get("cost"),
        "seconds": round(time.time() - started, 1),
        "output": "continuation/full.md",
    }


def run_vn(settings: Settings, args: argparse.Namespace) -> dict:
    if args.project:
        project = Project.load(args.project, base_root=Path(settings.data_root) / "projects")
    else:
        novel = SAMPLE_NOVEL
        if args.novel_file:
            novel = Path(args.novel_file).read_text(encoding="utf-8")
        elif args.novel:
            novel = str(args.novel)
        project = Project.create(
            mode="vn",
            brief="根据完整小说改编视觉小说",
            params=_params(1),
            base_root=Path(settings.data_root) / "projects",
            original_text=novel,
        )
    started = time.time()
    result = VNMode(
        project,
        LiveBackend.from_settings(settings),
        settings=settings,
        mock=False,
        tier=args.tier,
        voice_mode=args.voice,
        art_mock=False if any(
            settings.public().get("image", {}).get(key)
            for key in ("configured", "gpt_configured", "ark_configured")
        ) else True,
        voice_mock=False if settings.voice_api_key else True,
        tools=build_registry(settings) if not args.no_search else None,
        secrets=(settings.main_api_key,),
        params=_params(1),
    ).run()
    return {
        "mode": "vn",
        "project_id": project.data["id"],
        "status": result.status,
        "scenes": result.build["stats"]["scenes"],
        "dialogue": result.build["stats"]["dialogue"],
        "art": result.art["count"],
        "voice": len(result.voice.get("items", [])),
        "verify": result.verify,
        "cost": project.data.get("cost"),
        "seconds": round(time.time() - started, 1),
        "output": result.build["index"],
        "play": f"/vn/{project.data['id']}/index.html",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="星辰织影 P5 真实冒烟")
    parser.add_argument("--mode", choices=("wish", "continue", "vn", "all"), default="all")
    parser.add_argument("--project", help="VN 模式复用已有项目")
    parser.add_argument("--brief", default="")
    parser.add_argument("--direction", default="")
    parser.add_argument("--original-file", type=Path)
    parser.add_argument("--novel", default="")
    parser.add_argument("--novel-file", type=Path)
    parser.add_argument("--chapters", type=int, default=1)
    parser.add_argument("--tier", choices=("preview", "standard", "full"), default="preview")
    parser.add_argument("--voice", choices=("off", "key", "full"), default="key")
    parser.add_argument("--no-search", action="store_true", default=True)
    parser.add_argument("--accept-warnings", action="store_true", default=True)
    args = parser.parse_args(argv)

    try:
        settings = Settings.load()
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    if settings.mock:
        print("当前 Settings.mock=True；请用非 Mock 配置运行。", file=sys.stderr)
        return 2

    modes = ["wish", "continue", "vn"] if args.mode == "all" else [args.mode]
    records = []
    failed = False
    for mode in modes:
        started = time.time()
        print(f"→ {mode} ...", flush=True)
        try:
            if mode == "wish":
                record = run_wish(settings, args)
            elif mode == "continue":
                record = run_continue(settings, args)
            else:
                record = run_vn(settings, args)
            record["ok"] = True
            print(f"  ok · {record.get('project_id')} · {record.get('seconds')}s", flush=True)
        except (PipelineError, ContinuationError, ProjectError, ConfigError, Exception) as exc:  # noqa: BLE001
            failed = True
            record = {
                "mode": mode,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "seconds": round(time.time() - started, 1),
            }
            print(f"  fail · {record['error']}", file=sys.stderr, flush=True)
        records.append(record)
    payload = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mock": settings.mock,
        "models": {
            "main": settings.main_model,
            "image": settings.public().get("image", {}).get("model"),
            "voice": settings.voice_model_1,
        },
        "records": records,
        "ok": not failed,
    }
    target = _record(payload)
    print(f"证据：{target}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
