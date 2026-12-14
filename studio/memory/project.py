"""项目工作区：project.json、圣经、正文、审查、质量与日志。

P1 只做单进程/单项目；检查点与原子写先落下来，完整恢复在 P2。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from studio.contracts import Bible, ChapterDraft, ChapterPlan, Review
from studio.ids import new_project_id, now_iso

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECTS_ROOT = REPO_ROOT / "data" / "projects"


class ProjectError(RuntimeError):
    pass


def _safe_join(root: Path, relative: str | Path) -> Path:
    raw = str(relative).replace("\\", "/")
    if not raw or raw.startswith("/") or "\x00" in raw:
        raise ProjectError(f"非法项目路径：{relative!r}")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ProjectError(f"非法项目路径：{relative!r}")
    path = (root / Path(*parts)).resolve()
    root_resolved = root.resolve()
    if path != root_resolved and root_resolved not in path.parents:
        raise ProjectError(f"项目路径越界：{relative!r}")
    return path


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Project:
    def __init__(self, root: Path, data: dict[str, Any]) -> None:
        self.root = Path(root)
        self.data = data
        self._lock = threading.RLock()

    # -- 构造/加载 -----------------------------------------------------
    @classmethod
    def create(
        cls,
        *,
        mode: str,
        brief: str,
        params: Any,
        title: str | None = None,
        base_root: Path | None = None,
        original_text: str | None = None,
    ) -> "Project":
        base = Path(base_root) if base_root is not None else PROJECTS_ROOT
        project_id = new_project_id(mode)
        root = base / project_id
        root.mkdir(parents=True, exist_ok=False)
        for child in (
            "input", "bible", "manuscript", "drafts/rejected",
            "review", "state", "logs", "exports", "continuation",
            "assets/backgrounds", "assets/characters", "assets/cg",
            "assets/audio", "vn/assets",
        ):
            (root / child).mkdir(parents=True, exist_ok=True)

        params_dict = params.to_dict() if hasattr(params, "to_dict") else dict(params or {})
        explicit_title = str(title or "").strip()
        data: dict[str, Any] = {
            "schema_version": 1,
            "id": project_id,
            "title": explicit_title or "未命名",
            "title_source": "user" if explicit_title else "auto",
            "mode": mode,
            "status": "created",
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "rev": 1,
            "params": params_dict,
            "stages": {},
            "artifacts": {},
            "cost": {"text_calls": 0, "images": 0, "tts_chars": 0, "searches": 0},
            "flags": {"stale": [], "forced_accepts": []},
            "quality": None,
        }
        project = cls(root, data)
        project.write_text("input/brief.md", str(brief or "").strip() + "\n")
        if original_text is not None:
            frozen = str(original_text)
            project.write_text("input/original.txt", frozen)
            project.write_text("manuscript/original.md", frozen)
            data["source"] = {
                "kind": "original",
                "chars": len(frozen),
                "sha256": hashlib.sha256(frozen.encode("utf-8")).hexdigest(),
            }
        project.write_json("input/params.json", params_dict)
        project.write_json(
            "state/story_state.json",
            {
                "schema_version": 1,
                "chapter": None,
                "chapters": [],
                "facts": [],
                "threads": [],
                "character_states": {},
            },
        )
        project.save()
        return project

    @classmethod
    def load(cls, project_id: str, *, base_root: Path | None = None) -> "Project":
        base = Path(base_root) if base_root is not None else PROJECTS_ROOT
        root = base / project_id
        path = root / "project.json"
        if not path.is_file():
            raise ProjectError(f"项目不存在：{project_id}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProjectError(f"读取项目失败：{exc}") from exc
        if not isinstance(data, dict):
            raise ProjectError("project.json 不是 JSON 对象")
        return cls(root, data)

    @classmethod
    def list_projects(cls, *, base_root: Path | None = None) -> list[dict[str, Any]]:
        base = Path(base_root) if base_root is not None else PROJECTS_ROOT
        if not base.is_dir():
            return []
        summaries: list[dict[str, Any]] = []
        for child in sorted(base.iterdir(), reverse=True):
            path = child / "project.json"
            if not child.is_dir() or not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            summaries.append(
                {
                    "id": data.get("id", child.name),
                    "title": data.get("title", "未命名"),
                    "mode": data.get("mode", ""),
                    "status": data.get("status", ""),
                    "created_at": data.get("created_at", ""),
                    "updated_at": data.get("updated_at", ""),
                    "score": (data.get("quality") or {}).get("score"),
                }
            )
        return summaries

    # -- 保存 ----------------------------------------------------------
    def save(self) -> None:
        with self._lock:
            self.data["updated_at"] = now_iso()
            self.data["rev"] = int(self.data.get("rev", 1)) + 1
            _write_atomic(
                self.root / "project.json",
                json.dumps(self.data, ensure_ascii=False, indent=2) + "\n",
            )

    def set_status(self, status: str) -> None:
        self.data["status"] = status
        self.save()

    def set_title(self, title: str, *, source: str | None = None) -> None:
        if source:
            self.data["title_source"] = str(source)
        self.data["title"] = str(title or "未命名")
        self.save()

    def update_stage(
        self,
        name: str,
        status: str,
        *,
        progress: float | None = None,
        message: str = "",
    ) -> None:
        stages = self.data.setdefault("stages", {})
        stage = dict(stages.get(name, {}))
        if status == "running" and "started_at" not in stage:
            stage["started_at"] = now_iso()
        stage["status"] = status
        if progress is not None:
            stage["progress"] = round(float(progress), 4)
        if message:
            stage["message"] = message
        if status in {"done", "failed", "needs_user"}:
            stage["ended_at"] = now_iso()
        stages[name] = stage
        self.save()

    def add_cost(self, kind: str, amount: int | float = 1) -> None:
        costs = self.data.setdefault("cost", {})
        costs[kind] = costs.get(kind, 0) + amount
        self.save()

    def set_artifact(self, name: str, relative: str) -> None:
        self.data.setdefault("artifacts", {})[name] = relative
        self.save()

    def record_error(self, stage: str, message: str) -> None:
        self.data.setdefault("flags", {})["error"] = {"stage": stage, "message": message}
        self.update_stage(stage, "failed", message=message)
        self.set_status("failed")

    # -- 文件读写 ------------------------------------------------------
    def path(self, relative: str | Path) -> Path:
        return _safe_join(self.root, relative)

    def write_text(self, relative: str | Path, text: str) -> Path:
        path = self.path(relative)
        _write_atomic(path, str(text))
        return path

    def read_text(self, relative: str | Path) -> str:
        return self.path(relative).read_text(encoding="utf-8")

    def write_json(self, relative: str | Path, value: Any) -> Path:
        path = self.path(relative)
        _write_atomic(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        return path

    def write_bytes(self, relative: str | Path, data: bytes) -> Path:
        path = self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            temp.write_bytes(bytes(data))
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def read_json(self, relative: str | Path, default: Any = None) -> Any:
        path = self.path(relative)
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def append_event(self, event: dict[str, Any]) -> None:
        self.append_jsonl("events.jsonl", event)

    def load_events(self, limit: int | None = None) -> list[dict[str, Any]]:
        path = self.path("events.jsonl")
        if not path.is_file():
            return []
        items: list[dict[str, Any]] = []
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    items.append(value)
        except OSError:
            return []
        return items[-limit:] if limit else items

    def append_jsonl(self, relative: str | Path, event: dict[str, Any]) -> None:
        path = self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False, default=str)
        with self._lock:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    # -- 圣经/大纲 -----------------------------------------------------
    def save_bible(self, bible: Bible) -> Bible:
        # 用户显式命名时，项目名与圣经标题都以用户输入为准；
        # 圣经标题仍会原样落盘，避免前端/导出读到自动总结的名字。
        if self.data.get("title_source") == "user":
            user_title = str(self.data.get("title") or "").strip()
            if user_title:
                bible.title = user_title
        self.write_json("bible/bible.json", bible.to_dict())
        self.write_json("bible/world.json", bible.world)
        self.write_json("bible/characters.json", bible.characters)
        self.write_json("bible/style.json", bible.style)
        self.write_json("bible/rules.json", bible.rules)
        self.write_json("outline.json", bible.outline)
        self.set_artifact("bible", "bible/bible.json")
        self.set_artifact("outline", "outline.json")
        # 用户显式设置的项目名优先；只有自动命名时才用圣经标题覆盖。
        if self.data.get("title_source", "auto") != "user":
            self.set_title(bible.title, source="auto")
        return bible

    def load_bible(self) -> Bible:
        value = self.read_json("bible/bible.json")
        if not isinstance(value, dict):
            raise ProjectError("圣经尚未生成")
        return Bible.from_dict(value)

    # -- 章节 ----------------------------------------------------------
    def chapter_path(self, index: int) -> str:
        return f"manuscript/chapter_{index:02d}.md"

    def save_chapter(self, index: int, plan: ChapterPlan, draft: ChapterDraft) -> Path:
        title = f"## 第{index}章 {plan.title}".strip()
        path = self.write_text(self.chapter_path(index), f"{title}\n\n{draft.text.strip()}\n")
        self.write_json(
            f"manuscript/chapter_{index:02d}.meta.json",
            {"id": plan.id, "title": plan.title, "meta": draft.meta},
        )
        self.set_artifact(f"chapter_{index:02d}", self.chapter_path(index))
        return path

    def save_rejected(self, index: int, chapter_id: str, round_no: int, text: str) -> Path:
        return self.write_text(
            f"drafts/rejected/{chapter_id}_round{round_no}.md",
            str(text),
        )

    def save_review(self, artifact_id: str, review: Review, *, round_no: int) -> None:
        self.write_json(f"review/{artifact_id}.json", review.to_dict())
        self.append_jsonl(
            "review/issues.jsonl",
            {
                "time": now_iso(),
                "artifact_id": artifact_id,
                "round": round_no,
                "review": review.to_dict(),
            },
        )

    def assemble_manuscript(self, bible: Bible, chapters: list[tuple[ChapterPlan, ChapterDraft]]) -> Path:
        manuscript_title = (
            str(self.data.get("title") or "").strip()
            if self.data.get("title_source") == "user"
            else bible.title
        )
        parts = [f"# {manuscript_title or bible.title}", ""]
        for index, (plan, draft) in enumerate(chapters, 1):
            parts.append(f"## 第{index}章 {plan.title}".strip())
            parts.append("")
            parts.append(draft.text.strip())
            parts.append("")
        path = self.write_text("manuscript/full.md", "\n".join(parts).strip() + "\n")
        self.set_artifact("manuscript", "manuscript/full.md")
        return path

    # -- 状态/质量/上下文 ----------------------------------------------
    def update_story_state(
        self,
        *,
        chapter_id: str,
        summary: str,
        tail: str,
        meta: dict[str, Any],
    ) -> dict[str, Any]:
        state = self.read_json("state/story_state.json", {}) or {}
        chapters = list(state.get("chapters", []))
        chapters.append(
            {
                "id": chapter_id,
                "summary": summary,
                "tail": tail[-1200:],
            }
        )
        facts = list(state.get("facts", []))
        for fact in meta.get("facts", []) or []:
            if isinstance(fact, dict) and fact.get("statement"):
                fact = dict(fact)
                fact.setdefault("source", chapter_id)
                facts.append(fact)
        threads = list(state.get("threads", []))
        for thread in meta.get("open_threads", []) or []:
            item = {"id": f"T-{len(threads) + 1:03d}", "status": "open", "note": str(thread)}
            threads.append(item)
        state.update(
            {
                "chapter": chapter_id,
                "chapters": chapters,
                "facts": facts,
                "threads": threads,
            }
        )
        self.write_json("state/story_state.json", state)
        return state

    def load_story_state(self) -> dict[str, Any]:
        return self.read_json("state/story_state.json", {}) or {}

    def record_decision(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """把用户/系统的关键决定写入 state/decisions.json，供质量报告与检查器读取。"""
        data = self.read_json("state/decisions.json", {"schema_version": 1, "decisions": []})
        if not isinstance(data, dict):
            data = {"schema_version": 1, "decisions": []}
        decisions = data.get("decisions")
        if not isinstance(decisions, list):
            decisions = []
            data["decisions"] = decisions
        record = {"time": now_iso(), "kind": kind, **dict(payload or {})}
        decisions.append(record)
        self.write_json("state/decisions.json", data)
        return record

    def load_decisions(self) -> list[dict[str, Any]]:
        data = self.read_json("state/decisions.json", {"decisions": []}) or {}
        decisions = data.get("decisions") if isinstance(data, dict) else []
        return [item for item in decisions or [] if isinstance(item, dict)]

    def save_quality(self, value: dict[str, Any], markdown: str | None = None) -> None:
        self.write_json("quality.json", value)
        if markdown is not None:
            self.write_text("quality.md", markdown)
        self.data["quality"] = {
            "verdict": value.get("verdict"),
            "score": value.get("score"),
        }
        self.set_artifact("quality", "quality.json")
        self.save()

    def save_context_manifest(self, run_id: str, manifest: dict[str, Any]) -> None:
        self.write_json(f"logs/context_{run_id}.json", manifest)

    # -- 日志 ----------------------------------------------------------
    def log_path(self, date: str | None = None) -> Path:
        day = date or datetime.now().strftime("%Y%m%d")
        return self.path(f"logs/agent-{day}.jsonl")

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.data.get("id"),
            "title": self.data.get("title"),
            "mode": self.data.get("mode"),
            "status": self.data.get("status"),
            "root": str(self.root),
            "stages": self.data.get("stages", {}),
            "artifacts": self.data.get("artifacts", {}),
            "cost": self.data.get("cost", {}),
            "quality": self.data.get("quality"),
        }
