"""Slacksor TUI application entry point."""

import asyncio
import logging
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypeVar

from textual.app import App

from tui.screens.dashboard import DashboardController, DashboardScreen

T = TypeVar("T")


class SlacksorApp(App):
    TITLE = "Slacksor"
    ENABLE_COMMAND_PALETTE = False
    CSS_PATH = Path(__file__).parent / "dashboard.tcss"

    def __init__(
        self,
        controller: DashboardController,
        on_shutdown: Callable[[], None],
    ) -> None:
        super().__init__()
        self._controller = controller
        self._on_shutdown = on_shutdown
        self._io = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dashboard")

    async def run_io(self, func: Callable[..., T], *args: object) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._io, func, *args)

    def on_mount(self) -> None:
        self.push_screen(DashboardScreen(controller=self._controller))

    def on_unmount(self) -> None:
        # A cancelled Textual worker may still be using the SQLite connection.
        self._io.shutdown(wait=True, cancel_futures=True)
        self._on_shutdown()


def run(controller: DashboardController, on_shutdown: Callable[[], None]) -> None:
    # StreamHandlers created before Textual starts still own the real terminal.
    # Only divert console output. Preserve files and any embedding app's handlers.
    class DashboardWarnings(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            controller.push_runtime_log(f"{record.levelname} · {record.getMessage()}")

    root = logging.getLogger()
    console = [
        handler
        for handler in root.handlers
        if isinstance(handler, logging.StreamHandler) and handler.stream in (sys.stdout, sys.stderr)
    ]
    warnings = DashboardWarnings(logging.WARNING)
    root.addHandler(warnings)
    for handler in console:
        root.removeHandler(handler)
    try:
        SlacksorApp(controller=controller, on_shutdown=on_shutdown).run()
    finally:
        for handler in console:
            root.addHandler(handler)
        root.removeHandler(warnings)
