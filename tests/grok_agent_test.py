"""Exercise the real subprocess and startup paths with an offline Grok executable."""

import json
import logging
import sys
import time
from types import SimpleNamespace
from uuid import UUID

import pytest

from db import Database
from cursor_agent import CursorAgentClient
from grok_agent import GrokAgentClient, local_agent
import slacksor


@pytest.fixture
def grok(tmp_path, monkeypatch):
    cli = tmp_path / ".local/bin/grok"
    cli.parent.mkdir(parents=True)
    cli.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
home = Path.home()
assert not set(os.environ) & {"SLACK_APP_TOKEN", "SLACK_BOT_TOKEN", "XAI_API_KEY", "ANTHROPIC_API_KEY"}
if args == ["--no-auto-update", "whoami", "--format", "json"]:
    print((home/"status").read_text())
elif args == ["--no-auto-update", "models"]:
    print("Available models:\n  - default\n  * grok-4.7 (default)\n  - gpt-5.5\n  - grok-4.7")
else:
    assert "--single" in args and "--verbatim" in args
    assert args[args.index("--output-format")+1] == "stream-json"
    assert Path(args[args.index("--cwd")+1]) == Path.cwd()
    assert not {"--trust", "--force", "--always-approve", "--workspace", "--print"} & set(args)
    prompt = sys.stdin.read()
    with (home/"calls").open("a") as f:
        f.write(json.dumps([args,prompt])+"\n")
    if prompt == "fail":
        print("private CLI diagnostics",file=sys.stderr)
        sys.exit(1)
    if prompt == "expired":
        print("Not logged in. Try grok login.",file=sys.stderr)
        sys.exit(1)
    session = args[args.index("--resume" if "--resume" in args else "--session-id")+1]
    print(json.dumps({"type":"system","session_id":session}))
    if prompt == "wrong-session":
        print(json.dumps({"type":"assistant","session_id":"other","message":{"content":[{"type":"text","text":"unexpected"}]}}))
    if prompt == "result-only":
        print(json.dumps({"type":"result","sessionId":session,"subtype":"success","result":"final"}))
        sys.exit(0)
    print(json.dumps({"type":"tool_call","text":"hidden"}))
    print(json.dumps({"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"hello"}]}}))
    print(json.dumps({"type":"result","session_id":session,"subtype":"success","result":"hello"}))
''')
    cli.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SLACKSOR_CURSOR_BIN", raising=False)
    monkeypatch.delenv("SLACKSOR_GROK_BIN", raising=False)
    for name in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "XAI_API_KEY"):
        monkeypatch.setenv(name, "test-only")
    (tmp_path / "status").write_text('{"isAuthenticated":true}')
    return cli


def test_explicit_cli_paths(grok, monkeypatch):
    monkeypatch.setenv("SLACKSOR_CURSOR_BIN", "/opt/cursor")
    assert isinstance(local_agent(), CursorAgentClient)
    monkeypatch.setenv("SLACKSOR_GROK_BIN", str(grok))
    assert isinstance(local_agent(), GrokAgentClient)
    assert local_agent().binary == str(grok)


def test_grok_stream_checks(grok, tmp_path):
    client = local_agent()
    chunks = []

    def turn(prompt):
        return client.run_prompt("", tmp_path, prompt, "auto", 5, 0, chunks.append)[1]

    assert turn("expired").status == "auth_required"
    with pytest.raises(RuntimeError, match="session ID"):
        turn("wrong-session")
    assert not chunks
    assert turn("result-only").status == "completed"
    assert chunks == ["final"]


def test_grok_startup_and_catalog(grok, app_config, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    old = Database(app_config.db_path)
    old.set_model_options_cache(["cursor-only"], 3600)
    old.close()
    runtime = slacksor.SlacksorRuntime(app_config, logging.getLogger("test"))
    try:
        runtime.ensure_agent_auth()
        assert runtime.router._get_model_options() == ["auto", "grok-4.7", "gpt-5.5"]
        assert not (tmp_path / "calls").exists()
    finally:
        runtime.db.close()


@pytest.mark.parametrize("status,reason", [
    ('{"isAuthenticated":false}', "grok login"),
    ('{"isAuthenticated":"false"}', "whoami"),
    ("invalid JSON", "whoami"),
])
def test_grok_login_errors_are_actionable(grok, app_config, tmp_path, status, reason, caplog):
    (tmp_path / "status").write_text(status)
    runtime = slacksor.SlacksorRuntime(app_config, logging.getLogger("test"))
    try:
        with caplog.at_level(logging.INFO), pytest.raises(SystemExit):
            runtime.ensure_agent_auth()
        assert reason in caplog.text and "cursor agent" not in caplog.text
    finally:
        runtime.db.close()


def test_grok_turns_and_restart(grok, app_config, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    messages = []
    for turn, prompt in enumerate(("fail", "--always-approve", "next", "fresh"), 1):
        runtime = slacksor.SlacksorRuntime(app_config, logging.getLogger("test"))
        db = runtime.db
        if turn == 1:
            db.add_project(str(workspace), "test", "C1")
            db.get_or_create_session(str(workspace), "C1", "1", "old-cursor-id")
            db.set_default_model("grok-4.7-high-fast")
        runtime.sessions._slack = SimpleNamespace(
            post_message=lambda channel, text, thread_ts: messages.append(text),
            add_reaction=lambda *args: None, remove_reaction=lambda *args: None,
        )
        runtime.sessions.handle_message(str(workspace), "C1", "1" if turn < 4 else "2",
                                        str(turn), prompt, model_override="auto" if turn == 4 else None)
        deadline = time.monotonic() + 4
        while runtime.sessions.get_active_for_workspace(str(workspace)):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert db.get_session("C1", "1")["cursor_chat_id"] == "old-cursor-id"
        assert db.get_default_model() == "grok-4.7-high-fast"
        db.close()
    calls = [json.loads(line) for line in (tmp_path / "calls").read_text().splitlines()]
    failed, first, resumed, fresh = (args for args, _ in calls)
    assert calls[1][1] == "--always-approve" and "--always-approve" not in first
    native = first[first.index("--session-id") + 1]
    assert str(UUID(native)) == native and native not in failed and native not in fresh
    assert resumed[resumed.index("--resume") + 1] == native and "--session-id" not in resumed
    assert "--session-id" in fresh and "--model" not in fresh
    assert first[first.index("--model") + 1] == "grok-4.7"
    assert first[first.index("--reasoning-effort") + 1] == "high"
    assert messages.count("hello") == 3 and "hidden" not in str(messages)
    assert "private CLI diagnostics" not in str(messages)
