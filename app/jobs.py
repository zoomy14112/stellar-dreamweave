"""后台任务与 SSE 事件：每个项目同一时间只跑一个创作任务。"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from studio.ids import now_iso
from studio.memory.project import Project, ProjectError
from studio.pipeline.cancel import PipelineCancelled


def _projects_root(settings: Any) -> Path:
    return Path(settings.data_root) / "projects"


@dataclass
class Job:
    project_id: str
    kind: str
    thread: threading.Thread
    cancel_event: threading.Event = field(default_factory=threading.Event)
    status: str = "running"
    started_at: str = field(default_factory=now_iso)
    error: str = ""


class JobManager:
    def __init__(self, settings: Any, *, mock: bool = False) -> None:
        self.settings = settings
        self.mock = bool(mock)
        self._jobs: dict[str, Job] = {}
        self._subscribers: dict[str, list[queue.Queue]] = {}
        self._lock = threading.RLock()

    def update_settings(self, settings: Any) -> None:
        with self._lock:
            self.settings = settings
            self.mock = bool(getattr(settings, "mock", self.mock))

    def running(self, project_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(project_id)
            return bool(job and job.status == "running" and job.thread.is_alive())

    def jobs(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                key: {
                    "kind": value.kind,
                    "status": value.status,
                    "started_at": value.started_at,
                    "error": value.error,
                }
                for key, value in self._jobs.items()
            }

    def subscribe(self, project_id: str) -> queue.Queue:
        channel: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.setdefault(project_id, []).append(channel)
        return channel

    def unsubscribe(self, project_id: str, channel: queue.Queue) -> None:
        with self._lock:
            items = self._subscribers.get(project_id) or []
            if channel in items:
                items.remove(channel)
            if not items:
                self._subscribers.pop(project_id, None)

    def _publish(self, project_id: str, event: dict[str, Any]) -> None:
        payload = {"time": now_iso(), **event}
        try:
            project = Project.load(project_id, base_root=_projects_root(self.settings))
            project.append_event(payload)
        except (ProjectError, OSError):
            pass
        with self._lock:
            channels = list(self._subscribers.get(project_id) or [])
        for channel in channels:
            try:
                channel.put_nowait(payload)
            except queue.Full:
                pass

    def cancel(self, project_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(project_id)
            if not job or job.status != "running":
                return False
            job.cancel_event.set()
            return True

    def start(
        self,
        project_id: str,
        kind: str,
        runner: Callable[[threading.Event], dict[str, Any] | None],
    ) -> bool:
        with self._lock:
            existing = self._jobs.get(project_id)
            if existing and existing.status == "running" and existing.thread.is_alive():
                return False
            cancel_event = threading.Event()
            thread = threading.Thread(
                target=self._run,
                args=(project_id, kind, runner, cancel_event),
                name=f"stellar-{kind}-{project_id}",
                daemon=True,
            )
            self._jobs[project_id] = Job(
                project_id=project_id,
                kind=kind,
                thread=thread,
                cancel_event=cancel_event,
            )
        self._publish(
            project_id,
            {"type": "job", "kind": kind, "status": "started", "message": f"{kind} 开始"},
        )
        thread.start()
        return True

    def _run(
        self,
        project_id: str,
        kind: str,
        runner: Callable[[threading.Event], dict[str, Any] | None],
        cancel_event: threading.Event,
    ) -> None:
        try:
            result = runner(cancel_event)
            status = "cancelled" if cancel_event.is_set() else "done"
            self._set_job(project_id, status)
            if status == "cancelled":
                try:
                    project = Project.load(project_id, base_root=_projects_root(self.settings))
                    project.set_status("cancelled")
                    project.update_stage(kind, "cancelled", message="用户取消")
                except (ProjectError, OSError):
                    pass
            self._publish(
                project_id,
                {
                    "type": "done" if status == "done" else "cancelled",
                    "kind": kind,
                    "status": status,
                    "outputs": result or {},
                },
            )
        except PipelineCancelled as exc:
            self._set_job(project_id, "cancelled", str(exc))
            try:
                project = Project.load(project_id, base_root=_projects_root(self.settings))
                project.set_status("cancelled")
                project.update_stage(exc.stage or kind, "cancelled", message="用户取消")
            except (ProjectError, OSError):
                pass
            self._publish(
                project_id,
                {"type": "cancelled", "kind": kind, "status": "cancelled", "message": "任务已取消"},
            )
        except Exception as exc:  # noqa: BLE001 - 后台任务错误通过事件返回
            self._set_job(project_id, "failed", str(exc))
            self._publish(
                project_id,
                {
                    "type": "error",
                    "kind": kind,
                    "status": "failed",
                    "code": type(exc).__name__,
                    "message": str(exc)[:500],
                },
            )

    def _set_job(self, project_id: str, status: str, error: str = "") -> None:
        with self._lock:
            job = self._jobs.get(project_id)
            if job:
                job.status = status
                job.error = error

    def wait(self, project_id: str, timeout: float = 30.0) -> bool:
        with self._lock:
            job = self._jobs.get(project_id)
        if not job:
            return True
        job.thread.join(timeout=timeout)
        return not job.thread.is_alive()
