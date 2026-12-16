"""Type-to-confirm modal screen for destructive actions."""

from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static


def clear_history_prompt(workspace: str | None = None) -> str:
    scope = f"for this workspace?\n\n{workspace}" if workspace else "for ALL projects?"
    return (
        f"Stop agents, discard queued requests and delete local session records {scope}\n\n"
        "Projects, settings, transcript checkpoints and hook mappings will be kept."
    )


class TypeConfirmScreen(ModalScreen[bool]):
    """Modal that requires typing a confirmation word to proceed."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(
        self,
        message: str,
        confirm_word: str = "DELETE",
        title: str = "Clear session history",
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._message = message
        self._confirm_word = confirm_word
        self._title = title

    def compose(self) -> "ModalScreen.ComposeResult":
        with VerticalScroll(can_focus=False, id="type-confirm-dialog", classes="dialog danger") as dialog:
            dialog.border_title = self._title
            yield Static(self._message, markup=False, id="type-confirm-message")
            yield Static(
                f'Type "{self._confirm_word}" to confirm.',
                id="type-confirm-hint",
            )
            yield Input(id="type-confirm-input", placeholder=self._confirm_word)
            with Horizontal(classes="buttons", id="type-confirm-buttons"):
                yield Button("Confirm", variant="error", id="type-confirm-yes", disabled=True)
                yield Button("Cancel", variant="default", id="type-confirm-no")

    def on_mount(self) -> None:
        self.query_one("#type-confirm-input", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "type-confirm-input":
            matches = event.value.strip() == self._confirm_word
            self.query_one("#type-confirm-yes", Button).disabled = not matches

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "type-confirm-input":
            if event.value.strip() == self._confirm_word:
                self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if (
            event.button.id == "type-confirm-yes"
            and self.query_one(Input).value.strip() == self._confirm_word
        ):
            self.dismiss(True)
        else:
            self.dismiss(False)
