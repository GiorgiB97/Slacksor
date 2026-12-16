from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from session_manager import ActiveProcess, SessionManager

from config import AppConfig
from db import Database
import slacksor
from slacksor import RuntimeController, SlacksorRuntime, _build_parser, main


class FakeSlackAdapter:
    def __init__(self) -> None:
        self.channels: dict[str, str] = {}
        self.presence_calls: list[str] = []

    def ensure_channel(self, channel_name: str) -> str:
        channel_id = f"C_{channel_name}"
        self.channels[channel_name] = channel_id
        return channel_id

    def set_presence(self, status: str) -> None:
        self.presence_calls.append(status)


class FakeSessions:
    def __init__(self) -> None:
        self.killed: list[str] = []

    def get_active_for_workspace(self, workspace_path: str) -> None:
        return None

    def kill_active_for_workspace(self, workspace_path: str) -> None:
        self.killed.append(workspace_path)

    def stop_workspace_session(self, workspace_path: str) -> bool:
        self.killed.append(workspace_path)
        return True


class FakeCursorClient:
    def __init__(self) -> None:
        self.models = ["auto", "gpt-5.3-codex"]
        self.calls = 0

    def list_models(self) -> list[str]:
        self.calls += 1
        return list(self.models)


def test_build_parser_accepts_commands() -> None:
    parser = _build_parser()
    parsed = parser.parse_args(["add-project", "/tmp/a", "--channel", "proj-a"])
    assert parsed.command == "add-project"
    assert parsed.workspace_path == "/tmp/a"
    assert parsed.channel == "proj-a"
    parsed_model = parser.parse_args(["model", "gpt-5"])
    assert parsed_model.command == "model"
    assert parsed_model.model_name == "gpt-5"


def test_runtime_controller_project_crud(database: Database, tmp_path: Path) -> None:
    slack = FakeSlackAdapter()
    sessions = FakeSessions()
    cursor = FakeCursorClient()
    controller = RuntimeController(
        db=database,
        slack_client=slack,  # type: ignore[arg-type]
        sessions=sessions,  # type: ignore[arg-type]
        cursor_client=cursor,  # type: ignore[arg-type]
        logger=logging.getLogger("test"),
    )
    controller.add_project(str(tmp_path), "my-channel", None)
    projects = controller.get_projects()
    assert len(projects) == 1
    assert projects[0].channel == "#my-channel"
    controller.edit_project(projects[0].id, str(tmp_path), "my-channel-2", "gpt-5")
    projects_after = controller.get_projects()
    assert projects_after[0].channel == "#my-channel-2"
    assert controller.list_model_options() == ["auto", "gpt-5.3-codex"]
    assert cursor.calls == 1
    assert controller.list_model_options() == ["auto", "gpt-5.3-codex"]
    assert cursor.calls == 1
    controller.delete_project(projects_after[0].id)
    assert controller.get_projects() == []


def test_runtime_start_listener_and_stop(tmp_path: Path, monkeypatch) -> None:
    class FakeWebClient:
        def __init__(self, token: str) -> None:
            self.token = token
            self.presence_calls: list[str] = []

        def auth_test(self):
            return dict(ok=True, team_id="TUNIT", bot_id="BTEST", user_id="UBOT")

        def users_setPresence(self, presence: str) -> None:
            self.presence_calls.append(presence)

    class FakeBoltApp:
        def __init__(self, token: str) -> None:
            self.token = token
            self.handlers: dict[str, Any] = {}

        def event(self, name: str):
            def _decorator(func):
                self.handlers[name] = func
                return func

            return _decorator

    class FakeSocketHandler:
        def __init__(self, app: FakeBoltApp, app_token: str) -> None:
            self.app = app
            self.app_token = app_token
            self.started = False

        def start(self) -> None:
            self.started = True

    from types import SimpleNamespace
    policy = tmp_path / "policy.json"
    policy.write_text('{"owner":"UOWNER","team":"TUNIT","app":"AAPP","profiles":{},"projects":{}}')
    policy.chmod(0o600)
    monkeypatch.setattr(slacksor, "create_inhibitor", lambda **kw:
                        SimpleNamespace(activate=lambda: None, deactivate=lambda: None))
    monkeypatch.setattr(slacksor, "WebClient", FakeWebClient)
    monkeypatch.setattr(slacksor, "SlackBoltApp", FakeBoltApp)
    monkeypatch.setattr(slacksor, "SocketModeHandler", FakeSocketHandler)
    config = AppConfig(
        slack_bot_token="xoxb-test",
        slack_app_token="xapp-test",
        db_path=tmp_path / "slacksor.db",
        session_timeout_seconds=5,
        keepalive_seconds=1,
        post_chunk_size=100,
        polling_interval_seconds=0.01,
        enable_ide_transcript_mirror=False,
        enable_cursor_hooks_sync=False,
        policy_path=policy,
    )
    runtime = SlacksorRuntime(config=config, logger=logging.getLogger("test"))
    runtime.start_listener()
    assert runtime.web.presence_calls == ["auto"]
    runtime.stop()
    assert runtime.web.presence_calls == ["auto", "away"]


def test_main_command_routes(monkeypatch, tmp_path: Path) -> None:
    config = AppConfig(
        policy_path=tmp_path / "policy.json",
        slack_bot_token="xoxb-test",
        slack_app_token="xapp-test",
        db_path=tmp_path / "slacksor.db",
        session_timeout_seconds=5,
        keepalive_seconds=1,
        post_chunk_size=100,
        polling_interval_seconds=0.01,
        enable_ide_transcript_mirror=False,
        enable_cursor_hooks_sync=False,
    )

    class FakeWatcher:
        def __init__(self) -> None:
            self.started = False

        def start(self) -> None:
            self.started = True

    class FakeRuntime:
        latest = None

        def __init__(self, config: AppConfig, logger) -> None:
            del config, logger
            self.db = object()
            self.slack_adapter = object()
            self.cursor = FakeCursorClient()
            self.sessions = type(
                "Sessions",
                (),
                {
                    "recover_orphans": lambda self: None,
                    "stop_all_sessions": lambda self: 0,
                    "stop_workspace_session": lambda self, workspace_path: True,
                },
            )()
            self.watcher = FakeWatcher()
            self.started = False
            self.served = False
            self.stopped = False
            FakeRuntime.latest = self

        def is_connected(self) -> bool:
            return self.started

        def ensure_cursor_auth(self) -> None:
            self.authenticated = True

        def start_listener(self, *, dashboard=False) -> None:
            assert dashboard
            self.router = None
            self.profiles = None
            self.started = True

        def set_ui_log_sink(self, sink) -> None:
            self.sink = sink

        def serve_forever(self) -> None:
            self.served = True

        def maybe_start_transcript_mirror(self) -> None:
            self.watcher.start()

        def maybe_start_cursor_hooks_sync(self) -> None:
            return

        def stop(self) -> None:
            self.stopped = True

    class FakeController:
        latest = None

        def __init__(self, db, slack_client, sessions, cursor_client, logger, connected) -> None:
            del db, slack_client, sessions, cursor_client, logger
            self.added = None
            self.deleted = None
            self.logs: list[str] = []
            FakeController.latest = self

        def add_project(self, workspace_path: str, channel: str, model_override: str | None) -> None:
            self.added = (workspace_path, channel, model_override)

        def delete_project(self, workspace_path: str) -> None:
            self.deleted = workspace_path

        def get_projects(self):
            return [type("P", (), {"path": "/tmp/a", "channel": "#a", "model_override": None})()]

        def get_default_model(self):
            return "auto"

        def set_default_model(self, model: str) -> None:
            self.model = model

        def stop_workspace(self, workspace_path: str) -> bool:
            del workspace_path
            return True

        def push_runtime_log(self, message: str) -> None:
            self.logs.append(message)

    ran_tui = {"value": False}

    def fake_run_tui_app(controller, on_shutdown) -> None:
        del controller
        ran_tui["value"] = True
        on_shutdown()

    monkeypatch.setattr(slacksor, "load_config", lambda: config)
    monkeypatch.setattr(slacksor, "SlacksorRuntime", FakeRuntime)
    monkeypatch.setattr(slacksor, "RuntimeController", FakeController)
    monkeypatch.setattr(slacksor, "run_tui_app", fake_run_tui_app)

    monkeypatch.setattr("sys.argv", ["slacksor.py", "add-project", "/tmp/a", "--channel", "chan"])
    main()
    assert FakeController.latest.added == ("/tmp/a", "chan", None)

    monkeypatch.setattr("sys.argv", ["slacksor.py", "remove-project", "/tmp/a"])
    main()
    assert FakeController.latest.deleted == str(Path("/tmp/a").resolve())

    monkeypatch.setattr("sys.argv", ["slacksor.py", "list-projects"])
    main()

    monkeypatch.setattr("sys.argv", ["slacksor.py", "serve"])
    main()
    assert FakeRuntime.latest.served is True

    monkeypatch.setattr("sys.argv", ["slacksor.py"])
    main()
    assert ran_tui["value"] is True


@pytest.fixture
def controller(database: Database, app_config: AppConfig) -> RuntimeController:
    slack = FakeSlackAdapter()
    cursor = FakeCursorClient()
    sessions = SessionManager(database, cursor, slack, app_config, lambda _: None)
    return RuntimeController(database, slack, sessions, cursor, logging.getLogger("test"))


def test_moving_workspace_preserves_history_and_sync_state(controller, database, tmp_path):
    a = str(tmp_path)
    b = tmp_path / "moved"
    b.mkdir()
    controller.add_project(a, "alpha", None)
    row = database.get_or_create_session(a, "C_alpha", "1.1", "chat")
    database.update_session_tokens(row["id"], 200, 50, 250)
    database.upsert_hook_conversation(a, "conv", "C_alpha", "1.1", "chat")
    database.upsert_transcript_state("file", a, "C_alpha", "1.1", 42)
    controller.edit_project(a, str(b), "alpha", "custom")
    assert database.get_project_by_workspace(a) is None
    assert database.get_session("C_alpha", "1.1")["workspace_path"] == str(b)
    assert database.get_hook_conversation(str(b), "conv")["cursor_chat_id"] == "chat"
    assert database.get_transcript_state("file")["workspace_path"] == str(b)
    for scope in (None, str(b)):
        history = controller.get_all_sessions(scope)
        assert history[0]["total_tokens"] == 250
        assert history[0]["created_at"] == row["created_at"]


def test_editor_rejects_duplicate_and_invalid_mappings(controller, tmp_path):
    a = str(tmp_path)
    b = tmp_path / "other"
    b.mkdir()
    controller.add_project(a, "#Alpha", None)
    with pytest.raises(ValueError, match="directory"):
        controller.add_project(str(tmp_path / "missing"), "missing", None)
    with pytest.raises(ValueError, match="already"):
        controller.add_project(a, "another", None)
    with pytest.raises(ValueError, match="already"):
        controller.add_project(str(b), "alpha", None)
    controller.add_project(str(b), "beta", None)
    with pytest.raises(ValueError, match="already"):
        controller.edit_project(a, str(b), "gamma", None)
    assert [p.channel for p in controller.get_projects()] == ["#alpha", "#beta"]


def test_active_project_cannot_be_deleted_or_moved(controller, database, tmp_path):
    a = str(tmp_path)
    b = tmp_path / "other"
    b.mkdir()
    controller.add_project(a, "alpha", None)
    row = database.get_or_create_session(a, "C_alpha", "1.1", "chat")
    database.set_session_running(row["id"], a, 101)
    with pytest.raises(ValueError, match="active"):
        controller.edit_project(a, str(b), "alpha", None)
    with pytest.raises(ValueError, match="active"):
        controller.delete_project(a)
    assert database.get_active_session_for_workspace(a)["pid"] == 101


def test_stale_session_confirmation_does_not_stop_successor(controller, database, tmp_path):
    a = str(tmp_path)
    controller.add_project(a, "alpha", None)
    first = database.get_or_create_session(a, "C_alpha", "1", "chat1")
    second = database.get_or_create_session(a, "C_alpha", "2", "chat2")
    database.set_session_running(second["id"], a, 102)
    stopped = []
    controller._cursor_client.terminate_process = stopped.append
    controller._sessions._active_by_workspace[a] = ActiveProcess(a, second["id"], "2", 102)
    assert not controller.kill_session(str(first["id"]))
    assert not stopped
    assert controller.get_sessions()[0].pid == 102
    assert controller.kill_session(str(second["id"]))
    assert stopped == [102]


def test_clear_history_only_stops_requested_workspace(controller, database, tmp_path):
    stopped = []
    controller._cursor_client.terminate_process = stopped.append
    for i in (1, 2):
        path = str(tmp_path / str(i))
        database.add_project(path, str(i), f"C{i}")
        row = database.get_or_create_session(path, f"C{i}", "1", "chat")
        database.set_session_running(row["id"], path, 100 + i)
    assert controller.clear_sessions(str(tmp_path / "1")) == 1
    assert stopped == [101]
    assert database.get_session("C2", "1")["status"] == "running"


def test_offline_demo_skips_user_environment_and_uses_ephemeral_history(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("demo must not configure the user's actual bridge")

    def try_demo(controller, on_shutdown):
        try:
            assert len(controller.get_projects()) > 1
            running = controller.get_sessions()[0]
            assert controller.kill_session(running.id, running.pid)
            assert controller.clear_sessions() > 0
            assert not controller.get_all_sessions()
        finally:
            on_shutdown()

    monkeypatch.setattr(slacksor, "load_config", forbidden)
    monkeypatch.setattr("cursor_hooks_sync.ensure_cursor_hook_files", forbidden)
    monkeypatch.setattr(slacksor, "SlacksorRuntime", forbidden)
    monkeypatch.setattr(slacksor, "run_tui_app", try_demo)
    monkeypatch.setattr("sys.argv", ["slacksor.py", "demo"])
    main()
    main()


def test_console_logging_stays_inside_running_tui(monkeypatch, capsys, controller):
    import sys
    import tui.app

    root = logging.getLogger()
    console = logging.StreamHandler(sys.stderr)
    root.addHandler(console)
    try:

        def simulate_runtime(self):
            logging.getLogger("slack_sdk").warning("Lost connection")
            assert "Lost connection" not in capsys.readouterr().err
            assert any("Lost connection" in line for line in controller.drain_runtime_logs())

        monkeypatch.setattr(tui.app.SlacksorApp, "run", simulate_runtime)
        tui.app.run(controller, lambda: None)
        assert console in root.handlers
    finally:
        root.removeHandler(console)


def test_starting_agent_is_visible_and_can_be_stopped_before_cursor_returns(controller, tmp_path):
    import threading

    started, release = threading.Event(), threading.Event()

    def create_chat(workspace_path):
        started.set()
        release.wait(2)
        return "unused"

    workspace = str(tmp_path)
    controller.add_project(workspace, "alpha", None)
    controller._cursor_client.create_chat = create_chat
    sender = threading.Thread(
        target=controller._sessions.handle_message,
        args=(workspace, "C_alpha", "1", "1", "run"),
    )
    sender.start()
    try:
        assert started.wait(1)
        rows = controller.get_sessions()
        assert len(rows) == 1 and rows[0].status == "starting"
        assert controller.kill_session(rows[0].id, rows[0].pid)
    finally:
        controller.stop_workspace(workspace)
        release.set()
        sender.join()
    assert controller.get_sessions() == []
    assert controller.get_all_sessions() == []


def test_moving_workspace_rolls_back_on_sync_collision(controller, database, tmp_path):
    import sqlite3

    source, dest = str(tmp_path), tmp_path / "renamed"
    dest.mkdir()
    controller.add_project(source, "alpha", None)
    database.get_or_create_session(source, "C_alpha", "1", "chat")
    database.upsert_hook_conversation(source, "conflict", "C_alpha", "1")
    database.upsert_hook_conversation(str(dest), "conflict", "C_beta", "2")
    with pytest.raises(sqlite3.IntegrityError):
        controller.edit_project(source, str(dest), "alpha", None)
    assert database.get_project_by_workspace(source)["channel_name"] == "alpha"
    assert database.get_session("C_alpha", "1")["workspace_path"] == source


def test_offline_shutdown_still_stops_agents_and_closes_database(app_config, monkeypatch):
    import sqlite3

    runtime = SlacksorRuntime(app_config, logging.getLogger("test"))
    path = str(app_config.db_path.parent)
    runtime.db.add_project(path, "test", "C_test")
    row = runtime.db.get_or_create_session(path, "C_test", "1", "chat")
    runtime.db.set_session_running(row["id"], path, 405)
    runtime.sessions._active_by_workspace[path] = ActiveProcess(path, row["id"], "1", 405)
    stopped = []
    monkeypatch.setattr(runtime.cursor, "terminate_process", stopped.append)

    def offline(presence):
        raise OSError("Slack is offline")

    monkeypatch.setattr(runtime.slack_adapter, "set_presence", offline)
    runtime.stop()
    assert stopped == [405]
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        runtime.db.list_sessions()
