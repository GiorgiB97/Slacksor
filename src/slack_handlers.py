from __future__ import annotations

from dataclasses import dataclass
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from bridge_commands import SUPPORTED_MODELS, bridge_help_text, model_help_text
from db import Database
from message_translator import is_stop_command, translate_slack_message
from policy import MODEL, Policy, Project, Route
from providers import SECRET, Unavailable, ready
from session_manager import STOPPED_MESSAGE, SessionManager

LOCAL_ONLY = {
    "screen",
    "screenshot",
    "checkout",
    "stash",
    "pull",
    "blame",
    "conflicts",
    "whoami",
    "branch",
    "diff",
    "status",
    "last",
    "ls",
    "log",
    "dir",
}


class SlackClientAdapter:
    def __init__(self, web_client: WebClient, logger: Callable[[str], None] | None = None) -> None:
        self._web = web_client
        self._logger = logger
        self._presence_disabled = False

    def post_message(self, channel_id: str, text: str, thread_ts: str | None = None) -> None:
        self._web.chat_postMessage(
            channel=channel_id,
            text=text,
            thread_ts=thread_ts,
            mrkdwn=False,
            unfurl_links=False,
            unfurl_media=False,
            parse="none",
        )

    def local_channel(self, channel_id: str, team: str, *, private: bool = False) -> bool:
        info = self._web.conversations_info(channel=channel_id)["channel"]
        if private and (
            info.get("is_private") is not True
            or not (info.get("is_channel") is True or info.get("is_group") is True)
            or info.get("is_im") or info.get("is_mpim")
            or info.get("pending_shared") or info.get("pending_connected_team_ids")
            or any(t != team for t in info.get("shared_team_ids", []))
        ):
            return False
        return (
            info.get("id") == channel_id
            and info.get("is_member") is True
            and info.get("is_shared") is False
            and not info.get("is_org_shared")
            and not info.get("is_ext_shared")
            and not info.get("is_pending_ext_shared")
            and not info.get("is_archived")
            and info.get("context_team_id", team) == team
        )

    def upload_file(
        self,
        channel_id: str,
        file_path: Path,
        title: str,
        thread_ts: str | None = None,
        initial_comment: str | None = None,
    ) -> None:
        self._web.files_upload_v2(
            channel=channel_id,
            file=str(file_path),
            title=title,
            thread_ts=thread_ts,
            initial_comment=initial_comment,
        )

    def add_reaction(self, channel_id: str, timestamp: str, emoji: str) -> None:
        try:
            self._web.reactions_add(channel=channel_id, timestamp=timestamp, name=emoji)
        except SlackApiError as exc:
            error_code = str(exc.response.get("error", ""))
            if error_code == "already_reacted":
                return
            if self._logger is not None:
                self._logger(f"Slack add reaction failed: {error_code}")
            raise

    def remove_reaction(self, channel_id: str, timestamp: str, emoji: str) -> None:
        try:
            self._web.reactions_remove(channel=channel_id, timestamp=timestamp, name=emoji)
        except SlackApiError as exc:
            try:
                error_code = str(exc.response.get("error", ""))
            except Exception:
                # Slack SDK can raise with malformed/non-JSON responses.
                if self._logger is not None:
                    self._logger("Slack remove reaction failed: non_json_response")
                return
            if not error_code:
                if self._logger is not None:
                    self._logger("Slack remove reaction failed: empty_error")
                return
            if error_code in {"no_reaction", "message_not_found"}:
                return
            if self._logger is not None:
                self._logger(f"Slack remove reaction failed: {error_code}")
            return

    def get_thread_replies(self, channel_id: str, thread_ts: str) -> list[dict[str, Any]]:
        """Fetch all messages in a thread (parent + replies), sorted by ts. Returns list of dicts with ts, user, bot_id, text."""
        out: list[dict[str, Any]] = []
        cursor = None
        while True:
            response = self._web.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
                limit=200,
                cursor=cursor,
            )
            messages = response.get("messages", [])
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                ts = msg.get("ts")
                text = msg.get("text") or ""
                out.append(
                    {
                        "ts": str(ts) if ts else "",
                        "user": msg.get("user"),
                        "bot_id": msg.get("bot_id"),
                        "text": str(text),
                    }
                )
            cursor = response.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        out.sort(key=lambda m: m["ts"])
        return out

    def set_presence(self, status: str) -> None:
        """Set bot presence. status should be 'auto' (online) or 'away'."""
        if self._presence_disabled:
            return
        try:
            self._web.users_setPresence(presence=status)
        except SlackApiError as exc:
            error_code = str(exc.response.get("error", ""))
            if error_code == "missing_scope":
                self._presence_disabled = True
                if self._logger is not None:
                    self._logger(
                        "Bot presence disabled: add the 'users:write' scope "
                        "in your Slack app and reinstall to enable it"
                    )
                return
            if self._logger is not None:
                self._logger(f"Slack set presence failed: {error_code}")

    def ensure_channel(self, channel_name: str) -> str:
        normalized = channel_name.strip().lstrip("#").lower()
        cursor = None
        while True:
            response = self._web.conversations_list(
                types="public_channel",
                exclude_archived=True,
                limit=1000,
                cursor=cursor,
            )
            channels = response.get("channels", [])
            for channel in channels:
                if channel.get("name") == normalized:
                    channel_id = str(channel["id"])
                    self._web.conversations_join(channel=channel_id)
                    return channel_id
            cursor = response.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        created = self._web.conversations_create(name=normalized)
        channel_id = str(created["channel"]["id"])
        self._web.conversations_join(channel=channel_id)
        return channel_id


def _format_uptime(seconds: float) -> str:
    total = int(seconds)
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    parts: list[str] = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0:
        parts.append(f"{hours}h")
    if minutes > 0:
        parts.append(f"{minutes}m")
    parts.append(f"{secs}s")
    return " ".join(parts)


@dataclass(frozen=True, repr=False)
class CommandDraft:
    command: str
    directory: Path
    channel: str
    expires: float


def _original_command(event: dict) -> str | None:
    """Restrict drafts to plain client messages. Slack identity alone cannot authorize execution."""
    if (
        event.get("channel_type") != "group"
        or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", str(event.get("client_msg_id")))
        or set(event) - {
            "type", "text", "user", "channel", "channel_type", "ts", "event_ts", "thread_ts",
            "parent_user_id", "client_msg_id", "team", "team_id", "source_team", "user_team",
            "blocks", "user_profile",
        }
    ):
        return None
    # Decode only Slack's three escapes, once. Never translate mentions, URLs or smart quotes.
    raw = event["text"]
    if not raw.startswith("!") or "<" in raw or ">" in raw:
        return None
    text = raw.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    if "blocks" in event:
        match event["blocks"]:
            case [{"type": "rich_text", "elements": [{"type": "rich_text_section", "elements": [
                {"type": "text", "text": visible, **extra}
            ]}]}] if visible == text and not extra:
                pass
            case _:
                return None
    command = text[1:].strip(" ")
    if not command or len(command) > 2048 or not command.isprintable() or SECRET.search(command):
        return None
    return command


class SlackEventRouter:
    """Receives full envelopes exclusively from the authenticated Socket Mode callback."""

    def __init__(
        self,
        db: Database,
        sessions: SessionManager,
        slack_client: SlackClientAdapter,
        logger: Callable[[str], None],
        policy: Policy,
        bot_user: str,
        *,
        dashboard: bool = False,
    ) -> None:
        self._db = db
        self._sessions = sessions
        self._slack = slack_client
        self._logger = logger
        self.bot_user = bot_user
        self._dashboard = dashboard
        self._draft: CommandDraft | None = None
        self._started_at = time.monotonic()
        self._lock = threading.RLock()
        self.update_policy(policy)

    def update_policy(self, policy: Policy) -> None:
        with self._lock:
            self._draft = None
            self._db.reconcile_profiles(
                {
                    project.scope: {name: p.fingerprint for name, p in project.profiles.items()}
                    for project in policy.projects.values()
                }
            )
            self.policy = policy

    def pending_command(self) -> CommandDraft | None:
        with self._lock:
            if self._draft and time.monotonic() >= self._draft.expires:
                self._draft = None
            return self._draft

    def _draft_directory(self, channel: str) -> Path | None:
        project = self.policy.projects.get(channel)
        mapping = self._db.get_project_by_channel_id(channel)
        if project:
            return project.root if project.domain == "personal" and project.mapped(mapping) else None
        if channel == self.policy.general:
            return Path.home() if mapping and mapping["workspace_path"] == str(Path.home()) else None
        # A dedicated private channel can submit drafts without acquiring any project access.
        return Path.home() if not mapping else None

    def resolve_command(self, draft: CommandDraft, approved: bool) -> bool:
        """Consume exactly the draft shown on the dashboard, even on cancellation or error."""
        with self._lock:
            if self.pending_command() is not draft:
                return False
            self._draft = None
            return (
                approved and self._dashboard and self.policy.shell_channel == draft.channel
                and self._slack.local_channel(draft.channel, self.policy.team, private=True)
                and self._draft_directory(draft.channel) == draft.directory
                and time.monotonic() < draft.expires
            )

    def handle_message_event(self, body: dict) -> None:
        event = body.get("event")
        rule = self.policy
        if not isinstance(event, dict) or body.get("type") != "event_callback":
            return
        if (
            body.get("team_id") != rule.team
            or body.get("api_app_id") != rule.app
            or body.get("context_team_id", rule.team) != rule.team
            or body.get("is_ext_shared_channel")
            or event.get("type") != "message"
            or event.get("user") != rule.owner
            or event.get("user") == self.bot_user
            or event.get("channel_type") not in ("channel", "group")
            or any(
                event.get(k, rule.team) != rule.team
                for k in ("team", "team_id", "user_team", "source_team")
            )
            or any(
                k in event
                for k in (
                    "subtype",
                    "bot_id",
                    "bot_profile",
                    "app_id",
                    "edited",
                    "files",
                    "attachments",
                    "hidden",
                    "message",
                    "metadata",
                )
            )
        ):
            return
        auth = body.get("authorizations")
        if (
            not isinstance(auth, list)
            or len(auth) != 1
            or not isinstance(auth[0], dict)
            or auth[0].get("team_id") != rule.team
            or auth[0].get("is_bot") is not True
            or auth[0].get("user_id") != self.bot_user
        ):
            return
        channel, ts, raw = event.get("channel"), event.get("ts"), event.get("text")
        thread, eid, at = event.get("thread_ts", ts), body.get("event_id"), body.get("event_time")
        if not all(isinstance(v, str) and v for v in (channel, ts, thread, raw, eid)):
            return
        now = time.time()
        if (
            not re.fullmatch(r"Ev[A-Za-z0-9]{1,64}", eid)
            or not all(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", t) for t in (ts, thread))
            or thread > ts
            or type(at) is not int
            or not -30 <= now - at <= 300
            or not -30 <= now - float(ts) <= 300
            or len(raw) > 40000
            or "\0" in raw
        ):
            return
        project = rule.projects.get(channel)
        draft_request = rule.shell_channel is not None and raw.lstrip().startswith("!")
        if draft_request and channel != rule.shell_channel:
            return
        if not project and channel != rule.general and not draft_request:
            return
        text = _original_command(event) if draft_request else translate_slack_message(raw)
        if not text:
            return
        with self._lock:
            if rule is not self.policy:
                return
            scope = project.scope if project else f"general:{rule.team}:{rule.owner}:{channel}"
            if draft_request:
                if not self._dashboard or not self._slack.local_channel(channel, rule.team, private=True):
                    return
                directory = self._draft_directory(channel)
                if not directory:
                    return
                disposition = self._db.accept_event(rule.team, eid, channel, thread, ts, scope, str(directory))
                if disposition != "accepted":
                    return
                if self.pending_command():
                    notice = "A draft is pending on the Mac. This request was discarded."
                else:
                    self._draft = CommandDraft(text, directory, channel, time.monotonic() + 120)
                    notice = "Review on the Mac with b within two minutes. Nothing has run."
                    self._logger("Command pending · press b to review on this Mac.")
                self._slack.post_message(channel, notice, thread_ts=thread)
                return
            mapping = self._db.get_project_by_channel_id(channel)
            if not mapping or (project and not project.mapped(mapping)):
                return
            disposition = self._db.accept_event(
                rule.team, eid, channel, thread, ts, scope, mapping["workspace_path"]
            )
            if disposition == "ignore" or not self._slack.local_channel(channel, rule.team):
                return
            if disposition != "accepted":
                reason = (
                    "The earlier thread has no verified account binding."
                    if disposition == "legacy"
                    else "A project or profile authorization changed."
                )
                self._slack.post_message(
                    channel, reason + " Start a new thread and check cli.", thread_ts=thread
                )
                return
            self._dispatch(project, mapping, channel, thread, ts, text)

    def _dispatch(
        self, project: Project | None, mapping: dict, channel: str, thread: str, ts: str, text: str
    ) -> None:
        def reply(value: str) -> None:
            # Local account probes can take time. Recheck the audience before replying.
            if self._slack.local_channel(channel, self.policy.team):
                self._slack.post_message(channel, value, thread_ts=thread)

        words = text.split()
        command = words[0].removeprefix("/").lower()
        value = words[1] if len(words) == 2 else None
        if text.lower() in {"ping", "!ping"}:
            uptime = _format_uptime(time.monotonic() - self._started_at)
            reply(
                f"Pong! Bridge is alive.\nUptime: {uptime}\n"
                f"Active sessions: {len(self._db.list_running_sessions())}\n"
                f"Queued messages: {self._sessions.queue_depth()}"
            )
            return
        if text.lower() == "!pwd":
            reply(mapping["workspace_path"])
            return
        if project is None:
            reply("Configure a personal Grok Build, Codex or legacy Cursor profile for general locally.")
            return
        if text.startswith("!") or command in LOCAL_ONLY:
            reply("This host action requires local review on the Mac.")
            return
        if is_stop_command(text):
            stopped = self._sessions.kill_active_for_workspace(
                str(project.root), request_thread_ts=thread
            )
            reply(STOPPED_MESSAGE if stopped else "No active agent session in this thread.")
            return
        cli = self._db.thread_cli(project.scope, thread, project.default)
        profile = project.profiles.get(cli)
        if not profile:
            reply("This profile is no longer available. Start a fresh thread and check cli.")
            return
        if command in {"cli", "model", "model-override"} and len(words) > 2:
            reply("Expected a single name. See help.")
            return
        if command == "cli":
            if not value:
                reply(
                    f"Current CLI: {cli}. Project default: {project.default}. "
                    f"Approved here: {', '.join(n + ' (' + p.label + ')' for n, p in project.profiles.items())}. "
                    "Use cli NAME or cli clear in this thread. Switching shares confirmed turns."
                )
                return
            target = project.default if value.lower() == "clear" else value.lower()
            if target not in project.profiles:
                reply("CLI unavailable for this project. No transfer made.")
                return
            try:
                ready(Route(project, project.profiles[target]))
            except Unavailable as exc:
                reply(str(exc))
                return
            override = None if value.lower() == "clear" else target
            self._db.bind_profile(project.scope, thread, target, project.profiles[target].fingerprint)
            self._db.set_thread_cli(project.scope, thread, override)
            reply(f"Thread CLI set to {target}. Next message includes missing confirmed turns.")
            return

        cursor = profile.legacy_models
        key = Route(project, profile).model_key
        default = self._db.get_setting(key) or profile.model
        if cursor and profile.model == "auto":
            default = self._db.get_default_model()
        override = (
            mapping.get("default_model_override") if cursor else self._db.get_setting(key + ":override")
        )
        if command == "help":
            reply(bridge_help_text(override or default))
            return
        if command in {"model", "model-override"}:
            if not value:
                if command == "model":
                    options = list(profile.models)
                    if cursor:
                        options.extend(self._db.get_model_options_cache() or SUPPORTED_MODELS)
                    reply(f"{cli}\n" + model_help_text(default, list(dict.fromkeys(options)), override))
                else:
                    reply(
                        f"Project model override: {override}"
                        if override
                        else "No project model override set."
                    )
                return
            clear = command == "model-override" and value.lower() == "clear"
            if not clear and (
                not MODEL.fullmatch(value)
                or SECRET.search(value)
                or (not cursor and value not in profile.models)
            ):
                reply("Invalid or unapproved model. Use model to list choices.")
                return
            if command == "model":
                if cursor and profile.model == "auto":
                    self._db.set_default_model(value)
                else:
                    self._db.set_setting(key, value)
                reply(
                    f"Default model updated to {value} for {cli}."
                    + (f" Project override {override} takes precedence." if override else "")
                )
            else:
                if cursor:
                    self._db.set_project_model_override(str(project.root), None if clear else value)
                else:
                    self._db.set_setting(key + ":override", "" if clear else value)
                reply(
                    "Project model override cleared."
                    if clear
                    else f"Project model override set to {value}."
                )
            return
        if SECRET.search(text):
            reply("Possible secret withheld. Redact it and send a new message.")
            return
        self._db.bind_profile(project.scope, thread, profile.name, profile.fingerprint)
        self._slack.add_reaction(channel, ts, "eyes")
        self._sessions.handle_message(
            workspace_path=str(project.root),
            channel_id=channel,
            thread_ts=thread,
            message_ts=ts,
            prompt=text,
            model_override=override or default,
            route=Route(project, profile),
        )
