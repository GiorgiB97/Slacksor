from __future__ import annotations

import argparse
from collections import deque
from contextlib import ExitStack
import logging
import os
import selectors
import signal
import sqlite3
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from slack_bolt import App as SlackBoltApp
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient

from config import AppConfig, load_config
from cursor_agent import CursorAgentClient, cursor_cli_binary_from_env
from db import Database
from policy import CLI_NAMES, PERSONAL_CLIS, Policy, Route, repository_id
from profiles import ProfileStore, initialize_policy
from providers import Unavailable, identity, local_binary, ready
from keep_awake import create_inhibitor
from bridge_commands import (
    SUPPORTED_MODELS,
    bridge_help_text,
    model_help_text,
    validate_or_normalize_model,
)
from session_manager import SessionManager
from slack_handlers import CommandDraft, SlackClientAdapter, SlackEventRouter
from tui.app import run as run_tui_app
from tui.screens.dashboard import DashboardController, Project, Session


MISSING_POLICY = (
    "Set SLACKSOR_POLICY to a private policy before starting Socket Mode. "
    "Run 'python src/slacksor.py init-policy --help' (or 'sc init-policy --help') "
    "to set up your verified IDs offline. See PROFILES.md."
)


class ChannelDirectory(Protocol):
    def ensure_channel(self, channel_name: str) -> str: ...


class ModelCatalog(Protocol):
    def list_models(self) -> list[str]: ...


class SessionControls(Protocol):
    def list_live_sessions(self) -> list[dict]: ...
    def get_active_for_workspace(self, workspace_path: str) -> object | None: ...
    def kill_session(self, session_id: str, pid: int | None = None) -> bool: ...
    def stop_workspace_session(self, workspace_path: str) -> bool: ...
    def stop_all_sessions(self, workspace_path: str | None = None) -> int: ...


class RuntimeController(DashboardController):
    def __init__(
        self,
        db: Database,
        slack_client: ChannelDirectory,
        sessions: SessionControls,
        cursor_client: ModelCatalog,
        logger: logging.Logger,
        connected: Callable[[], bool] | None = None,
    ) -> None:
        self._db = db
        self._slack = slack_client
        self._sessions = sessions
        self._cursor_client = cursor_client
        self._logger = logger
        self.demo = False
        self.profiles: ProfileStore | None = None
        self.drafts: SlackEventRouter | None = None
        self._connected = connected
        self._runtime_logs: deque[str] = deque(maxlen=1000)
        self._runtime_logs_lock = threading.Lock()
        self._model_cache_ttl_seconds = 24 * 60 * 60

    def is_connected(self) -> bool | None:
        return self._connected() if self._connected else None

    def review_command(self, draft: CommandDraft, approved: bool) -> str:
        """Dashboard action only. Neither commands nor their output go to Slack or the logs."""
        try:
            if not self.drafts or not self.drafts.resolve_command(draft, approved):
                return "Command discarded."
            return _run_locally(draft)
        except Exception:
            return "Unable to verify or run the local command."

    def get_projects(self) -> list[Project]:
        projects: list[Project] = []
        for row in self._db.list_projects():
            projects.append(
                Project(
                    id=str(row["workspace_path"]),
                    profile_display=self.profiles.display(row) if self.profiles else "",
                    path=str(row["workspace_path"]),
                    channel=f"#{row['channel_name']}",
                    model_override=(
                        str(row["default_model_override"]) if row["default_model_override"] else None
                    ),
                )
            )
        return projects

    def get_sessions(self) -> list[Session]:
        sessions: list[Session] = []
        for row in self._sessions.list_live_sessions():
            sessions.append(
                Session(
                    id=str(row["id"]),
                    project_id=str(row["workspace_path"]),
                    status=str(row["status"]),
                    pid=row["pid"],
                    queued=row.get("queued", 0),
                    chat_id=row["cursor_chat_id"],
                    thread_ts=row["thread_ts"],
                )
            )
        return sessions

    def add_project(self, path: str, channel: str, model_override: str | None) -> None:
        self._save_project(None, path, channel, model_override)

    def edit_project(self, project_id: str, path: str, channel: str, model_override: str | None) -> None:
        self._save_project(project_id, path, channel, model_override)

    def _save_project(self, original: str | None, path: str, channel: str, override: str | None) -> None:
        directory = Path(path).expanduser().resolve()
        if not path.strip() or not directory.is_dir():
            raise ValueError("Choose an existing workspace directory.")
        workspace = str(directory)
        name = (channel.strip().removeprefix("#") or directory.name).lower()
        if not name or "#" in name or any(ch.isspace() for ch in name):
            raise ValueError("Enter a channel name without spaces or extra # signs.")

        # Check before a Slack request can join or create a public channel.
        current = None
        for row in self._db.list_projects():
            if row["workspace_path"] == original:
                current = row
            elif (
                row["workspace_path"].casefold() == workspace.casefold()
                or row["channel_name"].lower() == name
            ):
                raise ValueError(f"Directory or channel already mapped to {row['workspace_path']}.")
        if original and not current:
            raise ValueError("This project no longer exists.")
        same_channel = current and current["channel_name"].lower() == name
        if original and (workspace != original or not same_channel):
            self._require_idle(original)
        channel_id = current["channel_id"] if same_channel else None
        if not channel_id:
            channel_id = self._slack.ensure_channel(name)
        self._db.save_project(original, workspace, name, channel_id, override)
        self._logger.info("Saved project %s -> #%s", workspace, name)

    def _require_idle(self, workspace: str) -> None:
        if self._sessions.get_active_for_workspace(workspace) or self._db.get_active_session_for_workspace(
            workspace
        ):
            raise ValueError("Stop the active session before changing this mapping.")

    def delete_project(self, project_id: str) -> None:
        self._require_idle(project_id)
        self._db.remove_project(project_id)
        self._logger.info("Deleted project %s", project_id)

    def kill_session(self, session_id: str, pid: int | None = None) -> bool:
        return self._sessions.kill_session(session_id, pid)

    def append_log(self, message: str) -> None:
        self._logger.info("%s", message)

    def get_default_model(self) -> str:
        return self._db.get_default_model()

    def set_default_model(self, model: str) -> None:
        resolved = validate_or_normalize_model(model)
        self._db.set_default_model(resolved)
        self._logger.info("Default model changed to %s", resolved)

    def list_model_options(self) -> list[str]:
        # The shared catalog is for legacy personal Cursor only. Other profiles use
        # policy-approved IDs and must never invoke the old "cursor agent models" path.
        if self.profiles and not any(
            profile.legacy_models
            for project in self.profiles.router.policy.projects.values()
            for profile in project.profiles.values()
        ):
            return []
        cached = self._db.get_model_options_cache()
        if cached:
            return cached
        try:
            discovered = self._cursor_client.list_models()
            if discovered:
                self._db.set_model_options_cache(discovered, ttl_seconds=self._model_cache_ttl_seconds)
                return list(discovered)
        except Exception as exc:
            self._logger.warning("Model list refresh failed: %s", exc)
        stale = self._db.get_model_options_cache(include_expired=True)
        if stale:
            return stale
        return list(SUPPORTED_MODELS)

    def stop_workspace(self, workspace_path: str) -> bool:
        return self._sessions.stop_workspace_session(workspace_path)

    def get_project_paths(self) -> list[str]:
        return [str(row["workspace_path"]) for row in self._db.list_projects()]

    def get_all_sessions(self, workspace_path: str | None = None) -> list[dict[str, Any]]:
        return self._db.list_sessions(workspace_path)

    def clear_sessions(self, workspace_path: str | None = None) -> int:
        self._sessions.stop_all_sessions(workspace_path)
        return self._db.clear_sessions(workspace_path)

    def clear_all(self) -> None:
        self._sessions.stop_all_sessions()
        self._db.clear_all()
        self._logger.info("Cleared entire database")

    def push_runtime_log(self, message: str) -> None:
        with self._runtime_logs_lock:
            self._runtime_logs.append(message)

    def drain_runtime_logs(self) -> list[str]:
        with self._runtime_logs_lock:
            values = list(self._runtime_logs)
            self._runtime_logs.clear()
        return values


def _run_locally(draft: CommandDraft) -> str:
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin", "HOME": str(Path.home()),
           "LANG": "en_US.UTF-8"}
    # Keep only a small local preview, draining the pipe even after the limit.
    with subprocess.Popen(
        ["/bin/sh", "-c", draft.command], cwd=draft.directory, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True, close_fds=True,
    ) as proc, selectors.DefaultSelector() as poll:
        assert proc.stdout
        deadline = time.monotonic() + 30
        preview = bytearray()
        try:
            poll.register(proc.stdout, selectors.EVENT_READ)
            while poll.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not poll.select(remaining):
                    raise TimeoutError
                block = os.read(proc.stdout.fileno(), 16384)
                if not block:
                    break
                preview.extend(block[:1025 - len(preview)])
            status = proc.wait(timeout=max(0, deadline - time.monotonic()))
        except (TimeoutError, subprocess.TimeoutExpired):
            return "Local command timed out after 30 seconds."
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    text = preview[:1024].decode(errors="replace")
    safe = "".join(ch for ch in text if ch.isprintable() or ch == "\n")
    return f"Exit {status}\n{safe}" + ("…" if len(preview) > 1024 else "")


class SlacksorRuntime:
    def __init__(self, config: AppConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger
        self._ui_log_sink: Callable[[str], None] | None = None
        self.db = Database(config.db_path)
        self.web = WebClient(token=config.slack_bot_token)
        self.slack_adapter = SlackClientAdapter(self.web, logger=self._emit_log)
        self.cursor = CursorAgentClient(binary=cursor_cli_binary_from_env())
        self.sessions = SessionManager(
            db=self.db,
            cursor_client=self.cursor,
            slack=self.slack_adapter,
            config=config,
            logger=self._emit_log,
        )
        self.profiles: ProfileStore | None = None
        self._stop_event = threading.Event()
        self._socket_thread: threading.Thread | None = None
        self._socket_handler: SocketModeHandler | None = None
        self._sleep_inhibitor = create_inhibitor(logger=self._emit_log)

    def is_connected(self) -> bool:
        return self._socket_handler is not None and self._socket_handler.client.is_connected()

    def set_ui_log_sink(self, sink: Callable[[str], None] | None) -> None:
        self._ui_log_sink = sink

    def _emit_log(self, message: str) -> None:
        self.logger.info("%s", message)
        if self._ui_log_sink is not None:
            self._ui_log_sink(message)

    def _set_presence(self, presence: str) -> None:
        try:
            self.slack_adapter.set_presence(presence)
        except OSError as exc:
            self._emit_log(f"Slack presence update failed: {exc}")

    def start_listener(self, *, dashboard: bool = False) -> None:
        if not self.config.policy_path:
            raise SystemExit(MISSING_POLICY)
        try:
            policy = Policy.read(self.config.policy_path)
        except ValueError as exc:
            raise SystemExit(str(exc) + " See PROFILES.md.") from None
        verified = self.web.auth_test()
        if (verified.get("ok") is not True or verified.get("team_id") != policy.team
                or not verified.get("bot_id") or not verified.get("user_id")
                or verified["user_id"] == policy.owner):
            raise SystemExit("Slack bot workspace verification failed.")
        self.router = SlackEventRouter(self.db, self.sessions, self.slack_adapter, self._emit_log,
                                       policy, verified["user_id"], dashboard=dashboard)
        self.profiles = ProfileStore(self.config.policy_path, self.sessions, self.router, self.db)
        app = SlackBoltApp(token=self.config.slack_bot_token)

        @app.event("message")
        def _on_message(body: dict[str, Any]) -> None:
            try:
                self.router.handle_message_event(body)
            except Exception as exc:
                self._emit_log(f"Slack request failed ({type(exc).__name__})")

        handler = SocketModeHandler(app, self.config.slack_app_token)
        self._socket_handler = handler

        def _run_socket() -> None:
            try:
                handler.start()
            except Exception as exc:
                self._emit_log(f"Slack connection failed ({type(exc).__name__})")

        self._socket_thread = threading.Thread(target=_run_socket, daemon=True)
        self._socket_thread.start()
        self._set_presence("auto")
        self._sleep_inhibitor.activate()
        self._emit_log("Slack Socket Mode listener started")

    def stop(self) -> None:
        self._stop_event.set()
        # Disconnect first and close SQLite last, even if another cleanup step fails.
        with ExitStack() as cleanup:
            cleanup.callback(self.db.close)
            cleanup.callback(self._set_presence, "away")
            cleanup.callback(self._sleep_inhibitor.deactivate)
            cleanup.callback(self.sessions.shutdown)
            if self._socket_handler is not None and hasattr(self._socket_handler, "close"):
                cleanup.callback(self._socket_handler.close)

    def serve_forever(self) -> None:
        self.sessions.recover_orphans()
        self.start_listener()
        self._emit_log("slacksor serving in headless mode")
        try:
            while not self._stop_event.is_set():
                time.sleep(self.config.polling_interval_seconds)
        except KeyboardInterrupt:
            self._emit_log("Shutdown requested")
        finally:
            self.stop()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="slacksor")
    subparsers = parser.add_subparsers(dest="command")

    add_parser = subparsers.add_parser("add-project")
    add_parser.add_argument("workspace_path")
    add_parser.add_argument("--channel", default="")
    add_parser.add_argument("--model-override", default="")

    remove_parser = subparsers.add_parser("remove-project")
    remove_parser.add_argument("workspace_path")

    subparsers.add_parser("list-projects")
    subparsers.add_parser("repo-id", help="Print a local checkout fingerprint").add_argument("root")
    subparsers.add_parser("doctor", help="Check CLI identities without Slack or models").add_argument("--policy")
    setup = subparsers.add_parser("init-policy", help="Create a private allowlist offline")
    setup.add_argument("path", help="New policy file in an existing private directory (0700)")
    setup.add_argument("--team", required=True, help="Verified workspace ID")
    setup.add_argument("--owner", required=True, help="Authorized human member ID")
    setup.add_argument("--app", required=True, help="Installed Slack app ID")
    setup.add_argument("--general", help="Optional designated general channel ID")
    setup.add_argument("--from-db", help="Read-only SQLite backup for specific personal mappings")
    setup.add_argument("--cli", choices=PERSONAL_CLIS, help="Explicit personal default")
    setup.add_argument("--personal", nargs=2, action="append", default=[], metavar=("CHANNEL","ROOT"),
                       help="Repeat for each approved personal channel and exact checkout path")
    subparsers.add_parser("serve")
    subparsers.add_parser("demo", help="Try the TUI with isolated sample data")
    subparsers.add_parser("help")
    model_parser = subparsers.add_parser("model")
    model_parser.add_argument("model_name", nargs="?")
    stop_parser = subparsers.add_parser("stop")
    stop_parser.add_argument("--workspace", default="")
    subparsers.add_parser("exit")
    clear_db_parser = subparsers.add_parser("clear-db")
    clear_db_parser.add_argument(
        "--all",
        action="store_true",
        dest="clear_everything",
        help="Clear everything including projects and settings",
    )
    clear_db_parser.add_argument("--workspace", default="")
    return parser


def _configure_logging() -> logging.Logger:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.getLogger("slack_bolt").setLevel(logging.CRITICAL)
    logging.getLogger("slack_sdk.socket_mode").setLevel(logging.CRITICAL)
    logging.getLogger("watchfiles").setLevel(logging.WARNING)
    logging.getLogger("watchfiles.main").setLevel(logging.WARNING)
    return logging.getLogger("slacksor")


def _require_private_database(path: Path) -> None:
    """An old database can predate storage of complete user and assistant turns."""
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            info = Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SystemExit(
                "The database and SQLite sidecars must be private files you own (0600). "
                "Stop other writers and use a private backup. See PROFILES.md."
            )


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == "init-policy":
        try:
            initialize_policy(Path(args.path).expanduser(), team=args.team, owner=args.owner, app=args.app,
                              general=args.general, database=args.from_db, personal=args.personal, cli=args.cli)
        except FileExistsError:
            parser.error("Policy already exists. Choose a new path.")
        except ValueError as exc:
            parser.error(str(exc))
        except (OSError, EOFError, sqlite3.Error):
            parser.error("Check your private destination, database backup and local setup input.")
        print("Created a private policy offline. Set SLACKSOR_POLICY locally to its absolute path. "
              "Run doctor --policy PATH to verify logins. Press p in the dashboard to bind projects.")
        return
    if args.command == "repo-id":
        print(repository_id(Path(args.root).expanduser()))
        return
    if args.command == "doctor":
        if args.policy:
            try:
                policy = Policy.read(Path(args.policy).expanduser())
            except ValueError as exc:
                parser.error(str(exc))
            if not policy.projects:
                print("No agents authorized. Bind a project with p in the local dashboard.")
            failed = False
            for project in policy.projects.values():
                for profile in project.profiles.values():
                    try:
                        ready(Route(project, profile))
                        check = "API organization" if profile.env_file else "login"
                        print(f"{profile.name} {check} matches. File access follows the CLI policy.")
                    except Unavailable as exc:
                        failed = True
                        print(f"{profile.name} unavailable. {exc}")
            if failed:
                raise SystemExit(1)
        else:
            for cli in CLI_NAMES:
                try:
                    identity(cli, local_binary(cli), Path("/"))
                    print(f"{cli} local login detected. Routing requires an approved profile.")
                except Unavailable as exc:
                    print(f"{cli} unavailable. {exc}")
        return
    if args.command == "demo":
        from tui.demo import DemoServices

        demo = DemoServices()
        controller = RuntimeController(demo.db, demo, demo, demo, logging.getLogger("demo"))
        controller.demo = True
        controller.push_runtime_log("Offline demo. Changes disappear when you quit.")
        controller.push_runtime_log("Press h for keyboard shortcuts or c to inspect sample chats.")
        run_tui_app(controller=controller, on_shutdown=demo.db.close)
        return
    logger = _configure_logging()
    config = load_config()
    if args.command in (None, "serve"):
        if not config.policy_path:
            raise SystemExit(MISSING_POLICY)
        _require_private_database(config.db_path)
    runtime = SlacksorRuntime(config=config, logger=logger)
    controller = RuntimeController(
        db=runtime.db,
        slack_client=runtime.slack_adapter,
        sessions=runtime.sessions,
        cursor_client=runtime.cursor,
        logger=logger,
        connected=runtime.is_connected,
    )

    if args.command == "add-project":
        channel = args.channel or Path(args.workspace_path).name.lower()
        override = args.model_override.strip() or None
        controller.add_project(args.workspace_path, channel, override)
        return
    if args.command == "remove-project":
        workspace = str(Path(args.workspace_path).expanduser().resolve())
        controller.delete_project(workspace)
        return
    if args.command == "list-projects":
        for project in controller.get_projects():
            override = project.model_override or "none"
            print(f"{project.path} -> {project.channel} (override: {override})")
        return
    if args.command == "help":
        print(bridge_help_text(controller.get_default_model()))
        return
    if args.command == "model":
        if args.model_name:
            controller.set_default_model(args.model_name)
            print(f"Default model set to {controller.get_default_model()}")
        else:
            print(model_help_text(controller.get_default_model(), controller.list_model_options()))
        return
    if args.command == "stop":
        if args.workspace:
            workspace = str(Path(args.workspace).expanduser().resolve())
            stopped = controller.stop_workspace(workspace)
            if stopped:
                print(f"Stopped active session for {workspace}")
            else:
                print(f"No active session for {workspace}")
            return
        stopped_count = runtime.sessions.stop_all_sessions()
        print(f"Stopped {stopped_count} active session(s).")
        return
    if args.command == "exit":
        stopped_count = runtime.sessions.stop_all_sessions()
        print(f"Stopped {stopped_count} active session(s).")
        return
    if args.command == "clear-db":
        if args.clear_everything:
            confirm = input('This will delete ALL data. Type "DELETE" to confirm: ')
            if confirm.strip() != "DELETE":
                print("Aborted.")
                return
            controller.clear_all()
            print("Cleared all database data.")
        else:
            workspace = ""
            if hasattr(args, "workspace") and args.workspace:
                workspace = str(Path(args.workspace).expanduser().resolve())
            ws = workspace or None
            count = controller.clear_sessions(ws)
            scope = f" for {workspace}" if ws else ""
            print(f"Cleared {count} session(s){scope}.")
        return
    if args.command == "serve":
        runtime.serve_forever()
        return

    runtime.set_ui_log_sink(controller.push_runtime_log)
    runtime.sessions.recover_orphans()
    runtime.start_listener(dashboard=True)
    controller.profiles = runtime.profiles
    controller.drafts = runtime.router
    run_tui_app(controller=controller, on_shutdown=runtime.stop)


if __name__ == "__main__":
    main()
