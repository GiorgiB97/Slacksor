"""Keyboard reference for the dashboard."""

from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static


class HelpScreen(ModalScreen):
    BINDINGS = [("escape,h,question_mark,q", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog", id="help-dialog") as dialog:
            dialog.border_title = "Keyboard shortcuts"
            dialog.border_subtitle = "Esc  Close"
            yield Static(
                "[b]Navigation[/]\n"
                "[#63e6c3]1  2  3[/]       Projects · Active sessions · Activity\n"
                "[#63e6c3]Tab  ⇧Tab[/]    Next or previous panel\n"
                "[#63e6c3]↑  ↓[/]         Move selection or scroll\n"
                "[#63e6c3]/  Esc[/]       Search · clear search\n"
                "[#63e6c3]c[/]            Chat history and session details\n\n"
                "[b]Projects[/]\n"
                "[#63e6c3]a  e  d[/]      Add · edit · remove mapping\n"
                "[#63e6c3]Enter[/]        Edit project or inspect session\n"
                "[#63e6c3]Ctrl+S[/]       Save a form\n"
                "[#63e6c3]p[/]            CLI profiles and project defaults\n"
                "[#63e6c3]m[/]            Model for the selected project’s default CLI\n"
                "[#ffc87a]◆[/]            Project model override\n\n"
                "[b]Operations[/]\n"
                "[#63e6c3]b[/]            Review a pending local command\n"
                "[#63e6c3]s  k[/]         Stop by project · stop by session\n"
                "[#63e6c3]Space[/]        Pause or resume activity\n"
                "[#63e6c3]End[/]          Follow latest activity in panel 3\n"
                "[#63e6c3]r  x[/]         Refresh · clear session history\n"
                "[#63e6c3]h  q[/]         Help · quit Slacksor"
            )
