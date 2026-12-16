from __future__ import annotations

import re
import threading
from collections import deque
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from typing import Callable, Protocol

from config import AppConfig
from cursor_agent import AgentRunResult, CursorAgentClient
from db import Database
from policy import Route
from providers import Providers, Unavailable


STOPPED_MESSAGE = "Agent stopped."
KEEPALIVE_MESSAGE = "I'm still working on it..."

# Posted to the Slack thread when a Cursor agent run completes successfully (not for !shell or bridge shortcuts).
AGENT_OUTPUT_COMPLETED_MARKER = "=== Agent output completed ==="


class SlackPoster(Protocol):
    def local_channel(self, channel_id: str, team: str) -> bool: ...

    def post_message(self, channel_id: str, text: str, thread_ts: str | None = None) -> None: ...

    def add_reaction(self, channel_id: str, timestamp: str, emoji: str) -> None: ...

    def remove_reaction(self, channel_id: str, timestamp: str, emoji: str) -> None: ...


@dataclass
class ActiveProcess:
    workspace_path: str
    session_id: int
    thread_ts: str
    pid: int
    cancelled: bool = False
    launch_id: str = ""
    routed: bool = False


@dataclass
class QueuedMessage:
    workspace_path: str
    channel_id: str
    thread_ts: str
    message_ts: str
    prompt: str
    model_override: str | None
    thread_context: str | None
    route: Route | None = None


class SessionManager:
    def __init__(
        self,
        db: Database,
        cursor_client: CursorAgentClient,
        slack: SlackPoster,
        config: AppConfig,
        logger: Callable[[str], None],
    ) -> None:
        self._db = db
        self._cursor = cursor_client
        self.providers = Providers()
        self._slack = slack
        self._config = config
        self._logger = logger
        self._lock = threading.Lock()
        self._active_by_workspace: dict[str, ActiveProcess] = {}
        self._queues: dict[str, deque[QueuedMessage]] = {}
        self._shutdown = False
        self._launch_ids = count(1)

    def recover_orphans(self) -> None:
        running = self._db.list_running_sessions()
        for row in running:
            session_id = int(row["id"])
            pid = int(row["pid"] or 0)
            if pid > 0:
                try:
                    self._cursor.terminate_process(pid)
                    self._logger("Cleared stale session record")
                except Exception as exc:
                    self._logger(f"Failed to terminate pid={pid}: {exc}")
            self._db.mark_session_status(session_id, "idle")

    def list_sessions(self) -> list[dict]:
        return self._db.list_sessions()

    def list_live_sessions(self) -> list[dict]:
        """Include reservations that do not yet have a Cursor PID or a database row."""
        with self._lock:
            rows = self._db.list_running_sessions()
            for active in self._active_by_workspace.values():
                if active.pid < 0 and not active.cancelled:
                    rows.append(
                        {
                            "id": active.launch_id,
                            "workspace_path": active.workspace_path,
                            "thread_ts": active.thread_ts,
                            "status": "starting",
                            "pid": None,
                            "cursor_chat_id": "",
                        }
                    )
            for row in rows:
                row["queued"] = len(self._queues.get(row["workspace_path"], ()))
            return rows

    def get_active_for_workspace(self, workspace_path: str) -> ActiveProcess | None:
        with self._lock:
            return self._active_by_workspace.get(workspace_path)

    def kill_active_for_workspace(self, workspace_path: str, request_thread_ts: str | None = None) -> bool:
        active = self.get_active_for_workspace(workspace_path)
        if active is None or (request_thread_ts is not None and request_thread_ts != active.thread_ts):
            return False
        return self._stop(active)

    def kill_session(self, session_id: str, pid: int | None = None) -> bool:
        with self._lock:
            active = next(
                (
                    a
                    for a in self._active_by_workspace.values()
                    if (session_id and a.launch_id == session_id)
                    or (str(a.session_id) == session_id and (pid is None or a.pid == pid))
                ),
                None,
            )
        return self._stop(active) if active else False

    def _stop(self, active: ActiveProcess) -> bool:
        with self._lock:
            if self._active_by_workspace.get(active.workspace_path) is not active or active.cancelled:
                return False
            active.cancelled = True
        try:
            if active.pid > 0:
                client = self.providers if active.routed else self._cursor
                client.terminate_process(active.pid)
            if active.session_id:
                self._db.mark_session_status(active.session_id, "idle")
        except Exception:
            with self._lock:
                active.cancelled = False
            raise
        self._finish(active)
        return True

    def queue_depth(self, workspace_path: str | None = None) -> int:
        with self._lock:
            if workspace_path is not None:
                return len(self._queues.get(workspace_path, deque()))
            return sum(len(q) for q in self._queues.values())

    def _reserve(self, msg: QueuedMessage) -> ActiveProcess:
        # Caller owns the lock. Reserve before create_chat, which can take seconds.
        active = ActiveProcess(
            msg.workspace_path, 0, msg.thread_ts, -1, launch_id=f"L{next(self._launch_ids)}",
            routed=msg.route is not None
        )
        self._active_by_workspace[msg.workspace_path] = active
        return active

    def _finish(self, active: ActiveProcess) -> None:
        with self._lock:
            workspace = active.workspace_path
            if self._active_by_workspace.get(workspace) is not active:
                return
            del self._active_by_workspace[workspace]
            queue = self._queues.get(workspace)
            if not queue or self._shutdown:
                return
            msg = queue.popleft()
            following = self._reserve(msg)
        threading.Thread(target=self._launch, args=(following, msg), daemon=True).start()

    def handle_message(
        self,
        workspace_path: str,
        channel_id: str,
        thread_ts: str,
        message_ts: str,
        prompt: str,
        model_override: str | None = None,
        thread_context: str | None = None,
        route: Route | None = None,
    ) -> None:
        if self._config.policy_path and not route:
            raise ValueError("A verified CLI route is required.")
        msg = QueuedMessage(
            workspace_path, channel_id, thread_ts, message_ts, prompt, model_override, thread_context, route
        )
        with self._lock:
            if self._shutdown:
                return
            if workspace_path in self._active_by_workspace:
                queue = self._queues.setdefault(workspace_path, deque())
                queue.append(msg)
                position = len(queue)
                active = None
            else:
                active = self._reserve(msg)
        if active:
            self._launch(active, msg)
        else:
            self._slack.add_reaction(channel_id, message_ts, "clock1")
            self._slack.post_message(
                channel_id,
                f"Queued (position #{position}). Will process when the current task finishes.",
                thread_ts=thread_ts,
            )

    def _run_routed(self, active: ActiveProcess, msg: QueuedMessage) -> None:
        """Keep the route captured at admission, but load missing turns only after dequeue."""
        route = msg.route
        assert route
        scope = route.project.scope
        profile = route.profile
        channel, thread, ts = msg.channel_id, msg.thread_ts, msg.message_ts

        def authorized() -> bool:
            if active.cancelled or self._shutdown:
                return False
            try:
                return self._slack.local_channel(channel, route.project.team)
            except Exception:
                self._logger("Channel verification unavailable.")
                return False

        def post(text: str) -> None:
            # A channel may become shared while an agent runs or a message waits.
            if authorized() and not active.cancelled:
                self._slack.post_message(channel, text, thread_ts=thread)

        streamed = 0

        def assistant(text: str) -> None:
            nonlocal streamed
            # The Slack transport uses plain text. Neutralize mentions and link markup too.
            safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            for chunk in _split_for_slack(safe, self._config.post_chunk_size):
                post(chunk)
            streamed += 1

        def started(pid: int) -> None:
            if not authorized():
                raise Unavailable("Channel verification failed before prompt delivery.")
            with self._lock:
                if active.cancelled or self._shutdown:
                    raise Unavailable("Cancelled.")
                self._db.checkout_native(scope, thread, profile.name, native)
                active.pid = pid
                self._db.set_session_running(active.session_id, msg.workspace_path, pid)
            self._slack.remove_reaction(channel, ts, "eyes")
            self._slack.remove_reaction(channel, ts, "clock1")
            self._slack.add_reaction(channel, ts, "hourglass_flowing_sand")

        try:
            if not authorized():
                self._logger("Turn withheld. Check channel access locally.")
                return
            with self._lock:
                if active.cancelled or self._shutdown:
                    return
                if not route.project.mapped(self._db.get_project_by_channel_id(channel)):
                    raise Unavailable("Project mapping changed. Review locally.")
                row = self._db.get_session(channel, thread)
                if row is None:
                    row = self._db.get_or_create_session(msg.workspace_path, channel, thread, "")
                if row["workspace_path"] != msg.workspace_path:
                    raise Unavailable("Thread binding changed. Start a new thread.")
                active.session_id = int(row["id"])
                native, history = self._db.begin_turn(scope, thread, profile.name)
            result = self.providers.run(
                route, thread, native, history, msg.prompt, msg.model_override or "auto",
                self._config.session_timeout_seconds, self._config.keepalive_seconds,
                started, lambda: post(KEEPALIVE_MESSAGE), on_assistant=assistant,
            )
            with self._lock:
                if active.cancelled or self._shutdown:
                    return
                if result.status == "completed":
                    self._db.finish_turn(scope, thread, profile.name, result.native_id, msg.prompt,
                                         "\n\n".join(result.assistant_messages), active.session_id,
                                         profile.cli == "cursor")
                    _store_token_usage(self._db, active.session_id, result)
                self._db.mark_session_status(active.session_id, result.status)
            if result.status == "completed":
                for message in result.assistant_messages[streamed:]:
                    assistant(message)
                post(AGENT_OUTPUT_COMPLETED_MARKER)
                self._slack.add_reaction(channel, ts, "white_check_mark")
            else:
                post("Agent timed out. Check the project locally.")
        except Exception as exc:
            with self._lock:
                if active.cancelled or self._shutdown:
                    return
                if active.session_id:
                    self._db.mark_session_status(active.session_id, "failed")
            self._logger(f"{profile.cli} turn failed ({type(exc).__name__})")
            post(str(exc) if isinstance(exc, Unavailable) else "Agent failed. Check local setup.")
        finally:
            self._finish(active)
            for emoji in ("eyes", "clock1", "hourglass_flowing_sand"):
                try:
                    self._slack.remove_reaction(channel, ts, emoji)
                except Exception:
                    self._logger("Reaction cleanup failed.")

    def _launch(self, active: ActiveProcess, msg: QueuedMessage) -> None:
        if msg.route is not None:
            threading.Thread(target=self._run_routed, args=(active, msg), daemon=True).start()
            return
        try:
            with self._lock:
                if active.cancelled or self._shutdown:
                    return
                row = self._db.get_session(msg.channel_id, msg.thread_ts)
                if row is None:
                    row = self._db.get_hook_conversation_by_thread(
                        msg.workspace_path, msg.channel_id, msg.thread_ts
                    )
            chat_id = row.get("cursor_chat_id") if row else None
            if not chat_id:
                chat_id = self._cursor.create_chat(workspace_path=Path(msg.workspace_path))
            with self._lock:
                if active.cancelled or self._shutdown:
                    return
                if not row or "id" not in row:
                    row = self._db.get_or_create_session(
                        msg.workspace_path, msg.channel_id, msg.thread_ts, chat_id
                    )
                active.session_id = int(row["id"])
                model = msg.model_override or self._db.get_default_model()
            threading.Thread(
                target=self._run_prompt_worker,
                args=(active, msg, chat_id, model),
                daemon=True,
            ).start()
        except Exception as exc:
            self._finish(active)
            if not active.cancelled:
                self._logger(f"Chat launch failed for {msg.workspace_path}: {exc}")
                self._slack.post_message(
                    msg.channel_id,
                    f"Could not start Cursor agent chat: {exc}",
                    thread_ts=msg.thread_ts,
                )

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            self._queues.clear()
            active_items = list(self._active_by_workspace.values())
        for active in active_items:
            self._stop(active)

    def stop_workspace_session(self, workspace_path: str) -> bool:
        active = self.get_active_for_workspace(workspace_path)
        if active:
            return self._stop(active)
        row = self._db.get_active_session_for_workspace(workspace_path)
        if row is None:
            return False
        pid = int(row["pid"] or 0)
        if pid > 0:
            self._cursor.terminate_process(pid)
        self._db.mark_session_status(int(row["id"]), "idle")
        return True

    def stop_all_sessions(self, workspace_path: str | None = None) -> int:
        with self._lock:
            if workspace_path is None:
                self._queues.clear()
            else:
                self._queues.pop(workspace_path, None)
            targets = set(self._active_by_workspace)
            targets.update(row["workspace_path"] for row in self._db.list_running_sessions())
        if workspace_path is not None:
            targets.intersection_update([workspace_path])
        return sum(self.stop_workspace_session(path) for path in targets)

    def _run_prompt_worker(self, active: ActiveProcess, msg: QueuedMessage, chat_id: str, model: str) -> None:
        workspace_path, session_id = active.workspace_path, active.session_id
        channel_id, thread_ts, message_ts = msg.channel_id, msg.thread_ts, msg.message_ts
        prompt = (msg.thread_context + "\n\n" + msg.prompt) if msg.thread_context else msg.prompt
        posted = 0
        outcome = "failed"
        suppress_streaming_to_slack = (
            self._config.enable_ide_transcript_mirror and not self._config.enable_cursor_hooks_sync
        )

        def on_chunk(text: str) -> None:
            nonlocal posted
            if active.cancelled or suppress_streaming_to_slack:
                return
            formatted_text = _format_for_slack(text)
            for chunk in _split_for_slack(formatted_text, self._config.post_chunk_size):
                posted += 1
                self._slack.post_message(channel_id, chunk, thread_ts=thread_ts)

        def on_keepalive() -> None:
            if active.cancelled:
                return
            try:
                self._slack.post_message(
                    channel_id,
                    KEEPALIVE_MESSAGE,
                    thread_ts=thread_ts,
                )
            except Exception as exc:
                self._logger(f"Keepalive post failed: {exc}")

        def on_process_started(pid: int) -> None:
            with self._lock:
                cancelled = active.cancelled
                if not cancelled:
                    active.pid = pid
                    self._db.set_session_running(session_id, workspace_path, pid)
            if cancelled:
                self._cursor.terminate_process(pid)
                return
            self._logger(f"Session {session_id} started · {Path(workspace_path).name} · {model}")
            self._slack.remove_reaction(channel_id, message_ts, "eyes")
            self._slack.remove_reaction(channel_id, message_ts, "clock1")
            self._slack.add_reaction(channel_id, message_ts, "hourglass_flowing_sand")

        try:
            if active.cancelled:
                return
            _, result = self._cursor.run_prompt(
                chat_id=chat_id,
                workspace_path=Path(workspace_path),
                prompt=prompt,
                model=model,
                timeout_seconds=self._config.session_timeout_seconds,
                keepalive_seconds=self._config.keepalive_seconds,
                on_assistant_chunk=on_chunk,
                on_keepalive=on_keepalive,
                on_process_started=on_process_started,
            )
            with self._lock:
                if active.cancelled:
                    return
                outcome = result.status
                status = "failed" if outcome == "auth_required" else outcome
                self._db.mark_session_status(session_id=session_id, status=status)
                _store_token_usage(self._db, session_id, result)
            if result.status == "completed":
                self._slack.add_reaction(channel_id, message_ts, "white_check_mark")
                if not suppress_streaming_to_slack:
                    self._slack.post_message(
                        channel_id,
                        AGENT_OUTPUT_COMPLETED_MARKER,
                        thread_ts=thread_ts,
                    )
            elif result.status == "timeout":
                self._slack.add_reaction(channel_id, message_ts, "x")
                self._slack.post_message(
                    channel_id,
                    "Agent timed out before completing.",
                    thread_ts=thread_ts,
                )
            elif result.status == "auth_required":
                self._slack.add_reaction(channel_id, message_ts, "lock")
                self._slack.post_message(
                    channel_id,
                    "Cursor Agent is not authenticated. "
                    "Run `cursor agent` in a terminal to log in, then retry your message.",
                    thread_ts=thread_ts,
                )
            else:
                self._slack.add_reaction(channel_id, message_ts, "x")
                error_text = result.stderr or "cursor agent failed."
                self._slack.post_message(channel_id, error_text, thread_ts=thread_ts)
        except Exception as exc:
            with self._lock:
                if active.cancelled:
                    return
                self._db.mark_session_status(session_id=session_id, status="failed")
            self._slack.add_reaction(channel_id, message_ts, "x")
            self._slack.post_message(channel_id, f"Unhandled error: {exc}", thread_ts=thread_ts)
        finally:
            if active.cancelled:
                outcome = "stopped"
            else:
                self._finish(active)
            self._logger(f"Session {session_id} {outcome} · {Path(workspace_path).name} · {posted} messages")
            self._slack.remove_reaction(channel_id, message_ts, "hourglass_flowing_sand")


def _store_token_usage(db: Database, session_id: int, result: AgentRunResult) -> None:
    payload = result.result_payload
    if not isinstance(payload, dict):
        return
    usage = payload.get("usage") or payload.get("token_usage") or payload
    prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    total = int(usage.get("total_tokens") or 0)
    if total == 0 and (prompt_tokens or completion_tokens):
        total = prompt_tokens + completion_tokens
    if total > 0:
        db.update_session_tokens(session_id, prompt_tokens, completion_tokens, total)


def _split_for_slack(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + limit])
        start += limit
    return chunks


MARKDOWN_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
MARKDOWN_UNDER_BOLD_RE = re.compile(r"__(.+?)__")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
MARKDOWN_HEADER_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
CODE_BLOCK_RE = re.compile(r"(```[\s\S]*?```)")


def _format_for_slack(text: str) -> str:
    parts = CODE_BLOCK_RE.split(text)
    if not parts:
        return text
    output: list[str] = []
    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            output.append(part)
            continue
        normalized = MARKDOWN_BOLD_RE.sub(r"*\1*", part)
        normalized = MARKDOWN_UNDER_BOLD_RE.sub(r"*\1*", normalized)
        normalized = MARKDOWN_LINK_RE.sub(r"<\2|\1>", normalized)
        normalized = MARKDOWN_HEADER_RE.sub(r"*\2*", normalized)
        output.append(normalized)
    return "".join(output)
