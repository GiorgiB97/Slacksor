"""Filter and inspect recorded Slack threads."""

from __future__ import annotations

from typing import Any, Protocol

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Input, Select, Static

from tui.screens.type_confirm import TypeConfirmScreen, clear_history_prompt
from tui.widgets import LILAC, MINT, MUTED, RecordTable, project_name, status_text


class SessionExplorerController(Protocol):
    def clear_sessions(self, workspace_path: str | None = None) -> int: ...
    def get_project_paths(self) -> list[str]: ...
    def get_all_sessions(self, workspace_path: str | None = None) -> list[dict[str, Any]]: ...


class SessionDetails(ModalScreen):
    BINDINGS = [("escape,q", "dismiss", "Close")]

    def __init__(self, row: dict[str, Any]) -> None:
        super().__init__()
        self.row = row

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog") as dialog:
            dialog.border_title = "Session details"
            dialog.border_subtitle = "Esc  Back"
            info = Text()
            for label, key in (
                ("Session", "id"),
                ("Status", "status"),
                ("Workspace", "workspace_path"),
                ("Slack ID", "channel_id"),
                ("Thread", "thread_ts"),
                ("Grok session", "grok_session_id"),
                ("Chat ID", "cursor_chat_id"),
                ("PID", "pid"),
                ("Queued", "queued"),
                ("Created UTC", "created_at"),
                ("Active UTC", "last_active_at"),
                ("Input tokens", "prompt_tokens"),
                ("Output tokens", "completion_tokens"),
                ("Total tokens", "total_tokens"),
            ):
                if self.row.get(key) is not None:
                    info.append(f"{label:<15}", MUTED)
                    info.append(f"{self.row[key]}\n")
            yield Static(info)
            yield Button("Close", id="close")

    def on_button_pressed(self) -> None:
        self.dismiss()


_ALL = "__all__"


class SessionExplorerScreen(Screen):
    BINDINGS = [
        ("escape", "back", "Back"),
        ("slash", "search", "Search"),
        ("r", "refresh", "Refresh"),
        ("x", "clear", "Clear"),
        ("q", "close", "Close"),
    ]

    def __init__(self, controller: SessionExplorerController) -> None:
        super().__init__()
        self._controller = controller
        self._rows: dict[str, dict[str, Any]] = {}
        self._paths: list[str] = []
        self._clearing = False
        self.table = RecordTable(
            ("ID", 4, 0),
            ("Project", 9, 2),
            ("Status", 11, 0),
            ("Chat ID", 10, 3),
            ("Last active UTC", 16, 0),
            ("Tokens", 7, 0),
            ("Created UTC", 16, 0),
            id="session-explorer-table",
        )
        self.search = Input(id="history-search", placeholder="Search chats, threads, status…")
        self.project = Select(
            [("All projects", _ALL)],
            allow_blank=False,
            value=_ALL,
            id="session-project-filter",
        )

    def compose(self) -> ComposeResult:
        yield Static(Text.assemble((" ◆  SLACKSOR   ", f"bold {MINT}"), "Chat history"), classes="topbar")
        with Horizontal(id="session-filter-bar"):
            yield self.project
            yield self.search
        with Vertical(classes="panel", id="history") as panel:
            panel.border_subtitle = "Enter Details"
            yield Static(id="history-empty", classes="empty")
            yield self.table
        yield Footer(compact=True)

    def on_mount(self) -> None:
        self.table.focus()
        self.action_refresh()
        self.set_interval(5, self.action_refresh)

    def action_refresh(self) -> None:
        try:
            paths = self._controller.get_project_paths()
            selected = self.project.value
            if paths != self._paths:
                self._paths = paths
                self.project.set_options([("All projects", _ALL), *((Text(p), p) for p in paths)])
                self.project.value = selected if selected in paths else _ALL
            workspace = self.project.value
            rows = self._controller.get_all_sessions(workspace_path=None if workspace == _ALL else workspace)
        except Exception as exc:
            self.notify(f"Could not load history · {exc}", severity="error", markup=False)
            return
        if self._rows and rows == list(self._rows.values()):
            return
        self._rows = {str(row["id"]): row for row in rows}
        self._filter()

    def _filter(self) -> None:
        term = self.search.value.strip().casefold()
        records = {}
        for key, row in self._rows.items():
            if term and not any(term in str(value).casefold() for value in row.values() if value):
                continue
            records[key] = [
                Text(key, MUTED),
                Text(project_name(row["workspace_path"]), "bold"),
                status_text(row["status"]),
                Text(str(row.get("grok_session_id") or row.get("cursor_chat_id") or "—"), LILAC),
                Text(str(row.get("last_active_at") or "—")[:16]),
                Text(str(row.get("total_tokens") or "—")),
                Text(str(row.get("created_at") or "—")[:16]),
            ]
        self.table.set_records(records)
        self.table.show_header = bool(records)
        self.query_one("#history").border_title = f"Sessions  ·  {len(records)}"
        empty = self.query_one("#history-empty", Static)
        empty.display = not records
        empty.update("No matches. Esc clears the search." if term else "No sessions recorded here yet.")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value == self.project.value:
            self.action_refresh()

    def action_search(self) -> None:
        self.search.focus()

    def on_input_changed(self) -> None:
        self._filter()

    def on_input_submitted(self) -> None:
        self.table.focus()

    def action_details(self) -> None:
        if row := self._rows.get(self.table.selected_id):
            self.app.push_screen(SessionDetails(row))

    def on_data_table_row_selected(self) -> None:
        self.action_details()

    def action_clear(self) -> None:
        workspace = self.project.value
        if self._clearing or not isinstance(workspace, str):
            return
        if self.search.value:
            self.notify("Clear the text search first. History is cleared by project.")
            return
        scope = None if workspace == _ALL else workspace
        self.app.push_screen(
            TypeConfirmScreen(clear_history_prompt(scope)),
            lambda confirmed: self._clear(scope) if confirmed else None,
        )

    @work
    async def _clear(self, workspace: str | None) -> None:
        self._clearing = True
        try:
            count = await self.app.run_io(self._controller.clear_sessions, workspace)
        except Exception as exc:
            self.notify(f"Could not clear history · {exc}", severity="error", markup=False)
        else:
            self.notify(f"Cleared {count} session(s).")
            self.action_refresh()
        finally:
            self._clearing = False

    def action_back(self) -> None:
        if self.search.has_focus or self.search.value:
            self.search.value = ""
            self.table.focus()
        else:
            self.action_close()

    def action_close(self) -> None:
        if not self._clearing:
            self.app.pop_screen()
