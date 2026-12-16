"""Offline integration. Only generated, local fake CLI programs execute."""

import asyncio
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from textual.widgets import Input, Select

import providers
from db import Database
from policy import Policy, Route, repository_id
from profiles import ProfileStore
from providers import Providers, Unavailable, ready
from session_manager import SessionManager
from slack_handlers import SlackClientAdapter, SlackEventRouter
import slacksor
from tui.app import SlacksorApp

FAKE = r"""
import json, os, pathlib, sys, time, uuid
root = pathlib.Path.cwd()
cli = pathlib.Path(sys.argv[0]).name
if cli in ("agent", "cursor-agent") and (root / "unified").exists():
    cli = "grok"
cli = "cursor" if cli=="agent" else cli
args = sys.argv[1:]
assert not set(os.environ).intersection({"SLACK_BOT_TOKEN","SLACK_APP_TOKEN","OPENAI_API_KEY",
    "ANTHROPIC_AUTH_TOKEN", "CURSOR_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "XAI_API_KEY", "GROK_API_KEY"})
if cli == "claude" and "--bare" in args:
    assert "--print" in args and args[args.index("--setting-sources")+1] == ""
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-ant-api03-synthetic-only-" + root.name + (
        "-rotated" if (root/"rotated").exists() else "")
    assert not any("sk-ant-" in arg for arg in args)
else:
    assert "ANTHROPIC_API_KEY" not in os.environ
def emit(**data):
    print(json.dumps(data), flush=True)
email = "unit@example.test"
org = "unit" if (root / ".git").exists() else ""
if os.getenv("CODEX_HOME"):
    email = pathlib.Path(os.environ["CODEX_HOME"]).name+"@example.test"
if (root / "mismatch").exists():
    email = "another@example.test"
if cli == "grok" and args == ["--version"]:
    print("grok 1.0.112" if (root/"old").exists() else "grok 2.0.21 (87734434fd21, public 1.0.112) [unified]")
elif cli == "grok" and args == ["--no-auto-update","whoami","--format","json"]:
    data = dict(isAuthenticated=True, userInfo={"email": email, "teamId": org})
    if (root/"status.json").exists(): data.update(json.loads((root/"status.json").read_text()))
    emit(**data)
elif cli == "cursor" and args == ["--version"]:
    print("2026.12.10-bbb5732")
elif cli == "cursor" and args == ["status","--format","json"]:
    emit(isAuthenticated=True,userInfo={"email":email,"teamId":org})
elif cli == "codex" and args == ["app-server","--stdio"]:
    for line in sys.stdin:
        packet = json.loads(line)
        if packet["method"] == "initialize":
            emit(id=0,result={})
        if packet["method"] == "account/read":
            assert packet["params"] == {"refreshToken":False}
            emit(id=1,result={"account":{"type":"chatgpt","email":email,"planType":"plus","workspaceId":org}})
elif cli == "claude" and args == ["--version"]:
    print(("2.1.29" if (root/"old").exists() else "2.1.268")+" (Claude Code)")
elif cli == "claude" and args == ["--help"]:
    print("  auth    Manage authentication")
elif cli == "claude" and args[-2:] == ["auth","status"]:
    (root/"status-seen").touch()
    directory = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
    options = json.loads(args[args.index("--settings")+1])
    assert options["forceLoginMethod"] == "claudeai"
    assert options["forceLoginOrgUUID"] == directory.name
    assert args[args.index("--setting-sources")+1] == ""
    data = dict(loggedIn=True,authMethod="claude.ai",email=directory.name+"@example.test",
        orgId=directory.name, configDirectory=str(directory),apiProvider="firstParty",subscriptionType="team")
    if (root/"status.json").exists(): data.update(json.loads((root/"status.json").read_text()))
    emit(**data)
else:
    assert not {"--trust","--force","--dangerously-skip-permissions",
        "--dangerously-bypass-approvals-and-sandbox"}.intersection(args)
    if cli == "codex":
        assert "--ignore-user-config" in args
        expected = "read-only" if "--skip-git-repo-check" in args else "workspace-write"
        assert args[args.index("--sandbox")+1] == expected
        native = args[args.index("resume")+1] if "resume" in args else str(uuid.uuid4())
    else:
        native = args[args.index("--resume")+1] if "--resume" in args else str(uuid.uuid4())
        if cli == "grok":
            assert {"--no-auto-update","--single","--no-memory","--verbatim"}.issubset(args)
            assert not {"--always-approve","--yolo","--continue","--print","--workspace"}.intersection(args)
            assert args[args.index("--permission-mode")+1] == "dontAsk"
            assert args[args.index("--output-format")+1] == "stream-json"
            assert args[args.index("--cwd")+1] == str(root)
            assert args[args.index("--sandbox")+1] == ("read-only" if root == pathlib.Path.home() else "workspace")
        elif cli == "claude":
            assert "--strict-mcp-config" in args and "dontAsk" in args
            assert "Bash" in args[args.index("--tools")+1]
            assert "Bash" not in args[args.index("--allowedTools")+1]
            options = json.loads(args[args.index("--settings")+1])
            if "--bare" in args:
                assert "forceLoginOrgUUID" not in options and "forceLoginMethod" not in options
            else:
                assert options["forceLoginOrgUUID"] == pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"]).name
            sandbox = options["sandbox"]
            assert sandbox["enabled"] and sandbox["failIfUnavailable"] and sandbox["autoAllowBashIfSandboxed"]
            assert not sandbox["allowUnsandboxedCommands"] and not sandbox["excludedCommands"]
        else:
            assert "--sandbox" in args and "--workspace" in args
    prompt = sys.stdin.read()
    if cli == "claude" and root.name in ("alpha","bravo"):
        state = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
        (state/"history").write_text(prompt)
        (root/"running").touch()
        for i in range(100):
            if len(list(root.parent.glob("*/running"))) == 2: break
            time.sleep(.02)
        else: sys.exit(5)
    with (root/"calls").open("a") as f:
        f.write(json.dumps(dict(cli=cli,args=args,prompt=prompt,native=native))+"\n")
    if prompt == "fail":
        print("sensitive-provider-detail",file=sys.stderr)
        sys.exit(1)
    if prompt == "hold":
        time.sleep(.4)
    answer = "reply-"+cli
    if cli == "codex":
        emit(type="thread.started",thread_id=native)
        emit(type="item.completed",item={"type":"command_execution","text":"hidden"})
        emit(type="item.completed",item={"type":"agent_message","text":answer})
        emit(type="turn.completed",usage={"input_tokens":3,"output_tokens":5})
    else:
        emit(type="system",session_id=native)
        if prompt == "stream":
            emit(type="tool_call",text="private-tool-result")
            emit(type="assistant",message={"role":"tool","content":[{"type":"text","text":"hidden"}]})
            emit(type="assistant",session_id=native,message={"role":"assistant","content":[
                {"type":"tool_use","text":"hidden"},{"type":"text","text":"first <@USER>"}]})
            for i in range(300):
                if (root/"continue-stream").exists(): break
                time.sleep(.02)
            else: sys.exit(7)
        if prompt == "secret-output":
            answer = "password=synthetic_value"
        if prompt == "slow":
            time.sleep(8)
        if prompt == "json-secret":
            answer = json.dumps({"token":"synthetic_value"})
        if prompt == "wrong-id":
            emit(type="assistant",session_id="other",message={"content":[{"type":"text","text":"hidden"}]})
        emit(type="assistant",message={"content":[{"type":"text","text":answer}]})
        emit(type="result",session_id=native,subtype="success",result=answer)
"""


def policy_data(root, directory):
    profiles = {}
    for name in ("cursor", "codex", "claude"):
        profiles[name] = dict(
            cli=name,
            domain="personal",
            email="unit@example.test",
            binary=str(directory / ("agent" if name == "cursor" else name)),
            models=["local-model"],
        )
    profiles.pop("claude")
    return dict(
        owner="UOWNER",
        team="TTEAM",
        app="AAPP",
        general="CGENERAL",
        profiles=profiles,
        projects={"CUNIT": dict(root=str(root), default="cursor", profiles=list(profiles))},
    )


class Slack:
    def __init__(self):
        self.posts = []
        self.shared = False

    def post_message(self, channel_id, text, thread_ts=None):
        self.posts.append((channel_id, text, thread_ts))

    def add_reaction(self, *args):
        pass

    remove_reaction = add_reaction

    def local_channel(self, channel, team):
        return not self.shared


def event(n, text, root=1, channel="CUNIT"):
    sec = int(time.time()) - 10
    ts = f"{sec}.{n:06}"
    return dict(
        type="event_callback",
        api_app_id="AAPP",
        team_id="TTEAM",
        authorizations=[dict(team_id="TTEAM", user_id="UBOT", is_bot=True)],
        event_time=sec,
        event_id=f"Ev{n}",
        event=dict(
            type="message",
            channel_type="channel",
            channel=channel,
            team="TTEAM",
            user="UOWNER",
            ts=ts,
            thread_ts=f"{sec}.{root:06}",
            text=text,
        ),
    )


class Bridge:
    def __init__(self, path, config):
        self.root = path / "sample"
        self.root.mkdir()
        for name in ("agent", "codex", "claude", "grok"):
            binary = path / name
            binary.write_text("#!" + sys.executable + "\n" + FAKE)
            binary.chmod(0o700)
        self.data = policy_data(self.root, path)
        self.path = path / "policy.json"
        self.path.write_text(json.dumps(self.data))
        self.path.chmod(0o600)
        self.config = config
        self.slack = Slack()
        self.sec = int(time.time()) - 10
        self.logs = []
        self.start()

    def start(self):
        self.db = Database(self.config.db_path)
        if not self.db.get_project_by_workspace(str(self.root)):
            self.db.add_project(str(self.root), "unit", "CUNIT")
        if not self.db.get_project_by_workspace(str(Path.home())):
            self.db.add_project(str(Path.home()), "general", "CGENERAL")
        self.sessions = SessionManager(self.db, None, self.slack, self.config, self.logs.append)
        self.router = SlackEventRouter(
            self.db, self.sessions, self.slack, self.logs.append, Policy.read(self.path), "UBOT"
        )
        self.store = ProfileStore(self.path, self.sessions, self.router, self.db)

    def close(self):
        self.sessions.shutdown()
        self.db.close()

    def send(self, n, text, root=1, channel="CUNIT", wait=True):
        body = event(n, text, root, channel)
        body["event"].update(ts=f"{self.sec}.{n:06}", thread_ts=f"{self.sec}.{root:06}")
        self.router.handle_message_event(body)
        if wait:
            self.wait()
        return body

    def wait(self):
        for _ in range(600):
            if not self.sessions.get_active_for_workspace(str(self.root)):
                return
            time.sleep(0.01)
        pytest.fail("agent still running")

    @property
    def calls(self):
        record = self.root / "calls"
        return [json.loads(x) for x in record.read_text().splitlines()] if record.exists() else []


@pytest.fixture
def bridge(tmp_path, app_config, monkeypatch):
    for key in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CURSOR_API_KEY",
        "SLACK_BOT_TOKEN",
        "SLACK_APP_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "GROK_API_KEY",
        "XAI_API_KEY",
    ):
        monkeypatch.setenv(key, "fake-conflict")
    b = Bridge(tmp_path, app_config)
    yield b
    b.close()


def mock_work_bridge(b, monkeypatch):
    b.close()
    (b.root / ".git").mkdir()
    repo = repository_id(b.root)
    (b.root.parent / "unit").mkdir(mode=0o700)
    b.data["profiles"]["claude"] = dict(
        config_dir=str(b.root.parent / "unit"),
        cli="claude",
        binary=str(b.root.parent / "claude"),
        organization="unit",
        email="unit@example.test",
    )
    for profile in b.data["profiles"].values():
        profile.update(domain="synthetic", organization="unit", repos=[repo])
    b.data["projects"]["CUNIT"].update(domain="synthetic", repo=repo, profiles=list(b.data["profiles"]))
    b.path.write_text(json.dumps(b.data))
    b.start()


def test_native_handoff_restart_models_and_queue(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    b = bridge
    b.send(1, "one")
    b.send(2, "/cli codex")
    b.send(3, "/model local-model")
    b.send(4, "two")
    b.close()
    b.start()
    b.send(5, "--force")
    b.send(6, "cli claude")
    b.send(7, "three")
    b.send(8, "/cli clear")
    b.send(9, "four")
    b.send(10, "new thread", root=10)
    calls = b.calls
    assert [x["cli"] for x in calls] == ["cursor", "codex", "codex", "claude", "cursor", "cursor"]
    one, two, same, three, back, other = calls
    assert one["native"] == back["native"] != other["native"]
    assert same["native"] == two["native"] != one["native"]
    assert same["prompt"] == "--force" and "--force" not in same["args"]
    assert "local-model" in same["args"] and "--model" not in back["args"]
    assert two["prompt"].count("reply-cursor") == 1
    assert three["prompt"].index("one") < three["prompt"].index("two")
    assert "one" not in back["prompt"] and "reply-cursor" not in back["prompt"]
    assert back["prompt"].count("reply-codex") == 2
    assert "reply-claude" in back["prompt"] and other["prompt"] == "new thread"
    assert not any("hidden" in text for _, text, _ in b.slack.posts)
    b.send(11, "hold", wait=False)
    b.send(12, "cli codex")
    b.send(13, "queued", wait=False)
    b.send(14, "cli clear")
    b.wait()
    assert b.calls[-1]["cli"] == "codex" and "hold" in b.calls[-1]["prompt"]


def add_grok(b, binary="grok"):
    cfg = dict(b.store.profiles["cursor"], cli="grok", binary=str(b.root.parent / binary))
    b.store.save("grok", cfg, str(b.root), "default", create=True)


def test_grok_build_handoff_resume_and_model_isolation(bridge):
    b = bridge
    b.db.set_default_model("old-cursor-model")
    b.db.set_project_model_override(str(b.root), "old-project-override")
    add_grok(b)
    b.send(1, "model")
    assert "local-model" in b.slack.posts[-1][1] and "old-" not in b.slack.posts[-1][1]
    b.send(2, "model unapproved")
    assert "unapproved" in b.slack.posts[-1][1]
    b.send(3, "--always-approve")
    b.send(4, "cli codex")
    b.send(5, "second")
    b.close()
    b.start()
    b.send(6, "cli grok")
    b.send(7, "model local-model")
    b.send(8, "third")
    first, second, third = b.calls
    assert [call["cli"] for call in b.calls] == ["grok", "codex", "grok"]
    assert first["prompt"] == "--always-approve" and "--model" not in first["args"]
    assert "reply-grok" in second["prompt"] and "reply-codex" in third["prompt"]
    assert third["native"] == first["native"] != second["native"]
    assert "--resume" in third["args"] and "local-model" in third["args"]
    assert b.db.get_project_by_workspace(str(b.root))["default_model_override"] == "old-project-override"


def test_grok_explicit_upgrade_of_agent_alias(bridge):
    (bridge.root / "unified").touch()
    bridge.send(1, "legacy prompt")
    assert not bridge.calls and "Grok" in bridge.slack.posts[-1][1]
    add_grok(bridge, "agent")
    bridge.send(2, "new prompt", root=2)
    assert [call["cli"] for call in bridge.calls] == ["grok"]
    (bridge.root / "unified").unlink()
    bridge.send(3, "never pass to legacy", root=2)
    assert len(bridge.calls) == 1


@pytest.mark.parametrize("status", [
    {"isAuthenticated": False}, {"userInfo": {}}, {"userInfo": {"email": "other@example.test"}},
    {"userInfo": {"email": "unit@example.test", "teamId": "wrong-team"}},
])
def test_grok_fails_closed_on_identity_changes(bridge, status):
    add_grok(bridge)
    (bridge.root / "status.json").write_text(json.dumps(status))
    bridge.send(1, "private")
    assert not bridge.calls and "unit@example.test" not in str(bridge.slack.posts)


def test_grok_cached_login_without_identity_cannot_authorize_a_turn(bridge):
    add_grok(bridge)
    (bridge.root / "status.json").write_text(json.dumps({"isAuthenticated": True, "userInfo": None}))
    bridge.send(1, "private")
    assert not bridge.calls
    assert "email is unavailable" in bridge.slack.posts[-1][1]


def test_grok_work_team_and_cursor_work_model_restrictions(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    bridge.send(1, "model not-approved")
    assert "unapproved" in bridge.slack.posts[-1][1]
    project = bridge.router.policy.projects["CUNIT"]
    bridge.db.set_setting(f"model:{project.scope}:{project.profiles['cursor'].fingerprint}:override", "not-approved")
    bridge.send(2, "withhold")
    assert not bridge.calls
    add_grok(bridge)
    bridge.send(3, "work", root=3)
    assert bridge.calls[0]["cli"] == "grok"
    (bridge.root / "status.json").write_text(json.dumps({"userInfo": {"email": "unit@example.test"}}))
    bridge.send(4, "team missing", root=3)
    assert len(bridge.calls) == 1


def test_grok_refuses_non_uuid_resume_and_withholds_secrets():
    with pytest.raises(Unavailable):
        providers.arguments("grok", "session-title", "auto")
    session = "00000000-0000-0000-0000-000000000001"
    for value in ("xai-synthetic_private_key", "GROK_API_KEY=synthetic_private_key"):
        output = json.dumps(dict(type="assistant", session_id=session,
                                 message={"content": [{"type": "text", "text": value}]}))
        with pytest.raises(Unavailable, match="withheld"):
            providers.parse_output("grok", output, "")


def test_grok_session_ids_must_match_before_streaming():
    session = "00000000-0000-0000-0000-000000000001"
    other = "00000000-0000-0000-0000-000000000002"
    sent = []
    assistant = {"type": "assistant", "sessionId": session,
                 "message": {"role": "assistant", "content": [{"type": "text", "text": "reply"}]}}
    for invalid in ({"sessionId": "some-title"}, {"session_id": other}, {"sessionId": other}):
        with pytest.raises(ValueError):
            providers.parse_output("grok", json.dumps({**assistant, **invalid}), session, sent.append)
    assert sent == []
    events = [json.dumps(assistant), json.dumps(dict(type="result", sessionId=session, subtype="success"))]
    result = providers.parse_output("grok", events, "", sent.append)
    assert result.native_id == session and sent == ["reply"]


@pytest.mark.parametrize("symlink", [False, True])
def test_global_binary_outside_all_checkouts_required_before_probe(bridge, monkeypatch, symlink):
    other = bridge.root.parent / "other"
    other.mkdir()
    binary = other / "grok"
    binary.write_text(FAKE)
    binary.chmod(0o700)
    if symlink:
        directory = bridge.root.parent / "bin"
        directory.mkdir()
        (directory / "grok").symlink_to(binary)
        binary = directory / "grok"
    monkeypatch.setenv("SLACKSOR_GROK_BIN", str(binary))
    bridge.data["projects"]["COTHER"] = dict(root=str(other), default="cursor", profiles=["cursor"])
    bridge.data["profiles"]["grok"] = dict(cli="grok", domain="personal", email="unit@example.test")
    bridge.data["projects"]["CUNIT"]["profiles"].append("grok")
    project = Policy.parse(bridge.data).projects["CUNIT"]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("untrusted probe"))
    with pytest.raises(Unavailable, match="outside mapped checkouts"):
        ready(Route(project, project.profiles["grok"]))


def test_grok_personal_policy_init_doctor_and_discovery(bridge, monkeypatch, tmp_path, capsys):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    path = private / "policy.json"
    monkeypatch.setenv("SLACKSOR_GROK_BIN", str(tmp_path / "grok"))
    monkeypatch.setattr("builtins.input", lambda _: "unit@example.test")
    monkeypatch.setattr(sys, "argv", [
        "sc", "init-policy", str(path), "--team", "TTEAM", "--owner", "UOWNER", "--app", "AAPP",
        "--cli", "grok", "--from-db", str(bridge.config.db_path), "--personal", "CUNIT", str(bridge.root),
    ])
    slacksor.main()
    assert Policy.read(path).projects["CUNIT"].default == "grok"
    monkeypatch.setattr(sys, "argv", ["sc", "doctor", "--policy", str(path)])
    slacksor.main()
    assert "grok login matches" in capsys.readouterr().out
    (bridge.root / "old").touch()
    with pytest.raises(SystemExit) as exc:
        slacksor.main()
    assert exc.value.code == 1 and "Grok Build CLI 2.x" in capsys.readouterr().out
    assert not bridge.calls


def test_grok_general_requires_explicit_personal_binding_and_read_only(bridge, monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    bridge.db.remove_project(str(Path.home()))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setitem(providers.ENV, "HOME", str(home))
    bridge.close()
    bridge.data["profiles"]["grok"] = dict(
        cli="grok", domain="personal", binary=str(tmp_path / "grok"), email="unit@example.test",
    )
    bridge.data["projects"]["CGENERAL"] = dict(root=str(home), profiles=["grok"], default="grok")
    bridge.path.write_text(json.dumps(bridge.data))
    bridge.start()
    bridge.send(1, "summarize", channel="CGENERAL", wait=False)
    for _ in range(300):
        if not bridge.sessions.get_active_for_workspace(str(home)):
            break
        time.sleep(0.01)
    call = json.loads((home / "calls").read_text())
    assert call["cli"] == "grok" and "read-only" in call["args"]


def test_admission_before_any_process_and_restart(bridge, monkeypatch):
    b = bridge
    good = b.send(1, "ping")
    b.close()
    b.start()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected process"))
    good["event"]["text"] = "cli codex"
    b.router.handle_message_event(good)
    good["event_id"] = "EvNew"
    b.router.handle_message_event(good)
    for key, val in [
        ("team_id", "TOTHER"),
        ("api_app_id", "AOTHER"),
        ("event_time", 1),
        ("type", "url_verification"),
        ("is_ext_shared_channel", True),
        ("authorizations", []),
        ("event_id", "Ev1"),
    ]:
        body = event(2, "/cli codex", 2)
        body[key] = val
        b.router.handle_message_event(body)
    for key, val in [
        ("user", "UOTHER"),
        ("team", "TOTHER"),
        ("user_team", "TOTHER"),
        ("bot_id", "B1"),
        ("app_id", "A1"),
        ("subtype", "message_changed"),
        ("channel", "../../tmp"),
        ("files", [{"transcription": "!command"}]),
        ("channel_type", "im"),
        ("edited", {}),
        ("ts", "123.1"),
    ]:
        body = event(2, "cli codex", 2)
        body["event"][key] = val
        b.router.handle_message_event(body)
    b.send(3, "!echo unsafe", root=3, channel="CGENERAL")
    b.send(4, "cli codex", root=4, channel="CGENERAL")
    b.send(5, "cli ../../bin", root=5)
    b.send(6, "/model --force", root=6)
    b.slack.shared = True
    b.send(7, "cli codex", root=7)
    assert len(b.slack.posts) == 5 and b.calls == []


@pytest.mark.parametrize(
    "action",
    [
        "!git status",
        "!",
        "screen",
        "screenshot",
        "ls",
        "dir",
        "branch",
        "diff",
        "status",
        "checkout a",
        "stash 1",
        "pull",
        "last",
        "log",
        "whoami",
        "blame ../secret",
        "conflicts",
    ],
)
def test_legacy_host_operations_fail_closed(bridge, action, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected process"))
    bridge.send(1, action)
    assert "local review" in bridge.slack.posts[0][1]


def draft_event(n=1, command="printf 'local preview'"):
    text = "!" + command
    body = event(n, text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), n)
    body["event"].update(
        channel_type="group",
        client_msg_id=f"00000000-0000-0000-0000-{n:012}",
        blocks=[dict(type="rich_text", elements=[
            dict(type="rich_text_section", elements=[dict(type="text", text=text)])
        ])],
    )
    return body


@pytest.fixture
def dashboard(bridge):
    b = bridge
    info = dict(id="CUNIT", context_team_id="TTEAM", is_private=True, is_channel=True,
                is_shared=False, is_member=True)
    client = SlackClientAdapter(SimpleNamespace(conversations_info=lambda channel: {"channel": info}))
    b.slack.local_channel = client.local_channel
    policy = Policy.parse(dict(b.data, shell_channel="CUNIT"))
    b.router = SlackEventRouter(b.db, b.sessions, b.slack, b.logs.append, policy, "UBOT", dashboard=True)
    controller = slacksor.RuntimeController(b.db, b.slack, b.sessions, None, logging.getLogger("test"))
    controller.drafts = b.router
    return controller, info


def test_shell_requires_local_confirmation_and_never_inherits_keys(bridge, dashboard):
    controller, _ = dashboard
    command = "printf '%s' 'a & b' | tr 'a-z' 'A-Z' > 'unit out' && env > vars && cat 'unit out'"
    body = draft_event(command=command)
    bridge.router.handle_message_event(body)
    draft = bridge.router.pending_command()
    assert draft.command == command and draft.directory == bridge.root
    assert not (bridge.root / "unit out").exists()
    bridge.router.handle_message_event(draft_event(2))
    assert bridge.router.pending_command() is draft
    assert controller.review_command(draft, True) == "Exit 0\nA & B"
    assert (bridge.root / "unit out").read_text() == "A & B"
    variables = (bridge.root / "vars").read_text()
    for name in ("SLACK_", "ANTHROPIC_", "CLAUDE_", "OPENAI_", "CURSOR_", "fake-conflict"):
        assert name not in variables
    assert not bridge.calls and "unit out" not in str(bridge.logs) + str(bridge.slack.posts)
    assert "A & B" not in str(bridge.logs) + str(bridge.slack.posts)
    assert b"unit out" not in bridge.config.db_path.read_bytes()
    bridge.router.handle_message_event(body)
    assert bridge.router.pending_command() is None
    assert "discarded" in controller.review_command(draft, True)


def test_dashboard_shell_cancel_then_approve(bridge, dashboard):
    controller, _ = dashboard
    async def exercise():
        app = SlacksorApp(controller, on_shutdown=lambda: None)
        async with app.run_test(size=(110, 40)) as pilot:
            for n, approve in [(1, False), (2, True)]:
                bridge.router.handle_message_event(draft_event(n, "printf 'approved' > proof"))
                await pilot.press("b")
                await pilot.pause()
                assert "approved" in str(app.screen.query_one("#type-confirm-message").content)
                assert app.screen.query_one("#type-confirm-yes").disabled
                if approve:
                    app.screen.query_one("#type-confirm-input", Input).value = "RUN"
                    await pilot.press("enter")
                else:
                    await pilot.press("escape")
                await app.workers.wait_for_complete()
                assert bridge.router.pending_command() is None
                assert (bridge.root / "proof").exists() == approve
    asyncio.run(exercise())


def test_shell_rejects_non_original_messages_and_other_channels(bridge, dashboard, monkeypatch):
    b = bridge
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("no process at admission"))
    for k, v in [
        ("team_id", "TOTHER"), ("api_app_id", "AOTHER"), ("is_ext_shared_channel", True),
        ("authorizations", []), ("event_time", 1),
    ]:
        body = draft_event()
        body[k] = v
        b.router.handle_message_event(body)
        assert b.router.pending_command() is None
    for k, v in [
        ("user", "UOTHER"), ("user_team", "TOTHER"), ("bot_id", "B1"), ("bot_profile", {}),
        ("user", "UBOT"), ("app_id", "A1"), ("subtype", "message_changed"), ("edited", {}),
        ("webhook_id", "id"), ("agent_id", "id"), ("blocks", []), ("metadata", {}),
        ("attachments", [{}]), ("forwarded", True), ("files", [{"transcription": "!"}]),
        ("transcript", "command"), ("client_msg_id", None), ("channel_type", "channel"),
        ("channel", "CUNBOUND"), ("text", "!a different command"),
    ]:
        body = draft_event()
        body["event"][k] = v
        b.router.handle_message_event(body)
        assert b.router.pending_command() is None
    for text in ("", "echo one\necho two", "echo \x1b", "token=synthetic_secret"):
        b.router.handle_message_event(draft_event(command=text))
        assert b.router.pending_command() is None
    assert not b.slack.posts
    headless = SlackEventRouter(b.db, b.sessions, b.slack, b.logs.append, b.router.policy, "UBOT")
    headless.handle_message_event(draft_event())
    assert not headless.pending_command()
    b.router.update_policy(Policy.parse(b.data))
    b.router.handle_message_event(draft_event())
    assert b.router.pending_command() is None


@pytest.mark.parametrize("field,value", [
    ("is_shared", True), ("is_org_shared", True), ("is_ext_shared", True),
    ("is_pending_ext_shared", True), ("is_member", False), ("is_private", False),
    ("context_team_id", "TOTHER"), ("is_archived", True), ("is_mpim", True),
])
def test_private_channel_rechecked_before_approval(bridge, dashboard, field, value):
    controller, info = dashboard
    router = bridge.router
    router.handle_message_event(draft_event())
    draft = router.pending_command()
    assert draft
    info[field] = value
    assert "discarded" in controller.review_command(draft, True)
    router.handle_message_event(draft_event(2))
    assert router.pending_command() is None


def test_local_draft_expires_and_cannot_be_swapped(bridge, dashboard, monkeypatch):
    controller, _ = dashboard
    router = bridge.router
    router.handle_message_event(draft_event())
    draft = router.pending_command()
    monkeypatch.setattr(time, "monotonic", lambda: draft.expires + 1)
    assert router.pending_command() is None
    router.handle_message_event(draft_event(2, "printf later"))
    assert "discarded" in controller.review_command(draft, True)
    current = router.pending_command()
    assert current.command == "printf later"
    bridge.db.remove_project(str(bridge.root))
    assert "discarded" in controller.review_command(current, True)


def test_dedicated_private_channel_needs_no_project_or_agent_binding(bridge, dashboard):
    controller, info = dashboard
    info["id"] = "COTHER"
    router = bridge.router
    router.update_policy(Policy.parse(dict(bridge.data, shell_channel="COTHER")))
    existing = bridge.db.list_projects()
    router.handle_message_event(draft_event(command="pwd"))
    assert not router.pending_command()
    body = draft_event(2, command="pwd")
    body["event"]["channel"] = "COTHER"
    router.handle_message_event(body)
    draft = router.pending_command()
    assert draft.directory == Path.home()
    assert "discarded" in controller.review_command(draft, False)
    router.handle_message_event(event(3, "start an agent", 3, "COTHER"))
    assert bridge.db.list_projects() == existing and not bridge.calls


def test_auth_refusal_missing_optional_and_safe_failure(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    b = bridge
    (b.root / "old").touch()
    b.send(1, "/cli claude")
    assert "2.1.268" in b.slack.posts[-1][1] and "2.1.29" in b.slack.posts[-1][1]
    assert not (b.root / "status-seen").exists()
    (b.root / "mismatch").touch()
    b.send(2, "cli codex")
    b.send(3, "cannot transfer")
    assert not b.calls
    (b.root / "mismatch").unlink()
    b.send(4, "fail")
    b.send(5, "recovered")
    assert b.calls[-1]["cli"] == "cursor"
    assert b.calls[-1]["prompt"] == "recovered"
    assert "sensitive-provider-detail" not in str(b.slack.posts) + str(b.logs)
    (b.root.parent / "claude").unlink()
    b.send(6, "cli claude")
    assert "missing" in b.slack.posts[-1][1]


def test_legacy_data_and_scope_binding(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    b = bridge
    ts = f"{b.sec}.000001"
    b.db.get_or_create_session(str(b.root), "CUNIT", ts, "legacy")
    b.close()
    b.start()
    b.send(1, "do not use that ID")
    assert "no verified account" in b.slack.posts[-1][1]
    assert not b.calls and b.db.get_session("CUNIT", ts)["cursor_chat_id"] == "legacy"
    b.send(2, "other", root=2)
    b.close()
    b.data["profiles"]["cursor"]["email"] = "new@example.test"
    b.path.write_text(json.dumps(b.data))
    b.start()
    b.send(3, "blocked", root=2)
    assert "Start a new thread" in b.slack.posts[-1][1]
    assert len(b.calls) == 1
    b.data["profiles"]["claude"]["domain"] = "work"
    with pytest.raises(ValueError):
        Policy.parse(b.data)


@pytest.fixture
def organization_checks(monkeypatch):
    requests = []

    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.anthropic.com" and timeout <= 10

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/v1/organizations/me")
            assert set(headers) == {"anthropic-version", "x-api-key"}
            self.key = headers["x-api-key"]
            requests.append(self.key)

        def getresponse(self):
            if self.key.endswith("-timeout"):
                raise TimeoutError(self.key)
            status = 302 if self.key.endswith("-redirect") else 200
            value = "a" if "-alpha" in self.key else "b"
            result = {"type": "organization", "id": "00000000-0000-0000-0000-" + value * 12}
            return SimpleNamespace(status=status, read=lambda n: json.dumps(result).encode())

        def close(self):
            pass

    monkeypatch.setattr(providers, "HTTPSConnection", Connection)
    return requests


@pytest.mark.parametrize("api", [False, True])
def test_two_parallel_claude_accounts_do_not_share_auth_or_history(bridge, tmp_path, organization_checks, api):
    data = dict(team="TTEAM", owner="UOWNER", app="AAPP", projects={}, profiles={})
    names = ("alpha", "bravo")
    for name in names:
        root = tmp_path / name
        root.mkdir()
        (root / ".git").mkdir()
        repo = repository_id(root)
        directory = tmp_path / "config" / name
        directory.mkdir(mode=0o700, parents=True)
        data["profiles"][name] = dict(
            cli="claude",
            label=name,
            domain=name,
            repos=[repo],
            email=name + "@example.test",
            organization=name,
            config_dir=str(directory),
            binary=str(bridge.root.parent / "claude"),
        )
        if api:
            key_file = directory.parent / (name + ".env")
            key_file.parent.chmod(0o700)
            key_file.write_text("ANTHROPIC_API_KEY=sk-ant-api03-synthetic-only-" + name + "\n")
            key_file.chmod(0o600)
            cfg = data["profiles"][name]
            del cfg["email"]
            cfg.update(auth="api_key", env_file=str(key_file),
                       organization="00000000-0000-0000-0000-" + name[0] * 12)
        data["projects"]["C" + name.upper()] = dict(
            root=str(root), default=name, profiles=[name], domain=name, repo=repo
        )
    policy = Policy.parse(data)

    bridge.close()
    bridge.path.write_text(json.dumps(data))
    bridge.start()
    before = dict(os.environ)
    for name in names:
        channel = "C" + name.upper()
        project = policy.projects[channel]
        bridge.db.add_project(str(project.root), name, channel)
        _, env = ready(Route(project, project.profiles[name]))
        assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "config" / name)
        assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
        bridge.send(
            1 if name == "alpha" else 2, "/cli", root=1 if name == "alpha" else 2, channel=channel
        )
        assert name in bridge.slack.posts[-1][1]
        assert all(other not in bridge.slack.posts[-1][1] for other in names if other != name)
    bridge.send(3, "cli bravo", channel="CALPHA")
    assert "unavailable" in bridge.slack.posts[-1][1]
    # Both fake children stop at a barrier until the other project's agent is running.
    bridge.send(4, "only-alpha", channel="CALPHA", wait=False)
    bridge.send(5, "only-bravo", root=2, channel="CBRAVO", wait=False)
    for _ in range(600):
        if not any(bridge.sessions.get_active_for_workspace(str(tmp_path / n)) for n in names):
            break
        time.sleep(0.01)
    native = set()
    for name in names:
        channel = "C" + name.upper()
        call = json.loads((tmp_path / name / "calls").read_text())
        native.add(call["native"])
        assert (tmp_path / "config" / name / "history").read_text() == "only-" + name
        assert any(c == channel and msg == "reply-claude" for c, msg, ts in bridge.slack.posts)
    assert len(native) == 2 and before == dict(os.environ)
    assert len(organization_checks) == (4 if api else 0)
    if api:
        # Key rotation is observed on a resumed thread, without changing the parent environment.
        root = tmp_path / "alpha"
        (root / "rotated").touch()
        key = "sk-ant-api03-synthetic-only-alpha-rotated"
        Path(data["profiles"]["alpha"]["env_file"]).write_text(f'ANTHROPIC_API_KEY="{key}"\n')
        bridge.send(6, "again", channel="CALPHA", wait=False)
        for _ in range(600):
            if not bridge.sessions.get_active_for_workspace(str(root)):
                break
            time.sleep(0.01)
        first, second = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
        assert first["native"] == second["native"]
        assert organization_checks[-1] == key and len(organization_checks) == 5
        assert key not in str(bridge.slack.posts) + str(bridge.logs) + str(second) + bridge.path.read_text()
        assert key.encode() not in bridge.config.db_path.read_bytes()
        assert dict(os.environ) == before
    data["profiles"]["bravo"]["config_dir"] = data["profiles"]["alpha"]["config_dir"]
    with pytest.raises(ValueError):
        Policy.parse(data)


@pytest.mark.parametrize("reason", [
    "wrong-org", "timeout", "redirect", "missing", "perms", "symlink", "duplicate", "interpolation",
])
def test_api_profile_never_falls_back(bridge, monkeypatch, organization_checks, reason):
    b = bridge
    mock_work_bridge(b, monkeypatch)
    cfg = b.store.profiles["claude"]
    key_file = Path(cfg["config_dir"]) / ".env"
    key = "sk-ant-api03-synthetic-only-bravo-" + reason
    key_file.write_text("ANTHROPIC_API_KEY=" + key)
    key_file.chmod(0o600)
    b.close()
    del cfg["email"]
    cfg.update(auth="api_key", env_file=str(key_file), organization="00000000-0000-0000-0000-aaaaaaaaaaaa")
    b.data["profiles"]["claude"] = cfg
    b.data["projects"]["CUNIT"]["default"] = "claude"
    b.path.write_text(json.dumps(b.data))
    b.start()
    if reason == "perms":
        key_file.chmod(0o644)
    if reason == "missing":
        key_file.unlink()
    if reason == "symlink":
        key_file.symlink_to(key_file.rename(key_file.with_suffix(".other")))
    if reason == "duplicate":
        key_file.write_text(("ANTHROPIC_API_KEY=" + key + "\n") * 2)
    if reason == "interpolation":
        key_file.write_text("ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}")
    b.send(1, "withheld")
    assert not b.calls and not (b.root / "status-seen").exists()
    assert key not in str(b.slack.posts) + str(b.logs)
    assert organization_checks == ([key] if reason in ("wrong-org", "timeout", "redirect") else [])
    assert any("Claude" in text for _, text, _ in b.slack.posts)


def test_saved_profiles_guard_bindings_and_invalid_paths(bridge):
    store = bridge.store
    with pytest.raises(ValueError, match="default"):
        store.save("cursor", None)
    with pytest.raises(ValueError, match="Detach"):
        store.save("codex", None)
    cfg = store.profiles["cursor"]
    with pytest.raises(ValueError, match="executable"):
        store.save("bad", {**cfg, "binary": "/bin/sh -c unsafe"})
    with pytest.raises(ValueError, match="credentials"):
        store.save("bad", {**cfg, "secret_ref": "sk-secret-example"})
    store.save("codex", store.profiles["codex"], str(bridge.root), "default")
    bridge.send(1, "now codex")
    assert bridge.calls[-1]["cli"] == "codex"
    store.save("cursor", cfg, str(bridge.root), "detach")
    store.save("cursor", None)
    assert "cursor" not in store.profiles and bridge.path.stat().st_mode & 0o077 == 0


def test_dashboard_binds_api_profile_by_path_without_reading_key(bridge, organization_checks):
    b = bridge
    b.close()
    (b.root / ".git").mkdir()
    directory = b.root.parent / "claude-state"
    directory.mkdir(mode=0o700)
    b.data["projects"].clear()
    b.path.write_text(json.dumps(b.data))
    b.start()
    key_path = b.root.parent / "alpha.env"
    async def exercise():
        controller = slacksor.RuntimeController(b.db, b.slack, b.sessions, None, logging.getLogger("test"))
        controller.profiles = b.store
        app = SlacksorApp(controller, on_shutdown=lambda: None)
        async with app.run_test(size=(110, 48)) as pilot:
            app.screen.projects.select_id(str(b.root))
            await pilot.press("p")
            await pilot.pause()
            app.screen.query_one("#adapter", Select).value = "claude"
            app.screen.query_one("#binding", Select).value = "default"
            for key, value in {
                "key": "alpha", "domain": "alpha", "organization": "00000000-0000-0000-0000-aaaaaaaaaaaa",
                "config_dir": str(directory), "env_file": str(key_path), "repos": repository_id(b.root),
                "binary": str(b.root.parent / "claude"),
            }.items():
                app.screen.query_one("#field-" + key, Input).value = value
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert b.store.profiles["alpha"]["auth"] == "api_key"
            assert b.store.binding(str(b.root))["default"] == "alpha"
            await pilot.press("p")
            app.screen.query_one("#record", Select).value = "alpha"
            await pilot.pause()
            assert app.screen.query_one("#field-env_file", Input).value == str(key_path)
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert Policy.read(b.path).projects["CUNIT"].profiles["alpha"].env_file == key_path
    asyncio.run(exercise())
    assert not organization_checks and not key_path.exists()
    with pytest.raises(ValueError, match="Detach"):
        b.store.save("alpha", {**b.store.profiles["alpha"], "env_file": str(directory / "changed")})
    for changes in ({"auth": "login"}, {"email": "user@example.test"}, {"cli": "codex"},
                    {"env_file": str(b.root / ".env")}, {"env_file": "relative.env"}):
        data = json.loads(b.path.read_text())
        data["profiles"]["alpha"].update(changes)
        with pytest.raises(ValueError):
            Policy.parse(data)
    with pytest.raises(ValueError):
        Policy.parse(dict(json.loads(b.path.read_text()), shell_channel="CUNIT"))


def test_dashboard_grok_profile_and_project_model(bridge):
    b = bridge
    workspace = str(b.root)
    b.db.set_default_model("old-cursor-model")
    b.db.set_project_model_override(workspace, "cursor-override")

    async def exercise():
        controller = slacksor.RuntimeController(b.db, b.slack, b.sessions, None, logging.getLogger("test"))
        controller.profiles = b.store
        app = SlacksorApp(controller, on_shutdown=lambda: None)
        async with app.run_test(size=(110, 48)) as pilot:
            dashboard = app.screen
            dashboard.projects.select_id(workspace)
            await pilot.press("p")
            await pilot.pause()
            app.screen.query_one("#adapter", Select).value = "grok"
            app.screen.query_one("#binding", Select).value = "default"
            for key, value in {
                "key": "grok", "email": "unit@example.test", "models": "grok-test",
                "binary": str(b.root.parent / "grok"),
            }.items():
                app.screen.query_one("#field-" + key, Input).value = value
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert b.store.binding(workspace)["default"] == "grok"
            dashboard.projects.select_id(workspace)
            await pilot.press("m")
            await pilot.pause()
            select = app.screen.query_one("#model-select-input", Select)
            assert select.value == "auto"
            select.value = "grok-test"
            await pilot.press("ctrl+s")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert b.store.project_model(workspace)[1] == "grok-test"
            assert b.store.display(b.db.get_project_by_workspace(workspace)) == "grok · grok-test"
            assert b.db.get_default_model() == "old-cursor-model"

    asyncio.run(exercise())
    b.send(1, "use dashboard model")
    assert b.calls[-1]["cli"] == "grok" and "grok-test" in b.calls[-1]["args"]
    b.send(2, "model-override auto")
    assert b.store.display(b.db.get_project_by_workspace(workspace)) == "grok · ◆ auto"


def test_dashboard_local_add_edit_remove(bridge):
    async def exercise():
        controller = slacksor.RuntimeController(
            bridge.db, bridge.slack, bridge.sessions, None, logging.getLogger("test")
        )
        controller.profiles = bridge.store
        app = SlacksorApp(controller, on_shutdown=lambda: None)
        async with app.run_test(size=(100, 44)) as pilot:
            await pilot.press("p")
            await pilot.pause()
            for key, value in {
                "key": "secondary",
                "label": "Local copy",
                "email": "unit@example.test",
            }.items():
                app.screen.query_one("#field-" + key, Input).value = value
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert bridge.store.profiles["secondary"]["label"] == "Local copy"
            await pilot.press("p")
            app.screen.query_one("#record", Select).value = "secondary"
            await pilot.pause()
            app.screen.query_one("#field-label", Input).value = "Renamed"
            await pilot.press("ctrl+s")
            await pilot.pause()
            assert bridge.store.profiles["secondary"]["label"] == "Renamed"
            await pilot.press("p")
            app.screen.query_one("#record", Select).value = "secondary"
            await pilot.pause()
            app.screen.query_one("#remove").press()
            await pilot.pause()
            app.screen.query_one("#confirm-yes").press()
            await pilot.pause()
            assert "secondary" not in bridge.store.profiles

    asyncio.run(exercise())


def test_sc_doctor_through_script_and_launcher(bridge):
    env = {
        "HOME": str(bridge.root.parent),
        "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin",
        "VIRTUAL_ENV": sys.prefix,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for prefix in (["python", "src/slacksor.py"], ["bash", "start.sh"]):
        result = subprocess.run(
            [*prefix, "doctor", "--policy", str(bridge.path)],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.count("login matches") == 2
        assert "@example" not in result.stdout
    assert not bridge.calls


def test_entrypoint_socket_to_fake_agent(monkeypatch, bridge):
    b = bridge
    b.close()
    b.config.db_path.chmod(0o600)
    monkeypatch.chdir(b.root.parent)  # Never load an installed bridge’s .env in tests.
    # Start the normal no-argument TUI path with actual configuration and mocked transport.
    monkeypatch.setenv("SLACKSOR_DB_PATH", str(b.config.db_path))
    monkeypatch.setenv("SLACKSOR_POLICY", str(b.path))
    posted = []
    callbacks = {}

    class Web:
        def __init__(self, token):
            pass

        def auth_test(self):
            return dict(ok=True, team_id="TTEAM", bot_id="B1", user_id="UBOT")

        def conversations_info(self, channel):
            return {"channel": dict(id=channel, is_member=True, is_shared=False)}

        def chat_postMessage(self, **kw):
            posted.append(kw)

        def users_setPresence(self, **kw):
            pass

        reactions_add = users_setPresence
        reactions_remove = users_setPresence

    class App:
        def __init__(self, token):
            pass

        def event(self, name):
            return lambda cb: callbacks.setdefault(name, cb)

    def tui(controller, on_shutdown):
        try:
            callbacks["message"](event(1, "through startup"))
            for _ in range(300):
                if not controller.get_sessions():
                    break
                time.sleep(0.01)
            assert any("reply-cursor" in p["text"] for p in posted)
            assert all(p["thread_ts"].endswith(".000001") and not p["unfurl_links"] for p in posted)
        finally:
            on_shutdown()

    monkeypatch.setattr(slacksor, "run_tui_app", tui)
    monkeypatch.setattr(slacksor, "WebClient", Web)
    monkeypatch.setattr(slacksor, "SlackBoltApp", App)
    monkeypatch.setattr(slacksor, "SocketModeHandler", lambda *a: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(
        slacksor,
        "create_inhibitor",
        lambda **kw: SimpleNamespace(activate=lambda: None, deactivate=lambda: None),
    )
    monkeypatch.setattr(sys, "argv", ["src/slacksor.py"])
    slacksor.main()
    b.start()


def test_project_model_commands_cache_help_and_stop(bridge):
    b = bridge
    b.db.set_model_options_cache(["auto", "cursor-fast"], ttl_seconds=300)
    for n, text in enumerate(
        [
            "help",
            "ping",
            "model",
            "model-override gpt-5",
            "/model custom",
            "model",
            "model-override",
            "first",
            "/model-override clear",
            "second",
            "stop",
        ],
        start=1,
    ):
        b.send(n, text)
    replies = [x[1] for x in b.slack.posts]
    for fragment in [
        "show this help",
        "Pong!",
        "Current model",
        "cursor-fast",
        "override set",
        "takes precedence",
        "override cleared",
        "No active agent",
    ]:
        assert any(fragment in text for text in replies)
    assert "gpt-5" in b.calls[0]["args"] and "custom" in b.calls[1]["args"]
    assert b.db.get_project_by_workspace(str(b.root))["default_model_override"] is None


def test_stop_only_active_thread_no_arbitrary_links(bridge):
    b = bridge
    b.send(1, "hold", wait=False)
    b.send(2, "stop", root=2, wait=False)
    assert b.sessions.get_active_for_workspace(str(b.root))
    b.send(3, "stop")
    assert "Agent stopped" in b.slack.posts[-1][1]
    url = "https://test.slack.com/archives/COTHER/p1772824099371809"
    b.send(4, url)
    assert b.calls[-1]["prompt"] == url


def test_only_selected_project_profiles_listed(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    b = bridge
    b.store.save("claude", b.store.profiles["claude"], str(b.root), "detach")
    b.send(1, "/cli")
    assert "claude" not in b.slack.posts[-1][1] and "codex" in b.slack.posts[-1][1]
    b.send(2, "/cli claude")
    b.send(3, "still cursor")
    assert b.calls[-1]["cli"] == "cursor"
    b.send(4, "hold", wait=False)
    with pytest.raises(ValueError, match="active"):
        b.store.save("claude", None)
    b.wait()


def test_verified_transport_is_required(bridge, monkeypatch):
    from dataclasses import replace

    runtime = slacksor.SlacksorRuntime(
        replace(bridge.config, policy_path=bridge.path), logging.getLogger("test")
    )
    monkeypatch.setattr(
        runtime.web, "auth_test", lambda: dict(ok=True, bot_id="B", team_id="TOTHER", user_id="UBOT")
    )
    monkeypatch.setattr(slacksor, "SlackBoltApp", lambda **kw: pytest.fail("unverified"))
    with pytest.raises(SystemExit, match="verification"):
        runtime.start_listener()
    runtime.db.close()


def test_work_repo_links_rebinding_and_unknown_profiles_fail_before_auth(bridge, monkeypatch, tmp_path):
    from dataclasses import replace
    import copy

    mock_work_bridge(bridge, monkeypatch)
    project = bridge.router.policy.projects["CUNIT"]
    prof = project.profiles["claude"]

    def forbidden(*args, **kwargs):
        pytest.fail("process or credential requested")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for other in [
        replace(prof, domain="rival"),
        replace(prof, name="unknown"),
        replace(prof, repos=()),
        replace(prof, organization="other"),
    ]:
        with pytest.raises(Unavailable, match="binding"):
            ready(Route(project, other))
    replacement = tmp_path / "rival"
    replacement.mkdir()
    (replacement / ".git").mkdir()
    for root in (replacement, tmp_path / "alias"):
        if root.name == "alias":
            root.symlink_to(bridge.root)
        data = copy.deepcopy(bridge.data)
        data["projects"]["CUNIT"]["root"] = str(root)
        with pytest.raises(ValueError):
            Policy.parse(data)
    data = copy.deepcopy(bridge.data)
    data["projects"]["CUNIT"]["profiles"].append("unknown")
    with pytest.raises((KeyError, ValueError)):
        Policy.parse(data)
    (bridge.root / ".git").rename(bridge.root / "prior")
    (bridge.root / ".git").symlink_to(replacement / ".git")
    with pytest.raises(Unavailable, match="binding"):
        ready(Route(project, prof))
    bridge.send(1, "cli cursor")
    assert not bridge.slack.posts


def test_codex_profile_home_selection_and_no_fallback(bridge, tmp_path, monkeypatch):
    b = bridge
    b.close()
    directory = tmp_path / "secondary"
    directory.mkdir()
    b.data["profiles"]["alternate"] = dict(
        **{**b.data["profiles"]["codex"], "email": "secondary@example.test"}, config_dir=str(directory)
    )
    second = tmp_path / "second"
    second.mkdir()
    b.data["projects"]["CALT"] = dict(root=str(second), default="alternate", profiles=["alternate"])
    b.path.write_text(json.dumps(b.data))
    b.start()
    b.db.add_project(str(second), "alternate", "CALT")
    b.send(1, "cli codex")
    b.send(2, "main")
    b.send(3, "alternate", root=3, channel="CALT")
    for _ in range(300):
        if not b.sessions.get_active_for_workspace(str(second)):
            break
        time.sleep(0.01)
    assert json.loads((second / "calls").read_text())["prompt"] == "alternate"
    assert b.calls[-1]["prompt"] == "main"
    directory.rmdir()
    b.send(4, "cli alternate", root=3, channel="CALT")
    assert "directory" in b.slack.posts[-1][1]
    assert len((second / "calls").read_text().splitlines()) == 1


def test_no_work_repository_can_be_bound_to_personal_profile(bridge, monkeypatch):
    mock_work_bridge(bridge, monkeypatch)
    data = bridge.data
    data["profiles"]["home"] = dict(cli="codex", domain="personal", email="user@example.test")
    data["projects"]["CUNIT"] = dict(root=str(bridge.root), default="home", profiles=["home"])
    with pytest.raises(ValueError):
        Policy.parse(data)


def test_explicit_general_allows_personal_cursor_and_codex(bridge, tmp_path, monkeypatch):
    b = bridge
    b.db.remove_project(str(Path.home()))
    b.close()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    b.data["projects"]["CGENERAL"] = dict(root=str(home), profiles=["cursor"], default="cursor")
    b.path.write_text(json.dumps(b.data))
    b.start()
    b.send(1, "!pwd", channel="CGENERAL")
    assert b.slack.posts[-1][1] == str(home)
    b.send(2, "/cli codex", channel="CGENERAL")
    assert "unavailable" in b.slack.posts[-1][1]
    b.data["projects"]["CGENERAL"]["profiles"].append("codex")
    b.data["projects"]["CGENERAL"]["default"] = "codex"
    b.close()
    b.path.write_text(json.dumps(b.data))
    b.start()
    b.send(3, "home", channel="CGENERAL", root=3)
    for _ in range(500):
        if not b.sessions.get_active_for_workspace(str(home)):
            break
        time.sleep(0.01)
    call = json.loads((home / "calls").read_text())
    assert call["cli"] == "codex" and "--skip-git-repo-check" in call["args"]
    assert "read-only" in call["args"] and "workspace-write" not in call["args"]
    b.send(4, "/cli cursor", channel="CGENERAL", root=3)
    assert "set to cursor" in b.slack.posts[-1][1]
    b.data["projects"]["CGENERAL"]["domain"] = "work"
    with pytest.raises(ValueError):
        Policy.parse(b.data)
    b.data["projects"]["CGENERAL"]["domain"] = "personal"
    b.data["projects"]["CGENERAL"]["root"] = str(b.root)
    with pytest.raises(ValueError):
        Policy.parse(b.data)


def test_auth_failure_does_not_forget_last_valid_checkpoint(bridge):
    b = bridge
    b.send(1, "before")
    (b.root / "mismatch").touch()
    b.send(2, "denied")
    (b.root / "mismatch").unlink()
    b.send(3, "after")
    assert len(b.calls) == 2
    assert b.calls[0]["native"] == b.calls[1]["native"]
    assert b.calls[1]["prompt"] == "after"


@pytest.mark.parametrize(
    "fields",
    [
        {"orgId": ""},
        {"orgId": "other"},
        {"email": "another@example.test"},
        {"loggedIn": False},
        {"configDirectory": None},
        {"configDirectory": "/other"},
        {"apiProvider": "other"},
        {"authMethod": "api_key"},
        {"authMethod": "oauth_token"},
        {"authMethod": "console"},
        {"subscriptionType": "pro"},
        {"subscriptionType": None},
        {"apiKeySource": "env"},
    ],
)
def test_no_identity_fallback_for_ambiguous_claude_status(bridge, monkeypatch, fields):
    mock_work_bridge(bridge, monkeypatch)
    b = bridge
    b.send(1, "cli claude")
    assert "set to claude" in b.slack.posts[-1][1]
    (b.root / "status.json").write_text(json.dumps(fields))
    b.send(2, "must not fall back")
    assert any(t in b.slack.posts[-1][1] for t in ["unverified", "mismatch"])
    assert not b.calls


def test_revocation_only_affects_participating_threads(bridge):
    b = bridge
    path = str(b.root)
    cfg = b.store.profiles["codex"]
    b.send(1, "first")
    native = b.calls[0]["native"]
    b.store.save("codex", cfg, path, "detach")
    b.store.save("codex", {**cfg, "enabled": False}, path, "allow")
    b.send(2, "cli")
    assert "codex" not in b.slack.posts[-1][1]
    b.store.save("codex", cfg)
    b.send(3, "cli codex", root=3)
    b.send(4, "separate", root=3)
    b.store.save("codex", {**cfg, "label": "New label"})
    b.send(5, "same repo", root=3)
    assert b.calls[1]["native"] == b.calls[2]["native"]
    b.store.save("codex", cfg, path, "detach")
    b.store.save("codex", cfg, path, "allow")
    b.close()
    b.start()
    blocked = b.send(6, "blocked", root=3)
    assert "Start a new thread" in b.slack.posts[-1][1]
    count = len(b.slack.posts)
    b.router.handle_message_event(blocked)
    assert len(b.slack.posts) == count
    b.send(7, "unaffected")
    assert len(b.calls) == 4 and b.calls[-1]["native"] == native


def test_secret_and_malformed_arguments_do_not_run(bridge, monkeypatch):
    b = bridge
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected process"))
    for i, item in enumerate(
        [
            "/model --force",
            "/cli codex --force",
            "token=not-a-secret",
            "/cli /tmp",
            "model --path=/example",
        ],
        start=1,
    ):
        b.send(i, item)
    assert len(b.slack.posts) == 5
    assert "not-a-secret" not in str(b.slack.posts) + str(b.logs)


@pytest.mark.parametrize("provider", ["cursor", "grok"])
def test_stream_before_exit_only_posts_assistant_text_once(bridge, provider):
    b = bridge
    if provider == "grok":
        add_grok(b)
    b.send(1, "stream", wait=False)
    for _ in range(400):
        if b.slack.posts:
            break
        time.sleep(0.01)
    try:
        assert b.slack.posts == [("CUNIT", "first &lt;@USER&gt;", f"{b.sec}.000001")]
        assert b.sessions.get_active_for_workspace(str(b.root))
    finally:
        (b.root / "continue-stream").touch()
    b.wait()
    posts = [text for _, text, _ in b.slack.posts]
    assert posts[:2] == ["first &lt;@USER&gt;", "reply-" + provider]
    assert len(posts) == 3 and "hidden" not in str(posts) and "private-tool-result" not in str(posts)
    b.send(2, "cli codex")
    b.send(3, "handoff")
    assert b.calls[-1]["prompt"].count("first <@USER>") == 1
    assert b.calls[-1]["prompt"].count("reply-" + provider) == 1


def test_cursor_rejects_secret_or_wrong_session_before_posting(bridge):
    b = bridge
    b.send(1, "secret-output")
    assert "withheld" in b.slack.posts[-1][1]
    b.send(2, "wrong-id")
    assert "synthetic_value" not in str(b.slack.posts) + str(b.logs)
    assert "hidden" not in str(b.slack.posts) + str(b.logs)
    b.send(3, "json-secret")
    assert "withheld" in b.slack.posts[-1][1]
    assert "synthetic_value" not in str(b.slack.posts) + str(b.logs)
    b.send(4, "recover")
    assert b.calls[-1]["prompt"] == "recover"


def test_stream_timeout_keepalive_and_large_prompt(bridge):
    b = bridge
    project = b.router.policy.projects["CUNIT"]
    route = Route(project, project.profiles["cursor"])
    ticks = []
    clients = Providers()

    def run(payload):
        return clients.run(
            route, "thread", "", [], payload, "auto", 2, 1, lambda pid: None, lambda: ticks.append(1)
        )

    assert run("large" * 20000).status == "completed"
    assert run("slow").status == "timeout"
    assert ticks and not clients.active


def test_existing_sc_policy_migration_is_offline_and_explicit(bridge, tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    script = Path("src/slacksor.py").resolve()
    env = {"HOME": str(private), "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    env_file = private / ".env"
    env_file.write_text("SLACK_BOT_TOKEN=example\nSLACK_APP_TOKEN=example\n")
    before = env_file.read_bytes()

    def run(*args):
        return subprocess.run(
            [sys.executable, script, *args],
            env=env,
            cwd=private,
            capture_output=True,
            text=True,
            timeout=10,
            input="unit@example.test\n",
        )

    missing = run()
    assert missing.returncode != 0 and "sc init-policy" in missing.stderr
    assert not (private / "slacksor.db").exists()
    dest = private / "policy.json"
    args = ["init-policy", dest, "--team", "TTEAM", "--owner", "UOWNER", "--app", "AAPP"]
    assert run(*args[:-2]).returncode != 0 and not dest.exists()
    assert run(*args, "--general", "invalid").returncode != 0 and not dest.exists()
    assert run(*args).returncode == 0 and Policy.read(dest).projects == {}
    assert dest.stat().st_mode & 0o777 == 0o600
    saved = dest.read_bytes()
    assert run(*args).returncode != 0 and dest.read_bytes() == saved
    args[1] = private / "migrated.json"
    db = bridge.config.db_path
    original = db.read_bytes()
    args += ["--from-db", db, "--cli", "cursor", "--personal", "CUNIT"]
    assert run(*args, private).returncode != 0 and not args[1].exists()
    assert run(*args, bridge.root, "--personal", "CUNIT", bridge.root).returncode != 0
    success = run(*args, bridge.root)
    assert success.returncode == 0, success.stderr
    assert "@example.test" not in success.stdout + success.stderr
    policy = Policy.read(args[1])
    assert set(policy.projects) == {"CUNIT"} and policy.general is None
    assert policy.projects["CUNIT"].default == "cursor"
    assert db.read_bytes() == original and env_file.read_bytes() == before and not bridge.calls


def test_listener_requires_private_existing_database(bridge, monkeypatch):
    from dataclasses import replace

    path = bridge.config.db_path
    path.chmod(0o644)
    monkeypatch.setattr(slacksor, "load_config", lambda: replace(bridge.config, policy_path=bridge.path))
    monkeypatch.setattr(
        slacksor, "SlacksorRuntime", lambda **kwargs: pytest.fail("startup reached with public database")
    )
    monkeypatch.setattr(sys, "argv", ["src/slacksor.py", "serve"])
    with pytest.raises(SystemExit, match="0600"):
        slacksor.main()
    assert path.stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("check", ["queue", "reply"])
def test_channel_must_stay_local_between_admission_and_use(bridge, check):
    b = bridge
    b.send(1, "stream", wait=False)
    try:
        for _ in range(400):
            if b.slack.posts:
                break
            time.sleep(0.01)
        assert b.slack.posts
        if check == "queue":
            b.send(2, "queued", wait=False)
            assert b.sessions.queue_depth() == 1
        count = len(b.slack.posts)
        b.slack.shared = True
    finally:
        (b.root / "continue-stream").touch()
    b.wait()
    if check == "queue":
        assert len(b.calls) == 1
    else:
        assert len(b.slack.posts) == count
