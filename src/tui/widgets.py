"""Shared dashboard and history widgets."""

from collections import deque
from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual import events
from textual.coordinate import Coordinate
from textual.widgets import DataTable, RichLog

MINT = "#63e6c3"
LILAC = "#b5adff"
MUTED = "#95a9c0"
AMBER = "#ffc87a"
CORAL = "#ff8991"


def project_name(path: str) -> str:
    return Path(path).name or path


def status_text(status: str) -> Text:
    color = {
        "completed": MINT,
        "running": MINT,
        "failed": CORAL,
        "timeout": AMBER,
        "starting": AMBER,
    }.get(status, MUTED)
    return Text(f"● {status}", color)


class RecordTable(DataTable):
    """Keep selection by ID and drop trailing fields when the terminal narrows."""

    def __init__(self, *fields: tuple[str, int, int], id: str) -> None:
        super().__init__(
            id=id,
            cursor_type="row",
            show_row_labels=False,
            cursor_foreground_priority="renderable",
        )
        # Fields give header, minimum content width and share of spare space.
        self.fields = fields
        self._records: dict[str, list[Text]] = {}
        self._keys: list[str] = []
        self._width = 0

    @property
    def selected_id(self) -> str | None:
        return self._keys[self.cursor_row] if self.cursor_row < len(self._keys) else None

    def select_id(self, key: str) -> None:
        if key in self._records:
            self.move_cursor(row=self._keys.index(key), animate=False)

    def on_resize(self, event: events.Resize) -> None:
        if event.size.width != self._width:
            self._width = event.size.width
            self._render_records(self._records, resize=True)

    def set_records(self, records: dict[str, list[Text]]) -> None:
        if records != self._records or list(records) != self._keys:
            self._render_records(records)

    def _render_records(self, records: dict[str, list[Text]], resize: bool = False) -> None:
        fields = self.fields
        available = self._width - 1  # leave room for a vertical scrollbar
        while len(fields) > 1 and sum(w + 2 for _, w, _ in fields) > available:
            fields = fields[:-1]
        spare = max(0, available - sum(w + 2 for _, w, _ in fields))
        total = sum(weight for _, _, weight in fields) or 1
        widths = [w + spare * weight // total for _, w, weight in fields]

        def cell(value: Text, col: int) -> Text:
            text = value.copy()
            text.truncate(widths[col], overflow="ellipsis")
            return text

        if resize or list(records) != self._keys:
            selected, index = self.selected_id, self.cursor_row
            self.clear(columns=True)
            for (label, _, _), width in zip(fields, widths):
                self.add_column(label, width=width)
            self._keys = list(records)
            for key, values in records.items():
                self.add_row(*(cell(values[i], i) for i in range(len(fields))), key=key)
            if records:
                row = self._keys.index(selected) if selected in records else min(index, len(records) - 1)
                self.move_cursor(row=row, animate=False)
        else:
            for row, (key, values) in enumerate(records.items()):
                for col in range(len(fields)):
                    if values[col] != self._records[key][col]:
                        self.update_cell_at(Coordinate(row, col), cell(values[col], col))
        self._records = records


class ActivityLog(RichLog):
    """Bounded plain-text log. Retain original entries for reflow on resize."""

    def __init__(self) -> None:
        super().__init__(id="log", min_width=1, wrap=True, max_lines=2000)
        self._entries: deque[Text] = deque(maxlen=500)
        self._pending: deque[Text] = deque(maxlen=500)
        self._width = 0
        self.paused = False

    def append(self, message: str) -> None:
        entry = Text(datetime.now().strftime("%H:%M:%S  "), MUTED)
        error = any(word in message.lower() for word in ("failed", "error", "unable"))
        entry.append("┃ ", CORAL if error else MINT)
        entry.append(message, CORAL if error else "#d6e2ef")
        if self.paused:
            self._pending.append(entry)
        else:
            self._entries.append(entry)
            if self._width:
                self.write(entry, width=self._width, scroll_end=self.is_vertical_scroll_end)

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if not self.paused:
            self._entries.extend(self._pending)
            self._pending.clear()
            self._reflow()

    def on_resize(self, event: events.Resize) -> None:
        super().on_resize(event)
        width = self.scrollable_content_region.width
        if width and self._width != width:
            self._width = width
            self._reflow()

    def _reflow(self) -> None:
        if not self._width:
            return
        self.clear()
        for entry in self._entries:
            self.write(entry, width=self._width, scroll_end=False)
        self.scroll_end(animate=False)
