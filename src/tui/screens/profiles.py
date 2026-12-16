"""Edit approved profiles for the highlighted project. No credential input."""

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from tui.screens.confirm import ConfirmScreen


class ProfilesScreen(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel"), ("ctrl+s", "save", "Save")]
    FIELDS = {
        "key": "Profile ID used in Slack",
        "label": "Display name",
        "domain": "Data boundary (personal or one employer ID)",
        "email": "Expected login email (leave blank for Claude API billing)",
        "organization": "Expected organization or workspace ID",
        "binary": "CLI executable (absolute path, blank for trusted preset)",
        "config_dir": "Config directory (required for Claude Code 2.1.268+)",
        "env_file": "Claude API billing only · absolute path to private .env",
        "models": "Approved model IDs, separated by commas",
        "repos": "Approved work checkout IDs, separated by commas",
        "model": "Default model",
    }

    def __init__(self, store, workspace):
        super().__init__()
        self.store = store
        self.workspace = workspace
        self.records = store.profiles
        self.binding = store.binding(workspace)

    def compose(self) -> ComposeResult:
        items = [("Add a profile", "+")]
        for name, cfg in self.records.items():
            suffix = (
                " · default"
                if name == self.binding.get("default")
                else (" · allowed" if name in self.binding.get("profiles", []) else "")
            )
            items.append((f"{cfg.get('label', name)} ({name}){suffix}", name))
        with VerticalScroll(can_focus=False, id="form", classes="dialog") as form:
            form.border_title = "CLI profiles"
            form.border_subtitle = "Ctrl+S  Save   Esc  Cancel"
            yield Static(self.workspace or "No project selected", markup=False)
            yield Select(items, id="record", value="+", allow_blank=False)
            yield Label("Adapter")
            yield Select(
                [
                    ("Grok Build", "grok"), ("Codex", "codex"),
                    ("Claude Code", "claude"), ("Legacy Cursor", "cursor"),
                ],
                id="adapter",
                value="codex",
                allow_blank=False,
            )
            yield Label("Access for the selected project")
            yield Select(
                [
                    ("Leave unchanged", "keep"),
                    ("Allow in this project", "allow"),
                    ("Make default", "default"),
                    ("Detach", "detach"),
                ],
                id="binding",
                value="keep",
                allow_blank=False,
            )
            yield Static(
                "Use a separate directory per Claude account. Enter a file path only, never a key.",
                markup=False,
            )
            for key, label in self.FIELDS.items():
                yield Label(label)
                yield Input(
                    id="field-" + key, value={"model": "auto", "domain": "personal"}.get(key, "")
                )
            yield Label("Availability")
            yield Select(
                [("Enabled", "on"), ("Disabled", "off")], id="enabled", value="on", allow_blank=False
            )
            yield Static(
                "No shell arguments or credentials. Verify the login before enabling.",
                id="form-message",
                markup=False,
            )
            with Horizontal(classes="buttons"):
                yield Button("Remove", variant="error", id="remove", disabled=True)
                yield Button("Cancel", id="cancel")
                yield Button("Save", variant="primary", id="save")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id != "record" or not isinstance(event.value, str):
            return
        key = event.value
        cfg = self.records.get(key, {})
        values = {
            "domain": "personal",
            "model": "auto",
            **cfg,
            "key": "" if key == "+" else key,
            "repos": ", ".join(cfg.get("repos", [])),
            "models": ", ".join(cfg.get("models", [])),
        }
        for name in self.FIELDS:
            self.query_one("#field-" + name, Input).value = values.get(name, "")
        self.query_one("#field-key", Input).disabled = key != "+"
        self.query_one("#remove", Button).disabled = key == "+"
        self.query_one("#adapter", Select).value = cfg.get("cli", "codex")
        self.query_one("#enabled", Select).value = "on" if cfg.get("enabled", True) else "off"
        self.query_one("#binding", Select).value = "keep"

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _commit(self, key, cfg, action="keep") -> None:
        try:
            self.store.save(
                key, cfg, self.workspace, action, create=self.query_one("#record", Select).value == "+"
            )
        except (ValueError, OSError) as exc:
            message = self.query_one("#form-message", Static)
            message.update(str(exc) if isinstance(exc, ValueError) else "Cannot update policy file.")
            message.add_class("error")
            message.scroll_visible()
        else:
            self.dismiss(key)

    def action_save(self) -> None:
        fields = {k: self.query_one("#field-" + k, Input).value.strip() for k in self.FIELDS}
        key = fields.pop("key")
        cfg = {k: v for k, v in fields.items() if v}
        cfg["repos"] = [r.strip() for r in fields["repos"].split(",") if r.strip()]
        cfg["models"] = [m.strip() for m in fields["models"].split(",") if m.strip()]
        cfg["cli"] = self.query_one("#adapter", Select).value
        if "env_file" in cfg:
            cfg["auth"] = "api_key"
        cfg["enabled"] = self.query_one("#enabled", Select).value == "on"
        self._commit(key, cfg, self.query_one("#binding", Select).value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        elif event.button.id == "remove":
            key = self.query_one("#record", Select).value
            self.app.push_screen(
                ConfirmScreen(message=f"Remove profile {key}?"),
                lambda ok: self._commit(key, None) if ok else None,
            )
        else:
            self.action_cancel()
