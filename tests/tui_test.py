from __future__ import annotations

import asyncio

from textual.widgets import Button, DataTable, Input, Select

from tui.app import SlacksorApp
from tui.screens.confirm import ConfirmScreen
from tui.screens.dashboard import DashboardController, Project, Session


class FakeController(DashboardController):
    def __init__(self) -> None:
        self.projects = [Project(id="p1", path="/tmp/proj", channel="#proj", model_override=None)]
        self.sessions = [Session(id="s1", project_id="p1", status="running")]
        self.logs: list[str] = []
        self.added: list[tuple[str, str, str | None]] = []
        self.edited: list[tuple[str, str, str, str | None]] = []
        self.deleted: list[str] = []
        self.killed: list[str] = []
        self.model = "auto"

    def get_projects(self) -> list[Project]:
        return self.projects

    def get_sessions(self) -> list[Session]:
        return self.sessions

    def add_project(self, path: str, channel: str, model_override: str | None) -> None:
        self.added.append((path, channel, model_override))

    def edit_project(self, project_id: str, path: str, channel: str, model_override: str | None) -> None:
        self.edited.append((project_id, path, channel, model_override))

    def delete_project(self, project_id: str) -> None:
        self.deleted.append(project_id)

    def kill_session(self, session_id: str, pid: int | None = None) -> bool:
        self.killed.append(session_id)
        return True

    def append_log(self, message: str) -> None:
        self.logs.append(message)

    def get_default_model(self) -> str:
        return self.model

    def set_default_model(self, model: str) -> None:
        self.model = model

    def list_model_options(self) -> list[str]:
        return ["auto", "gpt-5", "claude-sonnet-4.5"]

    def stop_workspace(self, workspace_path: str) -> bool:
        del workspace_path
        return True

    def drain_runtime_logs(self) -> list[str]:
        return []


def test_dashboard_tables_render() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            del pilot
            dashboard = app.screen
            projects = dashboard.query_one("#projects-table", DataTable)
            sessions = dashboard.query_one("#sessions-table", DataTable)
            assert projects.row_count == 1
            assert sessions.row_count == 1

    asyncio.run(_run())


def test_add_project_modal_submission() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            dashboard.action_add_project()
            await pilot.pause()
            modal = app.screen
            path_input = modal.query_one("#path-input", Input)
            channel_input = modal.query_one("#channel-input", Input)
            override_select = modal.query_one("#model-override-select", Select)
            path_input.value = "/tmp/new-proj"
            channel_input.value = "new-chan"
            override_select.value = "gpt-5"
            save_button = modal.query_one("#save")
            save_button.press()
            await pilot.pause()
            assert controller.added == [("/tmp/new-proj", "new-chan", "gpt-5")]

    asyncio.run(_run())


def test_dashboard_edit_delete_kill() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            projects = dashboard.query_one("#projects-table", DataTable)
            sessions = dashboard.query_one("#sessions-table", DataTable)
            projects.move_cursor(row=0, column=0)
            sessions.move_cursor(row=0, column=0)
            dashboard.action_edit_project()
            await pilot.pause()
            modal = app.screen
            path_input = modal.query_one("#path-input", Input)
            channel_input = modal.query_one("#channel-input", Input)
            override_select = modal.query_one("#model-override-select", Select)
            path_input.value = "/tmp/proj-edit"
            channel_input.value = "proj-edit"
            override_select.value = "auto"
            modal.query_one("#save").press()
            await pilot.pause()
            dashboard = app.screen
            projects = dashboard.query_one("#projects-table", DataTable)
            sessions = dashboard.query_one("#sessions-table", DataTable)
            projects.move_cursor(row=0, column=0)
            sessions.move_cursor(row=0, column=0)

            dashboard.action_delete_project()
            await pilot.pause()
            confirm = app.screen
            assert isinstance(confirm, ConfirmScreen)
            confirm.query_one("#confirm-yes", Button).press()
            await pilot.pause()

            dashboard = app.screen
            sessions = dashboard.query_one("#sessions-table", DataTable)
            sessions.move_cursor(row=0, column=0)
            dashboard.action_kill_session()
            await pilot.pause()
            confirm = app.screen
            assert isinstance(confirm, ConfirmScreen)
            confirm.query_one("#confirm-yes", Button).press()
            await pilot.pause()

            dashboard = app.screen
            dashboard.action_model()
            await pilot.pause()
            model_modal = app.screen
            model_select = model_modal.query_one("#model-select-input", Select)
            model_select.value = "gpt-5"
            model_modal.query_one("#save").press()
            await pilot.pause()
            assert controller.model == "gpt-5"
            await pilot.press("h", "escape", "s", "escape", "q")
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("escape")
            assert app.screen is dashboard
            assert controller.edited
            assert controller.deleted
            assert controller.killed

    asyncio.run(_run())


def test_delete_project_cancel_does_nothing() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            projects = dashboard.query_one("#projects-table", DataTable)
            projects.move_cursor(row=0, column=0)

            dashboard.action_delete_project()
            await pilot.pause()
            confirm = app.screen
            assert isinstance(confirm, ConfirmScreen)
            confirm.query_one("#confirm-no", Button).press()
            await pilot.pause()

            assert controller.deleted == []

    asyncio.run(_run())


def test_kill_session_cancel_does_nothing() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            sessions = dashboard.query_one("#sessions-table", DataTable)
            sessions.move_cursor(row=0, column=0)

            dashboard.action_kill_session()
            await pilot.pause()
            confirm = app.screen
            assert isinstance(confirm, ConfirmScreen)
            confirm.query_one("#confirm-no", Button).press()
            await pilot.pause()

            assert controller.killed == []

    asyncio.run(_run())


def test_confirm_screen_escape_dismisses() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller=controller, on_shutdown=lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            projects = dashboard.query_one("#projects-table", DataTable)
            projects.move_cursor(row=0, column=0)

            dashboard.action_delete_project()
            await pilot.pause()
            confirm = app.screen
            assert isinstance(confirm, ConfirmScreen)
            confirm.action_cancel()
            await pilot.pause()

            assert controller.deleted == []

    asyncio.run(_run())


def screen_text(app: SlacksorApp) -> str:
    return "\n".join(line.text for line in app.screen._compositor.render_strips())


def test_poll_preserves_target_when_sessions_change_and_refreshes_model() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.sessions.append(Session("s2", "p2", "running"))
        controller.projects.append(Project("p2", "/other", "#other", None))
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            sessions = dashboard.query_one("#sessions-table", DataTable)
            sessions.focus()
            await pilot.press("down")
            controller.sessions.insert(0, Session("s0", "p0", "running"))
            controller.projects[1] = Project("p2", "/other", "#renamed", None)
            controller.model = "new-default"
            dashboard._poll_runtime_updates()
            await pilot.pause()
            assert sessions.cursor_row == 2
            assert "#renamed" in screen_text(app)
            assert "new-default" in screen_text(app)
            await pilot.press("k")
            controller.sessions.pop()
            await pilot.click("#confirm-yes")
            assert controller.killed == ["s2"]

    asyncio.run(_run())


def test_stop_uses_workspace_path_and_needs_confirmation() -> None:
    async def _run() -> None:
        controller = FakeController()
        stopped = []
        controller.stop_workspace = lambda path: stopped.append(path) or True
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            await pilot.press("s")
            assert not stopped
            await pilot.press("escape", "s")
            await pilot.click("#confirm-yes")
            assert stopped == ["/tmp/proj"]

    asyncio.run(_run())


def test_dashboard_search_help_and_focus_on_small_screen() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.projects.append(Project("p2", "/tmp/[test]", "#beta", None))
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test(size=(54, 18)) as pilot:
            dashboard = app.screen
            await pilot.pause()
            assert "Help" in screen_text(app) and "Quit" in screen_text(app)
            await pilot.press("h")
            assert "Projects" in screen_text(app) and app.screen is not dashboard
            await pilot.press("escape", "slash", "b", "e", "t", "a", "enter")
            assert app.screen is dashboard
            assert dashboard.query_one("#projects-table", DataTable).row_count == 1
            assert "[test]" in screen_text(app)
            await pilot.press("escape", "2")
            assert dashboard.query_one("#projects-table", DataTable).row_count == 2
            assert app.focused.id == "sessions-table"
            await pilot.resize_terminal(120, 32)
            assert app.focused.id == "sessions-table"
            assert dashboard.query_one("#log").region.height > 1

    asyncio.run(_run())


def test_activity_handles_literal_markup_and_pause() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            await pilot.press("3", "space")
            controller.drain_runtime_logs = lambda: ["[red]failed[/red]"]
            dashboard._poll_runtime_updates()
            controller.drain_runtime_logs = lambda: []
            await pilot.pause()
            assert "failed" not in screen_text(app)
            await pilot.press("space")
            assert "[red]failed[/red]" in screen_text(app)

    asyncio.run(_run())


def test_editor_validation_and_retry_after_slack_error() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            await pilot.press("a")
            editor = app.screen
            await pilot.click("#save")
            assert "required" in screen_text(app).lower()
            path = editor.query_one("#path-input", Input)
            path.value = "/tmp/new"
            channel = editor.query_one("#channel-input", Input)
            channel.value = "bad name"
            await pilot.press("ctrl+s")
            assert not controller.added and "spaces" in screen_text(app)

            def unavailable(*args):
                raise RuntimeError("Slack [unavailable]")

            channel.value = "#Example"
            add_project = controller.add_project
            controller.add_project = unavailable
            await pilot.press("ctrl+s")
            assert "Slack [unavailable]" in screen_text(app)
            assert app.screen is editor and path.value == "/tmp/new"
            controller.add_project = add_project
            await pilot.press("ctrl+s")
            assert controller.added == [("/tmp/new", "example", None)]

    asyncio.run(_run())


def test_history_filter_search_and_full_session_details() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.get_project_paths = lambda: ["/tmp/a", "/tmp/b"]
        rows = [
            dict(
                id=1,
                workspace_path="/tmp/a",
                cursor_chat_id="long-chat-1234567890",
                status="completed",
                thread_ts="123.456",
                total_tokens=512,
            ),
            dict(id=2, workspace_path="/tmp/b", cursor_chat_id="other", status="failed"),
        ]
        controller.get_all_sessions = lambda workspace_path=None: [
            r for r in rows if not workspace_path or r["workspace_path"] == workspace_path
        ]
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            await pilot.press("c")
            assert "All projects" in screen_text(app)
            table = app.screen.query_one("#session-explorer-table", DataTable)
            assert table.row_count == 2
            await pilot.press("slash", "f", "a", "i", "l", "enter")
            assert table.row_count == 1 and "other" in screen_text(app)
            await pilot.press("escape")
            assert table.row_count == 2
            app.screen.query_one("#session-project-filter", Select).value = "/tmp/a"
            await pilot.pause()
            assert table.row_count == 1
            table.focus()
            await pilot.press("enter")
            detail = screen_text(app)
            assert "long-chat-1234567890" in detail and "123.456" in detail and "512" in detail
            await pilot.press("escape", "escape")
            assert app.screen is dashboard

    asyncio.run(_run())


def test_short_terminal_shows_selected_panel_and_tab_cycles() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test(size=(42, 12)) as pilot:
            await pilot.pause()
            assert "#proj" in screen_text(app)
            await pilot.press("tab")
            assert "s1" in screen_text(app) and app.focused.id == "sessions-table"
            await pilot.press("tab")
            assert app.focused.id == "log" and "Activity" in screen_text(app)
            await pilot.press("shift+tab", "1")
            assert "#proj" in screen_text(app)
            await pilot.resize_terminal(115, 30)
            await pilot.pause()
            for name in ("#proj", "s1", "Activity"):
                assert name in screen_text(app)

    asyncio.run(_run())


def test_keyboard_model_selection_starts_at_current_including_custom_models() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.model = "custom-local"
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            await pilot.press("m")
            assert isinstance(app.focused, Select)
            assert app.focused.value == "custom-local"
            await pilot.press("enter", "home", "down", "enter", "ctrl+s")
            assert controller.model == "gpt-5"
            assert "gpt-5" in screen_text(app)

    asyncio.run(_run())


def test_activity_follows_bursts_but_not_while_scrolled_up() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            await pilot.press("3")
            controller.drain_runtime_logs = lambda: [f"line {i}" for i in range(60)]
            dashboard._poll_runtime_updates()
            controller.drain_runtime_logs = lambda: []
            await pilot.pause()
            assert "line 59" in screen_text(app)
            await pilot.press("home")
            await pilot.pause(0.2)
            assert "line 0" in screen_text(app)
            controller.drain_runtime_logs = lambda: ["newest entry"]
            dashboard._poll_runtime_updates()
            controller.drain_runtime_logs = lambda: []
            await pilot.pause()
            assert "line 0" in screen_text(app)
            await pilot.press("end")
            await pilot.pause(0.2)
            assert "newest entry" in screen_text(app)

    asyncio.run(_run())


def test_slow_model_load_is_dismissible_and_does_not_steal_focus() -> None:
    import threading

    async def _run() -> None:
        controller = FakeController()
        ready = threading.Event()
        controller.list_model_options = lambda: ready.wait(2) and ["auto"]
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            await pilot.press("m", "escape", "2")
            ready.set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app.screen is dashboard
            assert app.focused.id == "sessions-table"

    asyncio.run(_run())


def test_short_editor_and_confirmation_are_keyboard_accessible() -> None:
    async def _run() -> None:
        controller = FakeController()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test(size=(48, 16)) as pilot:
            await pilot.press("a")
            assert "Cancel" in screen_text(app) and app.screen.can_view_entire(app.screen.query_one("#save"))
            await pilot.press("escape", "d")
            assert app.focused.id == "confirm-no"
            await pilot.press("tab")
            assert app.focused.id == "confirm-yes"
            await pilot.press("escape")
            assert not controller.deleted

    asyncio.run(_run())


def test_history_clear_is_scoped_and_requires_typed_confirmation() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.get_project_paths = lambda: ["/tmp/a", "/tmp/b"]
        rows = [
            dict(id=1, workspace_path="/tmp/a", status="completed"),
            dict(id=2, workspace_path="/tmp/b", status="completed"),
        ]
        controller.get_all_sessions = lambda workspace_path=None: [
            row for row in rows if not workspace_path or workspace_path == row["workspace_path"]
        ]

        def clear(workspace_path=None):
            removed = controller.get_all_sessions(workspace_path)
            for row in removed:
                rows.remove(row)
            return len(removed)

        controller.clear_sessions = clear
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            await pilot.press("c")
            history = app.screen
            history.query_one(Select).value = "/tmp/a"
            await pilot.pause()
            await pilot.press("x")
            assert app.screen is not history and "/tmp/a" in screen_text(app)
            await pilot.press("d", "enter")
            assert len(rows) == 2
            app.screen.query_one("#type-confirm-input", Input).value = "DELETE"
            await pilot.press("enter")
            assert [row["id"] for row in rows] == [2]
            assert app.screen is history
            assert history.query_one(DataTable).row_count == 0

    asyncio.run(_run())


def test_empty_dashboard_can_add_and_refresh_after_transient_error() -> None:
    async def _run() -> None:
        controller = FakeController()
        controller.projects.clear()
        controller.sessions.clear()
        app = SlacksorApp(controller, lambda: None)
        async with app.run_test() as pilot:
            dashboard = app.screen
            assert "Press a" in screen_text(app)
            await pilot.press("a", "escape")
            controller.get_projects = lambda: (_ for _ in ()).throw(RuntimeError("locked"))
            dashboard._poll_runtime_updates()
            await pilot.pause()
            assert "locked" in screen_text(app)
            controller.get_projects = lambda: [Project("new", "/tmp/ok", "#ok", None)]
            await pilot.press("r")
            assert "#ok" in screen_text(app)

    asyncio.run(_run())
