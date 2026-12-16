"""Single-agent Grok Build CLI support for upgraded Cursor installations."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryFile
from uuid import UUID, uuid4

from cursor_agent import (
    AgentRunResult, AssistantChunkCallback, CursorAgentClient, KeepaliveCallback,
    ProcessStartedCallback, StreamingAgentClient, _strip_ansi_codes, cursor_cli_binary_from_env,
)


def local_agent() -> GrokAgentClient | CursorAgentClient:
    configured = os.getenv("SLACKSOR_GROK_BIN", "").strip()
    if configured:
        return GrokAgentClient(configured)
    if not os.getenv("SLACKSOR_CURSOR_BIN", "").strip():
        # launchd and the desktop dashboard may have a shorter PATH than the shell.
        installed = Path.home() / ".local/bin/grok"
        if installed.is_file():
            return GrokAgentClient(str(installed))
        if binary := shutil.which("grok"):
            return GrokAgentClient(binary)
    return CursorAgentClient(cursor_cli_binary_from_env())


def _environment() -> dict[str, str]:
    # Use the local login. Keep bridge tokens and unrelated provider keys out of Grok.
    return {
        "HOME": str(Path.home()),
        "PATH": os.environ.get("PATH", os.defpath),
        "LANG": "en_US.UTF-8",
        "NO_COLOR": "1",
        "NO_OPEN_BROWSER": "1",
    }


class GrokAgentClient(StreamingAgentClient):
    default_binary = "grok"
    label = "Grok Build"
    login_command = "grok login"

    def _probe(self, *args: str, timeout: int) -> str:
        try:
            probe = subprocess.run(
                [self.binary, "--no-auto-update", *args], cwd=Path.home(), env=_environment(),
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
            )
        except OSError as exc:
            raise RuntimeError("Cannot run Grok Build. Check SLACKSOR_GROK_BIN.") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"grok {args[0]} timed out. Check connectivity and retry.") from exc
        if probe.returncode:
            raise RuntimeError(f"grok {args[0]} failed. Check the CLI locally.")
        return probe.stdout

    def check_auth(self, timeout_seconds: int = 15) -> bool:
        raw = self._probe("whoami", "--format", "json", timeout=timeout_seconds)
        try:
            status = json.loads(raw)
        except json.JSONDecodeError:
            status = None
        if not isinstance(status, dict) or not isinstance(status.get("isAuthenticated"), bool):
            raise RuntimeError("Cannot verify Grok login. Check grok whoami --format json locally.")
        return status["isAuthenticated"]

    def list_models(self, timeout_seconds: int = 20) -> list[str]:
        output = _strip_ansi_codes(self._probe("models", timeout=timeout_seconds))
        ids = re.findall(r"^[ \t]*[-*][ \t]+([\w.-]+)(?=\s|$)", output, re.MULTILINE)
        if not ids:
            raise RuntimeError("No models found in grok models output.")
        return [name for name in dict.fromkeys(["auto", *ids]) if name != "default"]

    def run_prompt(
        self,
        chat_id: str,
        workspace_path: Path,
        prompt: str,
        model: str,
        timeout_seconds: int,
        keepalive_seconds: int,
        on_assistant_chunk: AssistantChunkCallback,
        on_keepalive: KeepaliveCallback | None = None,
        on_process_started: ProcessStartedCallback | None = None,
    ) -> tuple[int, AgentRunResult]:
        # --resume also accepts arbitrary titles. Only resume our own exact UUIDs.
        session = str(UUID(chat_id)) if chat_id else str(uuid4())
        command = [
            self.binary, "--no-auto-update", "--single", "--verbatim",
            "--output-format", "stream-json", "--cwd", str(workspace_path),
            "--resume" if chat_id else "--session-id", session,
            "--sandbox", "read-only" if workspace_path == Path.home() else "workspace",
            "--permission-mode", "dontAsk", "--no-memory",
        ]
        # Cursor stored effort and speed in the ID. Grok 2.x exposes effort separately.
        legacy = re.fullmatch(r"(grok-\d+\.\d+)-(low|medium|high)(?:-fast)?", model)
        if legacy:
            command.extend(["--model", legacy[1], "--reasoning-effort", legacy[2]])
        elif model and model.lower() not in ("auto", "default"):
            if not re.fullmatch(r"[a-zA-Z0-9][\w.-]*", model):
                raise ValueError("Invalid Grok model ID. Use model to see the available IDs.")
            command.extend(["--model", model])

        # File-backed stdin handles large threads without blocking the streaming reader.
        with TemporaryFile("w+", encoding="utf-8") as source, TemporaryFile("w+", encoding="utf-8") as errors:
            source.write(prompt)
            source.seek(0)
            with subprocess.Popen(
                command, cwd=workspace_path, env=_environment(), stdin=source, stdout=subprocess.PIPE,
                stderr=errors, text=True, bufsize=1,
            ) as process:
                pid, result = self._stream(
                    process, timeout_seconds, keepalive_seconds, on_assistant_chunk, on_keepalive,
                    on_process_started, grok_session_id=session,
                )
            if result.status == "failed":
                errors.seek(0)
                diagnostic = errors.read(4096).lower()
                if "grok login" in diagnostic or "not logged in" in diagnostic:
                    result.status = "auth_required"
                result.stderr = "Grok failed. Check grok whoami, the selected model and CLI permissions."
            return pid, result
