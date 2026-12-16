# Slacksor Setup Instructions

## Prerequisites

- Python 3.11+
- A supported local CLI signed in for the selected profile
- Slack workspace where you can create/install apps

For an existing install, keep your app and credentials. Follow [offline setup for existing installs](PROFILES.md#offline-setup-for-existing-installs) before starting the new listener. A local alias can run `sc init-policy --help` once it points at this version.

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

For private channels, add the `groups:read` and `groups:history` bot scopes, subscribe to [`message.groups`](https://docs.slack.dev/reference/events/message.groups/), reinstall the app if permissions changed and invite the bot to the private channel. See [local command review](PROFILES.md#local-command-review) to opt in separately.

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

Run `./start.sh demo` or `python src/slacksor.py demo`. The demo uses an in-memory database and simulated channels and agents. It runs without tokens, external CLIs or changes to your hook configuration. You can test adding projects, switching models, stopping sample agents and clearing history. All demo changes disappear on exit.

## Configure Environment

```bash
cp .env.example .env
```

Edit `.env`:

- `SLACK_BOT_TOKEN=xoxb-...`
- `SLACK_APP_TOKEN=xapp-...`

Use `python src/slacksor.py init-policy --help` for offline setup. Set `SLACKSOR_POLICY` to the absolute path of your private routing file. See the [profile guide](PROFILES.md) for the required Slack IDs, terminal checks, migration procedure and sample JSON. Existing SQLite mappings alone never authorize a new agent.

Optional runtime settings include SLACKSOR_DB_PATH, SLACKSOR_SESSION_TIMEOUT_SECONDS, SLACKSOR_KEEPALIVE_SECONDS, SLACKSOR_POST_CHUNK_SIZE and SLACKSOR_POLLING_INTERVAL_SECONDS. A zero session timeout disables the deadline.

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

For project management, use the commands below. The terminal `model` command controls the legacy personal Cursor default. For Grok Build, Codex and work profiles, use **m** on the dashboard or send `model` in an approved Slack thread.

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

## Bridge commands

See [Slack usage](PROFILES.md#slack-usage) for thread profile switching, provider model selection and stopping an agent. Use plain messages if Slack handles slash-prefixed text itself.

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
| **m** | Choose the model for the selected project's default profile. Personal Cursor uses its legacy global default |
| **p** | Manage CLI profiles and the selected project’s default |
| `s`, `k` | Stop the selected project's agent or the selected session after confirmation |
| `c` | Open chat history with project and text filters |
| `Space`, `End` | Pause or resume Activity, or jump to the latest entry while focused there |
| `r` | Refresh the dashboard or history |
| `x` | Clear local session history after typing `DELETE` |
| `h`, `?` | Open keyboard help |
| `q` | Quit the dashboard or return from history |

Narrow terminals stack the panels. Below 17 rows, use `Tab` or the number keys to see one panel at a time.

**Project changes.** Choose an existing directory and a unique public channel. Slacksor joins the channel or creates it when needed. Changing the directory moves the local records and keeps session history. Review the private routing file separately and begin a new thread after a remap. Removing a mapping deletes its local sessions and leaves the directory and Slack channel intact. Stop active work before moving, remapping or removing a project.

**Session history.** Press `c` and then `Enter` on a row for the full chat and thread IDs, timestamps in UTC and recorded token usage. To clear only one workspace, select it in the project dropdown, clear any text search, then press `x`. On the dashboard or with **All projects** selected, `x` applies to every project. Clearing history stops affected agents and drops queued requests. Project mappings, settings, transcript checkpoints and hook mappings remain.

## How To Get Tokens Quickly

- `xoxb` bot token: Slack App -> **OAuth & Permissions** -> **Install to Workspace** -> Bot User OAuth Token
- `xapp` app token: Slack App -> **Socket Mode** -> **App-Level Tokens** (scope `connections:write`)

## CLI authentication

Use the [provider checks](PROFILES.md#provider-checks-and-limits) to verify the account before rollout. If `cursor-agent update` installed Grok Build, follow the [Grok migration steps](README.md#moving-from-cursor-to-grok-build). Claude work profiles require 2.1.268+ and a dedicated directory per account. [Claude API billing](PROFILES.md#claude-api-keys-per-organization) accepts one private key file per organization. The launcher never starts an interactive login or rewrites .env.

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
