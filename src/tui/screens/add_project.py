"""Project mapping editor."""

from collections.abc import Callable
from dataclasses import dataclass

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static


@dataclass
class ProjectFormResult:
    project_id: str | None
    path: str
    channel: str
    model_override: str | None


class AddProjectScreen(ModalScreen[ProjectFormResult | None]):
    BINDINGS = [("escape", "cancel", "Cancel"), ("ctrl+s", "save", "Save")]
    _NO_OVERRIDE_VALUE = "__none__"

    def __init__(
        self,
        save: Callable[[ProjectFormResult], None],
        model_options: list[str],
        path: str = "",
        channel: str = "",
        model_override: str | None = None,
        project_id: str | None = None,
    ) -> None:
        super().__init__()
        self._save = save
        self._path = path
        self._channel = channel
        self._model_override = model_override
        self._model_options = model_options
        self._project_id = project_id
        self._saving = False

    def compose(self) -> ComposeResult:
        options = [("Use default model", self._NO_OVERRIDE_VALUE)]
        models = dict.fromkeys([*self._model_options, self._model_override])
        options.extend((Text(model), model) for model in models if model)
        with VerticalScroll(can_focus=False, id="form", classes="dialog") as form:
            form.border_title = "Add project" if self._project_id is None else "Edit project"
            form.border_subtitle = "Ctrl+S  Save   Esc  Cancel"
            yield Label("Workspace directory")
            yield Input(id="path-input", placeholder="~/Projects/example", value=self._path)
            yield Label("Slack channel")
            yield Input(id="channel-input", placeholder="#example", value=self._channel)
            yield Label("Personal Cursor override (legacy)")
            yield Select(
                options=options,
                allow_blank=False,
                value=self._model_override or self._NO_OVERRIDE_VALUE,
                id="model-override-select",
                disabled=not self._model_options,
            )
            yield Static("Slacksor joins or creates this public channel.", id="form-message", markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save", variant="primary", id="save")

    def on_mount(self) -> None:
        self.query_one("#path-input", Input).focus()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.height < 22, "compact")

    def action_cancel(self) -> None:
        if not self._saving:
            self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "path-input":
            self.query_one("#channel-input", Input).focus()
        else:
            self.action_save()

    def _message(self, text: str, error: bool = True) -> None:
        message = self.query_one("#form-message", Static)
        message.set_class(error, "error")
        message.update(text)
        message.scroll_visible(animate=False)

    def action_save(self) -> None:
        if self._saving:
            return
        path_input = self.query_one("#path-input", Input)
        channel_input = self.query_one("#channel-input", Input)
        path = path_input.value.strip()
        channel = channel_input.value.strip().removeprefix("#").lower()
        if not path:
            path_input.focus()
            self._message("A workspace directory is required.")
            return
        if not channel:
            channel_input.focus()
            self._message("A Slack channel is required.")
            return
        if "#" in channel or any(ch.isspace() for ch in channel):
            channel_input.focus()
            self._message("Enter one channel name without spaces or extra # signs.")
            return
        model = self.query_one("#model-override-select", Select).value
        override = model if isinstance(model, str) and model != self._NO_OVERRIDE_VALUE else None
        self._saving = True
        self._submit(ProjectFormResult(self._project_id, path, channel, override))

    @work
    async def _submit(self, result: ProjectFormResult) -> None:
        form = self.query_one("#form")
        form.disabled = True
        self._message("Saving project…", error=False)
        try:
            await self.app.run_io(self._save, result)
        except Exception as exc:
            self._saving = False
            form.disabled = False
            self._message(str(exc) or "Could not save this project.")
            self.query_one("#path-input").focus()
        else:
            self.dismiss(result)
