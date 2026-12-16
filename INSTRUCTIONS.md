# Slacksor Setup Instructions

## Prerequisites

- Python 3.11+
- Grok Build CLI 2.x or legacy Cursor installed and authenticated
- Slack workspace where you can create/install apps

## Create The Slack App

1. Open [api.slack.com/apps](https://api.slack.com/apps)
2. Click **Create New App** -> **From scratch**
3. Choose a name like `slacksor` and select your workspace

## Configure Bot Token Scopes

In **OAuth & Permissions** add these Bot Token Scopes:

- `chat:write`
- `channels:history`
- `channels:read`
- `channels:manage`
- `channels:join`
- `files:write`
- `reactions:write`
- `users:write`

Install the app to workspace.

After install, copy **Bot User OAuth Token** (starts with `xoxb-`)
Set this value as `SLACK_BOT_TOKEN`.

## Configure Socket Mode

1. Open **Socket Mode**
2. Enable Socket Mode
3. Create an app-level token with scope `connections:write`
4. Copy token (starts with `xapp-`)
   Set this value as `SLACK_APP_TOKEN`

## Configure Event Subscriptions

1. Open **Event Subscriptions**
2. Enable Events
3. Add bot event: `message.channels`

No public URL is required because Slacksor uses Socket Mode.

## Install Dependencies

```bash
cd /path/to/slacksor
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The dashboard requires Textual 8 or later. If you have an older installation, run `python -m pip install -r requirements.txt` inside your virtual environment.

### Try the dashboard offline

Run `./start.sh demo` or `python src/slacksor.py demo`. The demo uses an in-memory database and simulated channels and agents. It runs without tokens, an agent installation or changes to your hook configuration. You can test adding projects, switching models, stopping sample agents and clearing history. All demo changes disappear on exit.

## Configure Environment

```bash
cp .env.example .env
```

Edit `.env`:

- `SLACK_BOT_TOKEN=xoxb-...`
- `SLACK_APP_TOKEN=xapp-...`

Optional runtime knobs:

- `SLACKSOR_DB_PATH=./slacksor.db`
- `SLACKSOR_SESSION_TIMEOUT_SECONDS=0`
- `SLACKSOR_KEEPALIVE_SECONDS=300`
- `SLACKSOR_POST_CHUNK_SIZE=3500`
- `SLACKSOR_POLLING_INTERVAL_SECONDS=1.0`
- `SLACKSOR_ENABLE_IDE_TRANSCRIPT_MIRROR=true`
- `SLACKSOR_ENABLE_CURSOR_HOOKS_SYNC=true`
- `SLACKSOR_SCREENSHOT_DIR=/tmp/slacksor/screenshots`
- `SLACKSOR_SCREENSHOT_DISPLAY=2` (optional; `screencapture -D` 1-based index). If screenshots are all black with the **lid closed** and an **external display**, the built-in display is off and the default capture may still target it; set this to the monitor that actually shows the desktop (often `2` when the built-in is index `1`).

## Run Slacksor

TUI mode (default):

```bash
python src/slacksor.py
```

Headless mode:

```bash
python src/slacksor.py serve
```

Bundled launcher script:

```bash
./start.sh
```

It prompts:

- `Y` or `y` -- runs TUI mode
- `N` or `n` -- runs headless mode (`serve`)

Project management:

```bash
python src/slacksor.py add-project ~/Desktop/MyProject
python src/slacksor.py add-project ~/Desktop/MyProject --channel myproject
python src/slacksor.py list-projects
python src/slacksor.py remove-project ~/Desktop/MyProject
python src/slacksor.py help
python src/slacksor.py model
python src/slacksor.py model gpt-5
python src/slacksor.py stop --workspace ~/Desktop/MyProject
python src/slacksor.py stop
python src/slacksor.py exit
python src/slacksor.py clear-db
python src/slacksor.py clear-db --workspace ~/Desktop/MyProject
python src/slacksor.py clear-db --all
```

## Bridge Commands (Slack)

Slacksor handles these commands locally before sending prompts to the agent.

- `help` -- show bridge capabilities and usage
- `ping` -- check bridge status, uptime, and queue depth
- `model` -- show current default model and options
- `model <name>` -- set default model for new requests (`auto` by default)
- `model-override <name>` -- set per-project model override (use `clear` to remove)
- `branch` -- show git branches with current branch highlighted
- `status` -- show `git status` for the workspace
- `diff` -- show git diff summary with changed lines per file
- `screen` / `screenshot` -- capture the desktop and upload it to the thread
- `stop` / `exit` -- stop active session processing
- `!<command>` -- run a shell command in the workspace (e.g. `!git log --oneline -5`)
- `/<command>` -- use a Cursor command (e.g. `/review`, `/tests`). Looks up `.cursor/commands/<command>.md` in workspace, then `~/.cursor/commands/`

Screenshots are stored outside the project by default under `/tmp/slacksor/screenshots`
as `screenshot-{projectName}.png`. New captures for the same project overwrite the previous
file. On macOS, grant Screen Recording permission to the terminal or launch process running
Slacksor if capture fails.

## TUI Key Bindings

The top bar shows Slack connectivity, agent and queue counts, and the default model when space permits. The project table shows each effective model. A gold ◆ indicates an override. The highlighted row stays selected as the bridge updates.

| Key | Action |
| --- | --- |
| `1`, `2`, `3` | Focus Projects, Active sessions or Activity |
| `Tab`, `Shift+Tab` | Cycle through panels or dialog controls |
| `↑`, `↓`, `PgUp`, `PgDn` | Navigate rows or scroll |
| `/`, `Enter`, `Esc` | Search, return to matches, clear the filter |
| `a`, `e`, `d` | Add, edit or remove a project mapping |
| `Enter` on a row | Edit the project or inspect the session |
| `Ctrl+S`, `Esc` | Save a form or cancel |
| `m` | Choose the default model for new requests |
| `s`, `k` | Stop the selected project's agent or the selected session after confirmation |
| `c` | Open chat history with project and text filters |
| `Space`, `End` | Pause or resume Activity, or jump to the latest entry while focused there |
| `r` | Refresh the dashboard or history |
| `x` | Clear local session history after typing `DELETE` |
| `h`, `?` | Open keyboard help |
| `q` | Quit the dashboard or return from history |

Narrow terminals stack the panels. Below 17 rows, use `Tab` or the number keys to see one panel at a time.

**Project changes.** Choose an existing directory and a unique public channel. Slacksor joins the channel or creates it when needed. Changing the directory moves the local records and keeps session history. Removing a mapping deletes its local sessions and leaves the directory and Slack channel intact. Stop active work before moving, remapping or removing a project.

**Session history.** Press `c` and then `Enter` on a row for the full chat and thread IDs, timestamps in UTC and recorded token usage. To clear only one workspace, select it in the project dropdown, clear any text search, then press `x`. On the dashboard or with **All projects** selected, `x` applies to every project. Clearing history stops affected agents and drops queued requests. Project mappings, settings, transcript checkpoints and hook mappings remain.

## How To Get Tokens Quickly

- `xoxb` bot token: Slack App -> **OAuth & Permissions** -> **Install to Workspace** -> Bot User OAuth Token
- `xapp` app token: Slack App -> **Socket Mode** -> **App-Level Tokens** (scope `connections:write`)

## Agent authentication

The dashboard, headless mode and `start.sh` all check the selected CLI before connecting to Slack. This version runs a single CLI for all mapped projects. It does not apply the multi-CLI branch’s profile policy or owner restrictions. Use only trusted channels, since the existing `!` handler runs shell commands directly.

After the [Grok Build upgrade](https://docs.grok.com/build/whats-new), run `grok whoami` to check your login. If signed out, run `grok login`. Slacksor checks the JSON login status independently of the `grok models` list. It looks for `~/.local/bin/grok` and then `grok` on PATH. Set `SLACKSOR_GROK_BIN` to select a custom executable.

A saved model such as `grok-4.7-high-fast` runs as `grok-4.7` with high reasoning effort. Grok Build 2.0.21 has no equivalent CLI fast switch. Select a current ID with **m** or send `model auto` to use Grok’s default. Grok requests the workspace sandbox for projects and read-only mode for home. Tools that require interactive approval may be declined.

If Grok is absent or you set only `SLACKSOR_CURSOR_BIN`, Slacksor uses the legacy `cursor agent` CLI. Authentication failures stop startup without switching accounts or launching an interactive login.

## Optional Auto Start (macOS launchd)

1. Update placeholders in `com.slacksor.plist`:
   - python executable path
   - working directory
2. Install:

```bash
cp com.slacksor.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.slacksor.plist
launchctl start com.slacksor
```

3. Verify:

```bash
launchctl list | grep slacksor
```

4. Stop/unload:

```bash
launchctl stop com.slacksor
launchctl unload ~/Library/LaunchAgents/com.slacksor.plist
```
