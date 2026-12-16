"""Isolated sample data for trying the actual dashboard without external services."""

from pathlib import Path

from bridge_commands import SUPPORTED_MODELS
from db import Database


class DemoServices:
    """Simulate only the Slack and agent operations exposed to the dashboard."""

    def __init__(self) -> None:
        self.db = Database(Path(":memory:"))
        root = Path(__file__).resolve().parents[2]
        for index, (directory, channel, status) in enumerate(
            (
                (root, "slacksor", "running"),
                (root / "src", "development", "completed"),
                (root / "tests", "testing", "failed"),
                (root / "assets", "design", "running"),
            ),
            1,
        ):
            path = str(directory)
            channel_id = self.ensure_channel(channel)
            self.db.add_project(path, channel, channel_id, "gpt-5" if index == 2 else None)
            row = self.db.get_or_create_session(
                path, channel_id, f"170000000{index}.000001", f"demo-chat-{index}"
            )
            if status == "running":
                self.db.set_session_running(row["id"], path, 12000 + index)
            else:
                self.db.mark_session_status(row["id"], status)
                self.db.update_session_tokens(row["id"], 1410, 320, 1730)

    def list_models(self) -> list[str]:
        return list(SUPPORTED_MODELS)

    def ensure_channel(self, channel_name: str) -> str:
        return f"demo-{channel_name}"

    def get_active_for_workspace(self, workspace_path: str):
        return self.db.get_active_session_for_workspace(workspace_path)

    def list_live_sessions(self) -> list[dict]:
        return self.db.list_running_sessions()

    def stop_workspace_session(self, workspace_path: str) -> bool:
        if row := self.get_active_for_workspace(workspace_path):
            self.db.mark_session_status(row["id"], "idle")
            return True
        return False

    def kill_session(self, session_id: str, pid: int | None = None) -> bool:
        for row in self.db.list_running_sessions():
            if str(row["id"]) == session_id and row["pid"] == pid:
                return self.stop_workspace_session(row["workspace_path"])
        return False

    def stop_all_sessions(self, workspace_path: str | None = None) -> int:
        return sum(
            self.stop_workspace_session(row["workspace_path"])
            for row in self.db.list_running_sessions()
            if workspace_path is None or row["workspace_path"] == workspace_path
        )
