"""Dashboard state, controls, and navigation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Input, Static

from tui.screens.add_project import AddProjectScreen, ProjectFormResult
from tui.screens.confirm import ConfirmScreen
from tui.screens.help import HelpScreen
from tui.screens.profiles import ProfilesScreen
from tui.screens.model_select import ModelSelectScreen, ModelSelectionResult
from tui.screens.sessions import SessionDetails, SessionExplorerController, SessionExplorerScreen
from tui.screens.type_confirm import TypeConfirmScreen, clear_history_prompt
from tui.widgets import AMBER, CORAL, LILAC, MINT, MUTED, ActivityLog, RecordTable, project_name, status_text


@dataclass(frozen=True)
class Project:
    id: str
    path: str
    channel: str
    model_override: str | None
    profile_display: str = ""


@dataclass(frozen=True)
class Session:
    id: str
    project_id: str
    status: str
    pid: int | None = None
    queued: int = 0
    chat_id: str = ""
    thread_ts: str = ""


class DashboardController(SessionExplorerController, Protocol):
    demo: bool = False

    def get_projects(self) -> list[Project]: ...
    def get_sessions(self) -> list[Session]: ...
    def add_project(self, path: str, channel: str, model_override: str | None) -> None: ...
    def edit_project(self, project_id: str, path: str, channel: str, model_override: str | None) -> None: ...
    def delete_project(self, project_id: str) -> None: ...
    def kill_session(self, session_id: str, pid: int | None = None) -> bool: ...
    def append_log(self, message: str) -> None: ...
    def get_default_model(self) -> str: ...
    def set_default_model(self, model: str) -> None: ...
    def list_model_options(self) -> list[str]: ...
    def stop_workspace(self, workspace_path: str) -> bool: ...
    def drain_runtime_logs(self) -> list[str]: ...
    def push_runtime_log(self, message: str) -> None: ...
    def is_connected(self) -> bool | None: ...


class DashboardScreen(Screen):
    BINDINGS = [
        ("h,question_mark", "help", "Help"),
        ("q", "quit", "Quit"),
        ("a", "add_project", "Add"),
        ("c", "chat_sessions", "History"),
        ("m", "model", "Model"),
        ("p", "profiles", "Profiles"),
        ("slash", "search", "Search"),
        Binding("tab", "cycle(1)", "Next panel", show=False),
        Binding("shift+tab", "cycle(-1)", "Previous panel", show=False),
        Binding("1", "panel(1)", "Projects", show=False),
        Binding("2", "panel(2)", "Sessions", show=False),
        Binding("3", "panel(3)", "Activity", show=False),
        Binding("e", "edit_project", "Edit", show=False),
        Binding("d", "delete_project", "Remove", show=False),
        Binding("k", "kill_session", "Stop session", show=False),
        Binding("s", "stop", "Stop workspace", show=False),
        Binding("space", "pause", "Pause", show=False),
        Binding("x", "clear_db", "Clear history", show=False),
        Binding("b", "review_command", "Review command", show=False),
        Binding("r", "refresh", "Refresh", show=False),
        Binding("escape", "clear_search", "Clear search", show=False),
    ]

    def __init__(self, controller: DashboardController) -> None:
        super().__init__()
        self._controller = controller
        self._projects: dict[str, Project] = {}
        self._sessions: dict[str, Session] = {}
        self._model = ""
        self._connected: bool | None = None
        self._busy = ""
        self._loading = None
        self._panel = 1
        self._last_error = ""
        self.projects = RecordTable(
            ("Workspace", 10, 4), ("Channel", 9, 3), ("CLI / Model", 9, 3), id="projects-table"
        )
        self.sessions = RecordTable(
            ("ID", 4, 0),
            ("Workspace", 9, 3),
            ("Status", 10, 0),
            ("PID", 5, 0),
            ("Queue", 5, 0),
            id="sessions-table",
        )
        self.activity = ActivityLog()
        self.search = Input(
            placeholder="Filter by workspace, channel, model or session…", id="search", compact=True
        )

    def compose(self) -> ComposeResult:
        yield Static(id="summary", classes="topbar")
        yield self.search
        with Container(id="overview"):
            with Vertical(id="projects", classes="panel") as panel:
                panel.border_subtitle = "a Add  e Edit  d Remove  s Stop"
                yield Static(id="projects-empty", classes="empty")
                yield self.projects
                yield Static(id="project-path", markup=False)
            with Vertical(id="sessions", classes="panel") as panel:
                panel.border_subtitle = "Enter Details  k Stop"
                yield Static(id="sessions-empty", classes="empty")
                yield self.sessions
                yield Static(id="session-path", markup=False)
        with Vertical(id="activity", classes="panel") as panel:
            panel.border_title = "3  Activity"
            panel.border_subtitle = "Space Pause"
            yield self.activity
        yield Static(id="busy", markup=False)
        yield Footer(compact=True)

    def on_mount(self) -> None:
        self._layout_panels()
        self.projects.focus()
        self._poll_runtime_updates()
        self.set_interval(1, self._poll_runtime_updates)

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 94, "narrow")
        self.set_class(event.size.height < 21, "short")
        self.set_class(event.size.height < 17, "compact")
        if self.is_mounted:
            if self.focused in self._panels:
                self._panel = self._panels.index(self.focused) + 1
            self._layout_panels()
            self.query_one(Footer).compact = event.size.width < 65
            self._summary()

    def _summary(self) -> None:
        width = self.size.width
        line = Text(" ◆  SLACKSOR  ", style=f"bold {MINT}", no_wrap=True, overflow="ellipsis")
        if self.has_class("compact"):
            line.append("Tab Panels   ", MUTED)
        connected = self._connected
        if connected is not None:
            line.append("● Slack   " if connected else "○ Offline   ", MINT if connected else CORAL)
        elif self._controller.demo:
            line.append("DEMO   ", AMBER)
        stats = Text()
        if width >= 63 and not self.has_class("compact"):
            stats.append(f"{len(self._sessions)} active   ", "bold #e5edf7")
            stats.append(f"{sum(s.queued for s in self._sessions.values())} queued   ", MUTED)
        selected = self._projects.get(self.projects.selected_id)
        if selected and selected.profile_display:
            stats.append(selected.profile_display, LILAC)
        else:
            stats.append("Model ", MUTED)
            stats.append(self._model, LILAC)
        line.pad_right(max(0, width - line.cell_len - stats.cell_len - 2))
        line.append_text(stats)
        self.query_one("#summary", Static).update(line)

    def _log(self, message: str) -> None:
        self.activity.append(message)
        self._controller.append_log(message)

    def _error(self, message: str) -> None:
        self.activity.append(f"Error · {message}")
        self.notify(message, severity="error", markup=False)

    def _poll_runtime_updates(self) -> None:
        try:
            projects = self._controller.get_projects()
            sessions = self._controller.get_sessions()
            model = self._controller.get_default_model()
            connected = self._controller.is_connected()
            messages = self._controller.drain_runtime_logs()
        except Exception as exc:
            if self._last_error != str(exc):
                self._error(f"Refresh failed · {exc}")
            self._last_error = str(exc)
            return

        self._last_error = ""
        for message in messages:
            self.activity.append(message)
        changed = (
            projects != list(self._projects.values())
            or sessions != list(self._sessions.values())
            or self._model != model
        )
        self._model = model
        if changed:
            self._projects = {p.id: p for p in projects}
            self._sessions = {s.id: s for s in sessions}
            self._render_tables()
        if changed or self._connected != connected:
            self._connected = connected
            self._summary()

    def _render_tables(self) -> None:
        term = self.search.value.strip().casefold()
        project_rows = {
            p.id: [
                Text(project_name(p.path), "bold"),
                Text(p.channel, LILAC),
                Text(p.profile_display, AMBER if "◆" in p.profile_display else MINT) if p.profile_display else (
                    Text(f"◆ {p.model_override}", AMBER) if p.model_override else Text(self._model, MUTED)
                ),
            ]
            for p in self._projects.values()
            if term in f"{p.path} {p.channel} {p.profile_display} {p.model_override or self._model}".casefold()
        }
        session_rows = {}
        for s in self._sessions.values():
            project = self._projects.get(s.project_id)
            path = project.path if project else s.project_id
            if (
                term
                and s.project_id not in project_rows
                and term not in (f"{s.id} {path} {s.status} {s.chat_id} {s.thread_ts} {s.pid}").casefold()
            ):
                continue
            session_rows[s.id] = [
                Text(s.id, MUTED),
                Text(project_name(path), "bold"),
                status_text(s.status),
                Text(str(s.pid or "—")),
                Text(str(s.queued), AMBER if s.queued else MUTED),
            ]
        self.projects.set_records(project_rows)
        self.sessions.set_records(session_rows)
        for index, (panel, label, rows, total, hint) in enumerate(
            [
                (
                    "projects",
                    "Projects",
                    project_rows,
                    len(self._projects),
                    "Press a to map a directory to Slack.",
                ),
                (
                    "sessions",
                    "Active sessions",
                    session_rows,
                    len(self._sessions),
                    "No agents running. Press c for history.",
                ),
            ],
            1,
        ):
            count = f"{len(rows)}/{total}" if term else str(total)
            self.query_one(f"#{panel}").border_title = f"{index}  {label}  ·  {count}"
            empty = self.query_one(f"#{panel}-empty", Static)
            empty.display = not rows
            if not rows:
                empty.update("No matches. Esc clears the filter." if term else hint)
        self.projects.show_header = bool(project_rows)
        self.sessions.show_header = bool(session_rows)
        self._show_selection()

    def _show_selection(self) -> None:
        project = self._projects.get(self.projects.selected_id)
        self.query_one("#project-path", Static).update(
            (project.path + (f"  ·  {project.profile_display}" if project.profile_display else ""))
            if project else ""
        )
        session = self._sessions.get(self.sessions.selected_id)
        detail = self.query_one("#session-path", Static)
        if session and session.thread_ts:
            project = self._projects.get(session.project_id)
            name = project.channel if project else project_name(session.project_id)
            detail.update(f"{name}  ·  Thread {session.thread_ts}")
        else:
            detail.update("")

    def on_data_table_row_highlighted(self) -> None:
        self._show_selection()
        self._summary()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table is self.projects:
            self.action_edit_project()
        else:
            session = self._sessions.get(self.sessions.selected_id)
            if session:
                project = self._projects.get(session.project_id)
                self.app.push_screen(
                    SessionDetails(
                        {
                            "id": session.id,
                            "workspace_path": project.path if project else session.project_id,
                            "cursor_chat_id": session.chat_id,
                            "thread_ts": session.thread_ts,
                            "status": session.status,
                            "pid": session.pid,
                            "queued": session.queued,
                        }
                    )
                )

    @property
    def _panels(self):
        return self.projects, self.sessions, self.activity

    def _layout_panels(self) -> None:
        compact = self.has_class("compact")
        self.query_one("#overview").display = not compact or self._panel != 3
        for index, panel in enumerate(("projects", "sessions", "activity"), 1):
            self.query_one(f"#{panel}").display = not compact or self._panel == index

    def action_cycle(self, step: int) -> None:
        if self.focused in self._panels:
            index = self._panels.index(self.focused)
            self.action_panel((index + step) % 3 + 1)
        else:
            self.action_panel(self._panel)

    def action_panel(self, number: int) -> None:
        self._panel = number
        self._layout_panels()
        self._panels[number - 1].focus()

    def action_search(self) -> None:
        self.search.display = True
        self.search.focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._render_tables()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.search.display = bool(event.value.strip())
        self.action_panel(1 if self.projects.row_count else 2)

    def action_clear_search(self) -> None:
        if self._loading is not None:
            self._loading.cancel()
            return
        if self.search.display:
            self.search.value = ""
            self.search.display = False
            self.action_panel(1)

    def action_pause(self) -> None:
        self.activity.toggle_pause()
        panel = self.query_one("#activity")
        panel.border_title = "3  Activity  ·  Paused" if self.activity.paused else "3  Activity"
        panel.border_subtitle = "Space Resume" if self.activity.paused else "Space Pause"

    def action_refresh(self) -> None:
        self._poll_runtime_updates()

    def _selected_project(self) -> Project | None:
        project = self._projects.get(self.projects.selected_id)
        if not project:
            self.notify("Select a project first.")
        return project

    def _set_busy(self, text: str = "") -> None:
        self._busy = text
        banner = self.query_one("#busy", Static)
        banner.update(text)
        banner.display = bool(text)

    def _run(self, label: str, callback: Callable, done: Callable) -> None:
        if self._busy:
            self.notify(self._busy)
            return
        self._set_busy(label)
        self._perform(callback, done)

    @work
    async def _perform(self, callback: Callable, done: Callable) -> None:
        try:
            result = await self.app.run_io(callback)
        except Exception as exc:
            self._error(str(exc) or "Operation failed.")
        else:
            done(result)
        finally:
            self._set_busy()
            self._poll_runtime_updates()

    def action_add_project(self) -> None:
        self._open_editor(None)

    def action_edit_project(self) -> None:
        if project := self._selected_project():
            self._open_editor(project)

    def _load_models(self, show: Callable[[list[str]], None]) -> None:
        if self._busy:
            self.notify(self._busy)
            return
        self._set_busy("Loading models…   Esc Cancel")
        self._loading = self._fetch_models(show)

    @work
    async def _fetch_models(self, show: Callable[[list[str]], None]) -> None:
        try:
            options = await self.app.run_io(self._controller.list_model_options)
        except Exception as exc:
            self._error(f"Could not load models · {exc}")
        else:
            if self.is_current:
                show(options)
        finally:
            self._loading = None
            self._set_busy()

    def _open_editor(self, project: Project | None) -> None:
        def show(options: list[str]) -> None:
            self.app.push_screen(
                AddProjectScreen(
                    save=self._save_project,
                    model_options=options,
                    path=project.path if project else "",
                    channel=project.channel if project else "",
                    model_override=project.model_override if project else None,
                    project_id=project.id if project else None,
                ),
                self._project_saved,
            )

        self._load_models(show)

    def _save_project(self, result: ProjectFormResult) -> None:
        if result.project_id is None:
            self._controller.add_project(result.path, result.channel, result.model_override)
        else:
            self._controller.edit_project(
                result.project_id, result.path, result.channel, result.model_override
            )

    def _project_saved(self, result: ProjectFormResult | None) -> None:
        if result:
            self._log(f"Saved {result.path} → #{result.channel}")
            self.action_clear_search()
            self._poll_runtime_updates()
            for project in self._projects.values():
                if project.channel.lstrip("#") == result.channel:
                    self.projects.select_id(project.id)
                    break
            self.action_panel(1)

    def _confirm(self, message: str, label: str, operation: Callable, success: Callable) -> None:
        def confirmed(answer: bool) -> None:
            if answer:
                self._run(label, operation, success)

        self.app.push_screen(ConfirmScreen(message=message), confirmed)

    def action_delete_project(self) -> None:
        if project := self._selected_project():
            self._confirm(
                f"Remove {project.channel} and its local session history?\n\n{project.path}\n\n"
                "Your files and Slack channel will be kept.",
                "Removing project…",
                lambda: self._controller.delete_project(project.id),
                lambda _: self._log(f"Removed {project.path}"),
            )

    def action_kill_session(self) -> None:
        session = self._sessions.get(self.sessions.selected_id)
        if not session:
            self.notify("No active session selected.")
            return
        project = self._projects.get(session.project_id)
        name = project.path if project else session.project_id
        self._confirm(
            f"Stop session {session.id}?\n\n{name}",
            "Stopping agent…",
            lambda: self._controller.kill_session(session.id, session.pid),
            lambda ok: self._log(f"Stopped session {session.id}" if ok else "Session is no longer active."),
        )

    def action_stop(self) -> None:
        if project := self._selected_project():
            self._confirm(
                f"Stop the active agent for {project.channel}?\n\n{project.path}",
                "Stopping agent…",
                lambda: self._controller.stop_workspace(project.path),
                lambda ok: self._log(
                    f"Stopped {project.path}" if ok else f"No active agent for {project.path}"
                ),
            )

    def action_profiles(self) -> None:
        store = getattr(self._controller, "profiles", None)
        if store is None:
            self.notify("Profiles require an active local routing policy.")
            return
        project = self._projects.get(self.projects.selected_id)
        self.app.push_screen(ProfilesScreen(store, project.path if project else None),
                             lambda key: self._log(f"Saved profile changes · {key}") if key else None)

    def action_model(self) -> None:
        store = getattr(self._controller, "profiles", None)
        if store:
            project = self._selected_project()
            if not project:
                return
            selected = store.project_model(project.path)
            if selected:
                route, current = selected
                scope = f"{project.channel} · {route.profile.name}"

                def save(result: ModelSelectionResult | None) -> None:
                    if result:
                        self._run(
                            "Saving model…",
                            lambda: store.save_model(route, result.model),
                            lambda _: self._log(f"{scope} · Default model set to {result.model}"),
                        )

                self.app.push_screen(
                    ModelSelectScreen(list(route.profile.models), current, scope=scope), save
                )
                return
            if not store.binding(project.path):
                self.notify("Press p to bind a CLI profile first.")
                return

        def show(options: list[str]) -> None:
            self.app.push_screen(ModelSelectScreen(options, self._model), self._on_model_selected)

        self._load_models(show)

    def _on_model_selected(self, result: ModelSelectionResult | None) -> None:
        if result:
            self._run(
                "Saving model…",
                lambda: self._controller.set_default_model(result.model),
                lambda _: self._log(f"Default model set to {result.model}"),
            )

    def action_chat_sessions(self) -> None:
        self.app.push_screen(SessionExplorerScreen(controller=self._controller))

    def action_clear_db(self) -> None:
        self.app.push_screen(
            TypeConfirmScreen(message=clear_history_prompt()),
            self._on_clear_db_confirmed,
        )

    def action_review_command(self) -> None:
        if self._busy:
            self.notify(self._busy)
            return
        drafts = getattr(self._controller, "drafts", None)
        draft = drafts.pending_command() if drafts else None
        if draft is None:
            self.notify("No local command pending.")
            return

        def decide(approved: bool) -> None:
            self._run(
                "Checking command…" if approved else "Discarding command…",
                lambda: self._controller.review_command(draft, approved),
                lambda result: self.notify(result, markup=False, timeout=12),
            )

        self.app.push_screen(
            TypeConfirmScreen(
                f"Channel {draft.channel}\nIn {draft.directory}\n\n{draft.command}\n\n"
                "Only run a command you wrote and recognize. It will have your Mac account’s access.",
                confirm_word="RUN", title="Run locally with /bin/sh",
            ),
            decide,
        )

    def _on_clear_db_confirmed(self, confirmed: bool) -> None:
        if confirmed:
            self._run(
                "Clearing history…",
                self._controller.clear_sessions,
                lambda count: self._log(f"Cleared {count} session(s)."),
            )

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_quit(self) -> None:
        if self._sessions:
            self.app.push_screen(
                ConfirmScreen("Quit Slacksor and stop all active agents?"),
                lambda confirmed: self.app.exit() if confirmed else None,
            )
        else:
            self.app.exit()
