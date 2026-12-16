"""Confirmation modal screen for Slacksor TUI."""

from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static


class ConfirmScreen(ModalScreen[bool]):
    """Modal that asks the user to confirm or cancel a destructive action."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, message: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self._message = message

    def compose(self) -> "ModalScreen.ComposeResult":
        with VerticalScroll(can_focus=False, id="confirm-dialog", classes="dialog danger") as dialog:
            dialog.border_title = "Confirm action"
            yield Static(self._message, markup=False, id="confirm-message")
            with Horizontal(classes="buttons", id="confirm-buttons"):
                yield Button("Confirm", variant="error", id="confirm-yes")
                yield Button("Cancel", variant="default", id="confirm-no")

    def on_mount(self) -> None:
        self.query_one("#confirm-no", Button).focus()

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")
