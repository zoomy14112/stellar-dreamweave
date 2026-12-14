"""本地 HTTP 服务：静态前端、JSON API、SSE 进度与项目文件。"""

from __future__ import annotations

import base64
import json
import logging
import queue
import subprocess
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from app.errors import ApiError, error_payload, new_request_id
from app.jobs import JobManager
from app.routes import (
    STATIC_PREFIXES,
    apply_env,
    content_type_for,
    create_project,
    delete_project,
    export_project,
    get_profile,
    health_payload,
    list_projects,
    preview_env,
    profiles_payload,
    project_bible,
    project_chat,
    project_context,
    project_context_manifest,
    project_cost,
    project_decisions,
    project_manuscript,
    project_quality,
    project_sources,
    project_summary,
    project_vn,
    save_bible,
    save_chapter,
    save_profile,
    save_settings,
    settings_payload,
    skills_payload,
    start_job,
    styles_payload,
    test_connections,
)
from app.security import SecurityError, safe_join
from app.settings import ConfigError, Settings
from studio.agents.producer import Producer
from studio.agents.roles import SupervisorAgent
from studio.contracts import ChapterDraft, ChapterPlan
from studio.llm.backend import LiveBackend, MockBackend
from studio.logging import AgentLogger
from studio.memory.clarification import build_submission, load_clarification
from studio.memory.project import Project, ProjectError
from studio.skills_loader import SkillError, load_all_skills
from studio.tools.art import ArtService
from studio.vn.builder import build_vn, export_zip

LOGGER = logging.getLogger("stellar.server")

CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

MAX_JSON_BYTES = 8 * 1024 * 1024


def _project_root(settings: Settings) -> Path:
    return Path(settings.data_root) / "projects"


class AppHandler(BaseHTTPRequestHandler):
    server_version = "StellarDreamweave/0.5"
    protocol_version = "HTTP/1.1"

    settings: Settings
    mock: bool = False
    web_root: Path

    # -- 请求入口 ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        self._handle(head=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(head=True)

    def do_POST(self) -> None:  # noqa: N802
        self._handle_write("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle_write("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle_write("DELETE")

    def _handle(self, *, head: bool) -> None:
        request_id = new_request_id()
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path or "/")
            query = parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json(
                    200,
                    health_payload(
                        self.settings,
                        mock=self.mock,
                        port=int(self.server.server_address[1]),
                    ),
                    head=head,
                )
                return
            if path == "/api/projects":
                self._send_json(
                    200, {"ok": True, "data": list_projects(self.settings)}, head=head
                )
                return
            if path.startswith("/api/projects/"):
                if self._handle_project_get(path, query=query, head=head):
                    return
            if path == "/api/skills":
                self._send_json(200, {"ok": True, "data": skills_payload()}, head=head)
                return
            if path == "/api/styles":
                self._send_json(200, {"ok": True, "data": styles_payload()}, head=head)
                return
            if path == "/api/profiles":
                self._send_json(
                    200, {"ok": True, "data": profiles_payload(self.settings)}, head=head
                )
                return
            if path.startswith("/api/profiles/"):
                profile_id = path[len("/api/profiles/") :].strip("/")
                self._send_json(
                    200,
                    {"ok": True, "data": get_profile(self.settings, profile_id)},
                    head=head,
                )
                return
            if path == "/api/settings":
                self._send_json(
                    200, {"ok": True, "data": settings_payload(self.settings)}, head=head
                )
                return
            if path.startswith("/api/"):
                raise ApiError("NOT_FOUND", f"未知 API：{path}", status=404)

            if path in {"/", "/index.html"}:
                self._serve_static("index.html", head=head)
                return
            if path in {"/inspect", "/inspect.html"}:
                self._serve_static("inspect.html", head=head)
                return
            if path == "/favicon.ico":
                self._send_bytes(204, b"", "image/x-icon", head=head)
                return
            if path.startswith("/vn/"):
                self._serve_vn(path, head=head)
                return
            if path.startswith(STATIC_PREFIXES):
                self._serve_static(path.lstrip("/"), head=head)
                return
            raise ApiError("NOT_FOUND", "页面不存在", status=404)
        except SecurityError:
            self._send_json(
                404, error_payload("NOT_FOUND", "文件不存在", request_id=request_id), head=head
            )
        except ApiError as exc:
            self._send_json(
                exc.status,
                error_payload(exc.code, exc.message, hint=exc.hint, request_id=request_id),
                head=head,
            )
        except Exception:  # noqa: BLE001
            LOGGER.exception("未处理异常 path=%s request_id=%s", self.path, request_id)
            self._send_json(
                500,
                error_payload(
                    "INTERNAL_ERROR", "服务器内部错误", hint="查看服务端日志", request_id=request_id
                ),
                head=head,
            )

    def _handle_write(self, method: str) -> None:
        request_id = new_request_id()
        try:
            path = unquote(urlparse(self.path).path or "/")
            if method == "POST":
                self._post(path)
            elif method == "PUT":
                self._put(path)
            elif method == "DELETE":
                self._delete(path)
            else:
                raise ApiError("METHOD_NOT_ALLOWED", "不支持的方法", status=405)
        except SecurityError:
            self._send_json(404, error_payload("NOT_FOUND", "文件不存在", request_id=request_id))
        except ApiError as exc:
            self._send_json(
                exc.status,
                error_payload(exc.code, exc.message, hint=exc.hint, request_id=request_id),
            )
        except ConfigError as exc:
            self._send_json(400, error_payload("CONFIG_ERROR", str(exc), request_id=request_id))
        except Exception:  # noqa: BLE001
            LOGGER.exception("写请求异常 method=%s path=%s request_id=%s", method, self.path, request_id)
            self._send_json(
                500,
                error_payload(
                    "INTERNAL_ERROR", "服务器内部错误", hint="查看服务端日志", request_id=request_id
                ),
            )

    # -- 项目读 API ----------------------------------------------------
    def _handle_project_get(self, path: str, *, query: dict[str, list[str]], head: bool) -> bool:
        parts = [part for part in path.strip("/").split("/") if part]
        if len(parts) < 3:
            raise ApiError("NOT_FOUND", "项目 API 路径不合法", status=404)
        project_id = parts[2]
        sub = parts[3] if len(parts) > 3 else ""
        if len(parts) >= 5 and parts[3] == "files":
            relative = "/".join(parts[4:])
            self._serve_project_file(project_id, relative, head=head)
            return True
        if sub == "":
            data = project_summary(self.settings, project_id)
        elif sub == "context":
            if len(parts) > 4:
                data = project_context_manifest(self.settings, project_id, parts[4])
            else:
                data = project_context(self.settings, project_id)
        elif sub == "quality":
            data = project_quality(self.settings, project_id)
        elif sub == "manuscript":
            data = project_manuscript(self.settings, project_id)
        elif sub == "chat":
            data = project_chat(self.settings, project_id)
        elif sub == "decisions":
            data = project_decisions(self.settings, project_id)
        elif sub == "bible":
            data = project_bible(self.settings, project_id)
        elif sub == "cost":
            data = project_cost(self.settings, project_id)
        elif sub == "sources":
            data = project_sources(self.settings, project_id)
        elif sub == "vn" and len(parts) > 4 and parts[4] == "play":
            self._redirect(f"/vn/{project_id}/index.html")
            return True
        elif sub == "vn":
            data = project_vn(self.settings, project_id)
        elif sub == "events":
            self._handle_events(project_id, query=query, head=head)
            return True
        else:
            raise ApiError("NOT_FOUND", f"未知项目 API：{path}", status=404)
        self._send_json(200, {"ok": True, "data": data}, head=head)
        return True

    def _handle_events(self, project_id: str, *, query: dict[str, list[str]], head: bool) -> None:
        if head or str((query.get("stream") or ["0"])[0]).lower() not in {"1", "true", "yes"}:
            project = self._load_project(project_id)
            self._send_json(
                200,
                {"ok": True, "data": {"project_id": project_id, "events": project.load_events(300)}},
                head=head,
            )
            return
        self._stream_events(project_id)

    def _stream_events(self, project_id: str) -> None:
        project = self._load_project(project_id)
        jobs: JobManager = self.server.jobs
        channel = jobs.subscribe(project_id)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()

        def chunk(payload: str) -> None:
            data = payload.encode("utf-8")
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
            self.wfile.flush()

        def send_event(event: dict[str, Any], *, replay: bool = False) -> None:
            payload = dict(event)
            if replay:
                payload["replay"] = True
            chunk("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n")

        terminal = {"done", "error", "cancelled"}
        try:
            history = project.load_events(120)
            for event in history:
                send_event(event, replay=True)
            if any(event.get("type") in terminal for event in history) and not jobs.running(project_id):
                return
            deadline = time.monotonic() + 60 * 30
            while time.monotonic() < deadline:
                try:
                    event = channel.get(timeout=12)
                except queue.Empty:
                    chunk(": heartbeat\n\n")
                    if not jobs.running(project_id):
                        # 再等一小会儿，避免任务刚结束时的竞态
                        try:
                            event = channel.get(timeout=2)
                        except queue.Empty:
                            break
                    continue
                send_event(event)
                if event.get("type") in terminal:
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            jobs.unsubscribe(project_id, channel)
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except OSError:
                pass

    # -- 写 API --------------------------------------------------------
    def _post(self, path: str) -> None:
        body = self._json_body()
        if path == "/api/projects":
            try:
                project = create_project(self.settings, body)
            except ValueError as exc:
                raise ApiError("BAD_PROJECT", str(exc), status=400) from exc
            kind = str(project.data.get("mode") or "wish")
            options = dict(project.data.get("options") or {})
            options.update(
                {
                    key: body.get(key)
                    for key in ("direction", "tier", "voice", "director_llm", "assume_defaults", "params", "accept_warnings")
                    if key in body
                }
            )
            should_start = bool(body.get("start", True))
            if should_start:
                project.set_status("running")
            started = should_start and start_job(
                self.settings, self.mock, str(project.data["id"]), kind, options, self.server.jobs
            )
            if not started and should_start:
                project.set_status("created")
            self._send_json(
                201,
                {
                    "ok": True,
                    "data": {
                        "project": project_summary(self.settings, str(project.data["id"]))["project"],
                        "started": started,
                    },
                },
            )
            return
        if path == "/api/settings/import-env":
            text = str(body.get("text") or "")
            if body.get("apply"):
                result = apply_env(self.settings, text)
                self._reload_settings()
                result["settings"] = self.settings.public_settings()
                self._send_json(200, {"ok": True, "data": result})
            else:
                self._send_json(200, {"ok": True, "data": preview_env(text)})
            return
        if path == "/api/settings/test":
            services = body.get("services") or ["text"]
            if not isinstance(services, list):
                raise ApiError("BAD_REQUEST", "services 必须是数组", status=400)
            self._send_json(
                200,
                {"ok": True, "data": test_connections(self.settings, services, mock=self.mock)},
            )
            return
        if path == "/api/uploads":
            self._send_json(200, {"ok": True, "data": self._upload(body)})
            return
        if path.startswith("/api/projects/"):
            self._post_project(path, body)
            return
        raise ApiError("NOT_FOUND", f"未知 API：{path}", status=404)

    def _post_project(self, path: str, body: dict[str, Any]) -> None:
        parts = [part for part in path.strip("/").split("/") if part]
        if len(parts) < 4:
            raise ApiError("NOT_FOUND", "项目 API 路径不合法", status=404)
        project_id = parts[2]
        action = parts[3]
        project = self._load_project(project_id)
        if action in {"start", "resume"}:
            kind = str(body.get("kind") or project.data.get("mode") or "wish")
            options = dict(project.data.get("options") or {})
            # 避免旧轮次的答案或提交快照从 options 里泄漏到新一轮。
            options.pop("clarification_submission", None)
            options.pop("clarification_answers", None)
            options.update(
                {
                    key: body.get(key)
                    for key in ("direction", "tier", "voice", "director_llm", "assume_defaults", "params", "accept_warnings")
                    if key in body
                }
            )
            answers = body.get("clarification_answers")
            if answers is not None and not isinstance(answers, dict):
                raise ApiError("BAD_ANSWERS", "clarification_answers 必须是对象", status=400)
            if answers:
                submission = build_submission(load_clarification(project), answers)
                if not submission["questions"]:
                    raise ApiError(
                        "NO_CLARIFICATION", "当前没有可提交的澄清问题", status=400
                    )
                options["clarification_submission"] = submission
                project.record_decision(
                    "clarification_submitted",
                    {
                        "round": submission["round"],
                        "questions": submission["questions"],
                        "answers": submission["answers"],
                    },
                )
            elif str(project.data.get("status") or "") == "needs_clarification":
                raise ApiError(
                    "CLARIFICATION_REQUIRED",
                    "请先在澄清卡中回答当前问题",
                    status=400,
                )
            previous_status = str(project.data.get("status") or "created")
            project.set_status("running")
            started = start_job(self.settings, self.mock, project_id, kind, options, self.server.jobs)
            if not started:
                project.set_status(previous_status)
                raise ApiError("JOB_RUNNING", "该项目已有任务在运行", status=409)
            self._send_json(200, {"ok": True, "data": {"started": True, "kind": kind}})
            return
        if action == "clarify":
            answers = body.get("answers") or body.get("clarification_answers") or {}
            if not isinstance(answers, dict):
                raise ApiError("BAD_ANSWERS", "answers 必须是对象", status=400)
            clarification = load_clarification(project)
            if not clarification.get("questions"):
                raise ApiError(
                    "NO_CLARIFICATION", "当前没有待回答的澄清问题", status=400
                )
            submission = build_submission(clarification, answers)
            project.record_decision(
                "clarification_submitted",
                {
                    "round": submission["round"],
                    "questions": submission["questions"],
                    "answers": submission["answers"],
                },
            )
            options = dict(project.data.get("options") or {})
            options.pop("clarification_answers", None)
            options["clarification_submission"] = submission
            previous_status = str(project.data.get("status") or "needs_clarification")
            project.set_status("running")
            started = start_job(
                self.settings, self.mock, project_id, str(project.data.get("mode") or "wish"),
                options, self.server.jobs,
            )
            if not started:
                project.set_status(previous_status)
            self._send_json(200, {"ok": True, "data": {"started": started}})
            return
        if action == "accept":
            if str(project.data.get("status") or "") != "needs_user":
                raise ApiError("NOT_AWAITING_REVIEW", "当前项目不在待决定状态", status=409)
            project.set_status("done")
            project.record_decision("user_accept", {"stage": "review"})
            self._send_json(200, {"ok": True, "data": {"accepted": True}})
            return
        if action == "regenerate":
            if str(project.data.get("status") or "") not in {"needs_user", "cancelled", "failed"}:
                raise ApiError("NOT_AWAITING_REVIEW", "当前项目不在可重新生成状态", status=409)
            options = dict(project.data.get("options") or {})
            options.pop("resume_script", None)
            options.pop("force_accept", None)
            previous_status = str(project.data.get("status") or "needs_user")
            project.set_status("running")
            started = start_job(
                self.settings,
                self.mock,
                project_id,
                str(project.data.get("mode") or "wish"),
                options,
                self.server.jobs,
            )
            if not started:
                project.set_status(previous_status)
                raise ApiError("JOB_RUNNING", "该项目已有任务在运行", status=409)
            self._send_json(200, {"ok": True, "data": {"started": True}})
            return
        if action == "stop":
            self.server.jobs.cancel(project_id)
            project.set_status("cancelled")
            project.record_decision("user_stop", {"stage": "review"})
            self._send_json(200, {"ok": True, "data": {"stopped": True}})
            return
        if action == "cancel":
            cancelled = self.server.jobs.cancel(project_id)
            self._send_json(200, {"ok": True, "data": {"cancelled": cancelled}})
            return
        if action == "chat":
            message = str(body.get("message") or "").strip()
            if not message:
                raise ApiError("BAD_MESSAGE", "消息不能为空", status=400)
            backend = MockBackend() if self.mock else LiveBackend.from_settings(self.settings)
            logger = AgentLogger(project.log_path(), secrets=(self.settings.main_api_key,))
            reply = Producer(project, backend, logger=logger).respond(
                message, temperature=float(body.get("temperature", 0.5))
            )
            self._send_json(200, {"ok": True, "data": {"reply": reply}})
            return
        if action == "export":
            result = export_project(self.settings, project_id, str(body.get("format") or "md"))
            result["download"] = f"/api/projects/{project_id}/files/{result['path']}"
            self._send_json(200, {"ok": True, "data": result})
            return
        if action == "vn" and len(parts) >= 7 and parts[4] == "assets" and parts[-1] == "retry":
            asset_id = "/".join(parts[5:-1])
            script = project.read_json("vn/script.json", None)
            if not isinstance(script, dict):
                raise ApiError("VN_NOT_READY", "视觉小说脚本尚未生成", status=400)
            try:
                bible = project.load_bible()
            except Exception:  # noqa: BLE001
                bible = None
            service = ArtService(self.settings, mock=self.mock)
            result = service.regenerate(project, script, bible, asset_id)
            # 单资产重绘后同步刷新 vn/ 资源副本，确保播放器立即看到新图。
            if project.path("vn/index.html").is_file():
                try:
                    build_vn(project, script)
                except Exception:  # noqa: BLE001 - 重绘成功但重建失败时仍返回资产结果
                    pass
            self._send_json(200, {"ok": True, "data": result})
            return
        if action == "vn" and len(parts) >= 5 and parts[4] == "accept":
            status = str(project.data.get("status") or "")
            if status not in {"awaiting_confirmation", "needs_user"}:
                raise ApiError(
                    "VN_NOT_AWAITING_DECISION",
                    "当前项目不在等待剧本决定的状态",
                    status=409,
                )
            if not isinstance(project.read_json("vn/script.json", None), dict):
                raise ApiError("VN_NOT_READY", "视觉小说剧本尚未生成", status=400)
            options = dict(project.data.get("options") or {})
            options.update(
                {key: body.get(key) for key in ("tier", "voice", "director_llm") if key in body}
            )
            options["resume_script"] = True
            options["force_accept"] = True
            project.set_status("running")
            started = start_job(
                self.settings,
                self.mock,
                project_id,
                "vn_build",
                options,
                self.server.jobs,
            )
            if not started:
                project.set_status(status)
                raise ApiError("JOB_RUNNING", "该项目已有任务在运行", status=409)
            self._send_json(200, {"ok": True, "data": {"started": True}})
            return
        if action == "vn" and len(parts) >= 5 and parts[4] == "regenerate":
            status = str(project.data.get("status") or "")
            if status not in {"awaiting_confirmation", "needs_user", "cancelled"}:
                raise ApiError(
                    "VN_NOT_AWAITING_DECISION",
                    "当前项目不在可重新生成剧本的状态",
                    status=409,
                )
            options = dict(project.data.get("options") or {})
            options.pop("resume_script", None)
            options.pop("force_accept", None)
            options.update(
                {key: body.get(key) for key in ("tier", "voice", "director_llm") if key in body}
            )
            # 重新生成剧本时移除旧播放器，避免新剧本尚未通过时前端仍打开旧构建。
            for relative in ("vn/index.html", "vn/index_single.html", "vn/build.json"):
                project.path(relative).unlink(missing_ok=True)
            project.set_status("running")
            started = start_job(
                self.settings,
                self.mock,
                project_id,
                "vn",
                options,
                self.server.jobs,
            )
            if not started:
                project.set_status(status)
                raise ApiError("JOB_RUNNING", "该项目已有任务在运行", status=409)
            self._send_json(200, {"ok": True, "data": {"started": True}})
            return
        if action == "vn" and len(parts) >= 5 and parts[4] == "stop":
            self.server.jobs.cancel(project_id)
            project.set_status("cancelled")
            project.record_decision("vn_user_stop", {"stage": "vn"})
            self._send_json(200, {"ok": True, "data": {"stopped": True}})
            return
        if action == "vn" and len(parts) >= 5 and parts[4] == "build":
            if str(project.data.get("status") or "") == "awaiting_confirmation":
                raise ApiError(
                    "VN_CONFIRM_REQUIRED",
                    "剧本尚未确认；请先查看并确认剧本",
                    status=409,
                )
            options = dict(project.data.get("options") or {})
            options.update({key: body.get(key) for key in ("tier", "voice", "director_llm") if key in body})
            # 已有确认剧本时，“重新构建”只重跑作画/配音/构建，不重新改编。
            options["resume_script"] = bool(
                isinstance(project.read_json("vn/script.json", None), dict)
            )
            previous_status = str(project.data.get("status") or "done")
            project.set_status("running")
            started = start_job(self.settings, self.mock, project_id, "vn_build", options, self.server.jobs)
            if not started:
                project.set_status(previous_status)
                raise ApiError("JOB_RUNNING", "该项目已有任务在运行", status=409)
            self._send_json(200, {"ok": True, "data": {"started": True}})
            return
        if action == "vn" and len(parts) >= 5 and parts[4] == "export":
            from studio.vn.builder import VNError

            try:
                target = export_zip(project)
            except VNError as exc:
                raise ApiError("VN_NOT_READY", str(exc), status=400) from exc
            relative = str(target.relative_to(project.root))
            self._send_json(
                200,
                {
                    "ok": True,
                    "data": {
                        "path": relative,
                        "download": f"/api/projects/{project_id}/files/{relative}",
                    },
                },
            )
            return
        if action == "manuscript" and len(parts) >= 6 and parts[5] == "review":
            self._send_json(
                200,
                {"ok": True, "data": self._review_chapter(project, parts[4])},
            )
            return
        raise ApiError("NOT_FOUND", f"未知项目操作：{path}", status=404)

    def _put(self, path: str) -> None:
        body = self._json_body()
        if path == "/api/settings":
            save_settings(self.settings, body)
            self._reload_settings()
            self._send_json(200, {"ok": True, "data": self.settings.public_settings()})
            return
        if path.startswith("/api/profiles/"):
            profile_id = path[len("/api/profiles/") :].strip("/")
            self._send_json(200, {"ok": True, "data": save_profile(self.settings, profile_id, body)})
            return
        if path.startswith("/api/projects/"):
            parts = [part for part in path.strip("/").split("/") if part]
            if len(parts) < 4:
                raise ApiError("NOT_FOUND", "项目 API 路径不合法", status=404)
            project_id, sub = parts[2], parts[3]
            if sub == "bible":
                self._send_json(200, {"ok": True, "data": save_bible(self.settings, project_id, body)})
                return
            if sub == "manuscript" and len(parts) >= 5:
                self._send_json(
                    200,
                    {"ok": True, "data": save_chapter(self.settings, project_id, parts[4], body)},
                )
                return
        raise ApiError("NOT_FOUND", f"未知 API：{path}", status=404)

    def _delete(self, path: str) -> None:
        if path.startswith("/api/projects/"):
            project_id = path[len("/api/projects/") :].strip("/").split("/")[0]
            if self.server.jobs.running(project_id):
                raise ApiError("JOB_RUNNING", "任务运行中，不能删除项目", status=409)
            self._send_json(200, {"ok": True, "data": delete_project(self.settings, project_id)})
            return
        raise ApiError("NOT_FOUND", f"未知 API：{path}", status=404)

    # -- 章节复审 ------------------------------------------------------
    def _review_chapter(self, project: Project, chapter: str) -> dict[str, Any]:
        name = str(chapter or "").strip().replace("\\", "/").split("/")[-1]
        if not name.startswith("chapter_") or not name.endswith(".md"):
            raise ApiError("BAD_CHAPTER", "章节名非法", status=400)
        path = project.path(f"manuscript/{name}")
        if not path.is_file():
            raise ApiError("CHAPTER_NOT_FOUND", "章节不存在", status=404)
        try:
            bible = project.load_bible()
        except Exception as exc:  # noqa: BLE001
            raise ApiError("BIBLE_MISSING", "项目缺少圣经，无法复审", status=400) from exc
        index = 0
        try:
            index = int(name.removeprefix("chapter_").removesuffix(".md"))
        except ValueError:
            pass
        plans = bible.chapter_plans()
        plan = plans[index - 1] if 0 < index <= len(plans) else ChapterPlan(
            id=name, title=name, goal="手动编辑章节复审"
        )
        raw = path.read_text(encoding="utf-8")
        lines = raw.splitlines()
        body = "\n".join(lines[2:]).strip() if len(lines) >= 2 and lines[0].startswith("##") else raw.strip()
        draft = ChapterDraft(text=body, meta={})
        analysis = project.read_json("continuation/analysis.json", {}) or {}
        pov = str((analysis if isinstance(analysis, dict) else {}).get("pov") or "")
        if not pov:
            pov = str((project.data.get("params") or {}).get("pov") or "")
        backend = MockBackend() if self.mock else LiveBackend.from_settings(self.settings)
        try:
            skills = load_all_skills()
            review = SupervisorAgent(
                skills["supervise"],
                backend,
                logger=AgentLogger(project.log_path(), secrets=(self.settings.main_api_key,)),
                project=project,
            ).review_chapter(bible, plan, draft, round_no=1, pov=pov)
        except SkillError as exc:
            raise ApiError("SKILL_ERROR", str(exc), status=500) from exc
        project.save_review(plan.id, review, round_no=1)
        project.record_decision(
            "chapter_review",
            {
                "chapter": name,
                "artifact_id": plan.id,
                "verdict": review.verdict,
                "score": review.score,
            },
        )
        return {"chapter": name, "review": review.to_dict()}

    # -- 设置重载 ------------------------------------------------------
    def _reload_settings(self) -> None:
        try:
            new = Settings.load(self.settings.env_file, environ={}, mock=self.mock)
        except ConfigError:
            raise
        new = replace(
            new,
            root=self.settings.root,
            data_root=self.settings.data_root,
            web_root=self.settings.web_root,
            docs_root=self.settings.docs_root,
        )
        self.settings = new
        type(self).settings = new
        self.server.jobs.update_settings(new)

    # -- 请求体 --------------------------------------------------------
    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > MAX_JSON_BYTES:
            raise ApiError("BODY_TOO_LARGE", "请求体过大", status=413)
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError("BAD_JSON", "请求体不是合法 JSON", status=400) from exc
        if not isinstance(value, dict):
            raise ApiError("BAD_JSON", "请求体必须是 JSON 对象", status=400)
        return value

    # -- 上传 ----------------------------------------------------------
    def _upload(self, body: dict[str, Any]) -> dict[str, Any]:
        filename = str(body.get("filename") or "upload.txt").replace("\\", "/").split("/")[-1]
        text = body.get("text")
        if isinstance(text, str):
            return {"filename": filename, "text": text, "kind": "text"}
        encoded = body.get("content_base64")
        if not isinstance(encoded, str) or not encoded.strip():
            raise ApiError("BAD_UPLOAD", "需要 text 或 content_base64", status=400)
        try:
            data = base64.b64decode(encoded.split(",", 1)[-1], validate=False)
        except Exception as exc:  # noqa: BLE001
            raise ApiError("BAD_UPLOAD", "base64 解码失败", status=400) from exc
        if len(data) > 20 * 1024 * 1024:
            raise ApiError("UPLOAD_TOO_LARGE", "上传超过 20 MB", status=413)
        suffix = Path(filename).suffix.lower()
        if suffix in {".txt", ".md", ".markdown"}:
            try:
                return {"filename": filename, "text": data.decode("utf-8"), "kind": "text"}
            except UnicodeDecodeError as exc:
                raise ApiError("BAD_ENCODING", "文本不是 UTF-8", status=400) from exc
        if data.startswith(b"%PDF") or suffix == ".pdf":
            return {"filename": filename, "text": self._pdf_text(data), "kind": "pdf"}
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            return {
                "filename": filename,
                "text": "",
                "kind": "image",
                "hint": "图片需要视觉模型或人工描述；当前版本请粘贴图片描述或使用 OCR。",
            }
        raise ApiError("UNSUPPORTED_UPLOAD", f"暂不支持的文件类型：{suffix}", status=415)

    @staticmethod
    def _pdf_text(data: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp:
            temp.write(data)
            name = temp.name
        try:
            result = subprocess.run(
                ["mutool", "draw", "-F", "txt", "-o", "-", name],
                capture_output=True,
                timeout=30,
                text=True,
            )
            if result.returncode != 0:
                raise ApiError(
                    "PDF_EXTRACT_FAILED",
                    "PDF 文本抽取失败；扫描版请手动粘贴或 OCR",
                    status=422,
                    hint=(result.stderr or "")[:200],
                )
            return result.stdout
        except FileNotFoundError as exc:
            raise ApiError("PDF_TOOL_MISSING", "未安装 mutool，无法抽取 PDF", status=501) from exc
        except subprocess.TimeoutExpired as exc:
            raise ApiError("PDF_TIMEOUT", "PDF 抽取超时", status=504) from exc
        finally:
            Path(name).unlink(missing_ok=True)

    # -- 文件 ----------------------------------------------------------
    def _load_project(self, project_id: str) -> Project:
        try:
            return Project.load(project_id, base_root=_project_root(self.settings))
        except ProjectError as exc:
            raise ApiError(
                "PROJECT_NOT_FOUND", f"项目不存在：{project_id}", status=404, hint=str(exc)
            ) from exc

    def _serve_project_file(self, project_id: str, relative: str, *, head: bool) -> None:
        project = self._load_project(project_id)
        try:
            path = project.path(relative)
        except ProjectError as exc:
            raise SecurityError(str(exc)) from exc
        if not path.is_file():
            raise SecurityError("文件不存在")
        self._serve_path(path, head=head, csp=False)

    def _serve_vn(self, path: str, *, head: bool) -> None:
        parts = [part for part in path.strip("/").split("/") if part]
        if len(parts) < 2:
            raise ApiError("NOT_FOUND", "视觉小说路径不合法", status=404)
        project_id = parts[1]
        relative = "/".join(parts[2:]) or "index.html"
        project = self._load_project(project_id)
        try:
            target = project.path(f"vn/{relative}")
        except ProjectError as exc:
            raise SecurityError(str(exc)) from exc
        if not target.is_file():
            raise SecurityError("文件不存在")
        self._serve_path(target, head=head, csp=False, frameable=True)

    def _serve_path(self, path: Path, *, head: bool, csp: bool = False, frameable: bool = False) -> None:
        data = path.read_bytes()
        content_type = content_type_for(path)
        extra: dict[str, str] = {"Cache-Control": "no-store"}
        if frameable:
            extra["X-Frame-Options"] = "SAMEORIGIN"
        if csp and content_type.startswith("text/html"):
            extra["Content-Security-Policy"] = CSP
        self._send_bytes(200, data, content_type, head=head, extra=extra)

    # -- 静态文件 ------------------------------------------------------
    def _serve_static(self, relative: str, *, head: bool) -> None:
        path = safe_join(self.web_root, relative)
        if not path.is_file():
            raise SecurityError("文件不存在")
        data = path.read_bytes()
        content_type = content_type_for(path)
        extra: dict[str, str] = {}
        if content_type.startswith("text/html"):
            extra["Cache-Control"] = "no-store"
            extra["Content-Security-Policy"] = CSP
        else:
            extra["Cache-Control"] = "no-cache"
        self._send_bytes(200, data, content_type, head=head, extra=extra)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()

    # -- 响应工具 ------------------------------------------------------
    def _send_json(self, status: int, payload: dict[str, Any], *, head: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            body,
            "application/json; charset=utf-8",
            head=head,
            extra={"Cache-Control": "no-store"},
        )

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        head: bool = False,
        extra: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        headers = dict(SECURITY_HEADERS)
        headers.update(extra or {})
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if not head and body:
            self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        LOGGER.info("%s - %s", self.address_string(), fmt % args)


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    jobs: JobManager


def create_server(
    settings: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
    mock: bool | None = None,
) -> AppServer:
    """创建但尚未启动的服务器；测试可用 port=0 取随机端口。"""
    bound_host = settings.host if host is None else host
    bound_port = settings.port if port is None else int(port)
    use_mock = settings.mock if mock is None else bool(mock)

    handler = type(
        "BoundAppHandler",
        (AppHandler,),
        {
            "settings": settings,
            "mock": use_mock,
            "web_root": settings.web_root,
        },
    )
    server = AppServer((bound_host, bound_port), handler)
    server.jobs = JobManager(settings, mock=use_mock)
    return server


def serve(
    server: AppServer,
    *,
    open_browser: bool = True,
    url: str | None = None,
) -> None:
    host, port = server.server_address[:2]
    display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else str(host)
    target = url or f"http://{display_host}:{port}/"
    print()
    print("  星辰织影 / Stellar Dreamweave")
    print(f"  P5 工坊 · {target}")
    print("  按 Ctrl+C 停止")
    print()
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(target)).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
