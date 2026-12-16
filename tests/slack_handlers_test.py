from __future__ import annotations

from pathlib import Path

import slack_handlers
from slack_handlers import SlackClientAdapter, _format_uptime


class FakeWeb:
    def __init__(self) -> None:
        self.joined: list[str] = []
        self.created: list[str] = []
        self.channels = [{"id": "C1", "name": "existing"}]

    def conversations_list(self, types: str, exclude_archived: bool, limit: int, cursor=None):
        del types, exclude_archived, limit, cursor
        return {"channels": self.channels, "response_metadata": {"next_cursor": ""}}

    def conversations_join(self, channel: str) -> None:
        self.joined.append(channel)

    def conversations_create(self, name: str):
        self.created.append(name)
        return {"channel": {"id": "C_NEW"}}


def test_get_thread_replies_returns_sorted_messages() -> None:
    class WebWithReplies:
        def conversations_replies(self, channel: str, ts: str, limit: int, cursor: str | None = None):
            del channel, ts, limit
            if cursor:
                return {"messages": [], "response_metadata": {"next_cursor": ""}}
            return {
                "messages": [
                    {"ts": "10.2", "user": "U1", "text": "second"},
                    {"ts": "10.0", "user": None, "bot_id": "B1", "text": "first"},
                ],
                "response_metadata": {"next_cursor": ""},
            }

    adapter = SlackClientAdapter(WebWithReplies())  # type: ignore[arg-type]
    replies = adapter.get_thread_replies("C1", "10.0")
    assert len(replies) == 2
    assert replies[0]["ts"] == "10.0"
    assert replies[0]["text"] == "first"
    assert replies[1]["ts"] == "10.2"
    assert replies[1]["text"] == "second"


def test_ensure_channel_existing() -> None:
    fake = FakeWeb()
    adapter = SlackClientAdapter(fake)  # type: ignore[arg-type]
    channel_id = adapter.ensure_channel("existing")
    assert channel_id == "C1"
    assert fake.joined == ["C1"]


def test_ensure_channel_create_new() -> None:
    fake = FakeWeb()
    fake.channels = []
    adapter = SlackClientAdapter(fake)  # type: ignore[arg-type]
    channel_id = adapter.ensure_channel("newchan")
    assert channel_id == "C_NEW"
    assert fake.created == ["newchan"]


def test_slack_client_adapter_uploads_file() -> None:
    class WebWithUploads:
        def __init__(self) -> None:
            self.uploads: list[dict] = []

        def files_upload_v2(self, **kwargs):
            self.uploads.append(kwargs)
            return {"ok": True}

    fake = WebWithUploads()
    adapter = SlackClientAdapter(fake)  # type: ignore[arg-type]
    adapter.upload_file(
        "C1",
        Path("/tmp/screenshot-test.png"),
        title="Screenshot",
        thread_ts="10.1",
        initial_comment="Captured.",
    )
    assert fake.uploads == [
        {
            "channel": "C1",
            "file": "/tmp/screenshot-test.png",
            "title": "Screenshot",
            "thread_ts": "10.1",
            "initial_comment": "Captured.",
        }
    ]


def test_format_uptime() -> None:
    assert _format_uptime(0) == "0s"
    assert _format_uptime(59) == "59s"
    assert _format_uptime(60) == "1m 0s"
    assert _format_uptime(3661) == "1h 1m 1s"
    assert _format_uptime(90061) == "1d 1h 1m 1s"


def test_set_presence_calls_web_client() -> None:
    class WebWithPresence:
        def __init__(self) -> None:
            self.presence_calls: list[str] = []

        def users_setPresence(self, presence: str) -> None:
            self.presence_calls.append(presence)

    web = WebWithPresence()
    adapter = SlackClientAdapter(web)  # type: ignore[arg-type]
    adapter.set_presence("auto")
    adapter.set_presence("away")
    assert web.presence_calls == ["auto", "away"]


def test_set_presence_logs_error_on_failure(monkeypatch) -> None:
    class FakeSlackApiError(Exception):
        def __init__(self) -> None:
            self.response = {"error": "not_allowed"}

    class FailingWeb:
        def users_setPresence(self, presence: str) -> None:
            del presence
            raise FakeSlackApiError()

    monkeypatch.setattr(slack_handlers, "SlackApiError", FakeSlackApiError)
    logs: list[str] = []
    adapter = SlackClientAdapter(FailingWeb(), logger=logs.append)  # type: ignore[arg-type]
    adapter.set_presence("auto")
    assert len(logs) == 1
    assert "not_allowed" in logs[0]


def test_set_presence_missing_scope_disables_future_calls(monkeypatch) -> None:
    class FakeSlackApiError(Exception):
        def __init__(self) -> None:
            self.response = {"error": "missing_scope"}

    class FailingWeb:
        def __init__(self) -> None:
            self.call_count = 0

        def users_setPresence(self, presence: str) -> None:
            del presence
            self.call_count += 1
            raise FakeSlackApiError()

    monkeypatch.setattr(slack_handlers, "SlackApiError", FakeSlackApiError)
    logs: list[str] = []
    web = FailingWeb()
    adapter = SlackClientAdapter(web, logger=logs.append)  # type: ignore[arg-type]
    adapter.set_presence("auto")
    adapter.set_presence("away")
    assert web.call_count == 1
    assert len(logs) == 1
    assert "users:write" in logs[0]


def test_remove_reaction_non_json_error_does_not_raise(monkeypatch) -> None:
    class FakeSlackApiError(Exception):
        def __init__(self) -> None:
            self.response = object()

    class BrokenWeb(FakeWeb):
        def reactions_remove(self, channel: str, timestamp: str, name: str) -> None:
            del channel, timestamp, name
            raise FakeSlackApiError()

    monkeypatch.setattr(slack_handlers, "SlackApiError", FakeSlackApiError)
    adapter = SlackClientAdapter(BrokenWeb(), logger=lambda _: None)  # type: ignore[arg-type]
    adapter.remove_reaction("C1", "10.1", "eyes")
