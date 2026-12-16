"""Default model selector."""

from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Select, Static


@dataclass
class ModelSelectionResult:
    model: str


class ModelSelectScreen(ModalScreen[ModelSelectionResult | None]):
    BINDINGS = [("escape", "cancel", "Cancel"), ("ctrl+s", "save", "Save")]

    def __init__(self, options: list[str], current_model: str, *, scope: str = "") -> None:
        super().__init__()
        self._scope = scope
        self._options = list(dict.fromkeys(["auto", *options] + ([] if scope else [current_model])))
        self._current_model = current_model if current_model in self._options else "auto"

    def compose(self) -> ComposeResult:
        with VerticalScroll(can_focus=False, id="model-select-form", classes="dialog") as form:
            form.border_title = "Default model"
            form.border_subtitle = "Ctrl+S  Save   Esc  Cancel"
            yield Static(
                f"{self._scope} · Project overrides still take precedence."
                if self._scope else "Applies to new requests in projects without an override.",
                markup=False,
            )
            yield Select(
                options=[(Text(model), model) for model in self._options],
                allow_blank=False,
                value=self._current_model,
                id="model-select-input",
            )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save", variant="primary", id="save")

    def on_mount(self) -> None:
        self.query_one(Select).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_save(self) -> None:
        value = self.query_one("#model-select-input", Select).value
        if isinstance(value, str) and value:
            self.dismiss(ModelSelectionResult(model=value))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()
