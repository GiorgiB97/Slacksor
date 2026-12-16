<p align="center">
  <img src="assets/header.jpg" alt="Slacksor" width="300" />
</p>

<h1 align="center">Slacksor</h1>

<p align="center">
  A local Slack bridge for Grok Build, Codex, Claude Code and legacy Cursor.<br/>
  Select an approved CLI profile per project or Slack thread.
</p>

---

## Terminal dashboard

![Slacksor dashboard showing sample projects, active sessions and activity](assets/dashboard.png)

After [installing dependencies](INSTRUCTIONS.md#install-dependencies), run `./start.sh demo` to try the dashboard offline. It uses sample sessions in memory. Changes disappear when you quit. It skips Slack, external CLIs, the local database file and hook setup.

## Getting started

Read the [setup instructions](INSTRUCTIONS.md) and [profile and upgrade guide](PROFILES.md) before enabling Socket Mode. Leave existing credentials in their current locations. Run the following checks with the project virtual environment active.

```sh
python src/slacksor.py init-policy --help
python src/slacksor.py doctor
python src/slacksor.py demo
python -m pytest -q
```

## How it works

- The owner’s ordinary messages enter over Slack Socket Mode. Local policy pins workspace, app, owner, channel and checkout.
- Press **p** on the dashboard to add or edit profiles and assign a project default. The bridge queues work per checkout. Different projects can run concurrently.
- Type **cli** in Slack for approved choices. **cli NAME** persists in that thread and **cli clear** returns to its default. **model** and **model-override** select models. Use **stop** in the active thread to cancel.
- Each profile keeps its own native session. Only missing confirmed turns are transferred within the project’s approved domain. The CLI runs in the existing checkout, with its native permissions. Account routing leaves filesystem enforcement to the provider and OS.
- An optional [private channel](PROFILES.md#local-command-review) can send `!command` drafts to the Mac. Press **b** to review, then type `RUN` locally. Command output stays on the Mac. Screenshots and unverified history remain disabled.

## Moving from Cursor to Grok Build

The [Grok Build upgrade](https://docs.grok.com/build/whats-new) can redirect `agent` and `cursor-agent` to Grok. Slacksor stops a legacy Cursor request if it detects this change. Grok has its own login check, models and session IDs.

1. Check `grok --version` for 2.x. Run `grok whoami --format json` locally. If signed out, run `grok login` and check again.
2. After [offline setup](PROFILES.md#offline-setup-for-existing-installs), highlight a mapped project and press **p**. Add a **Grok Build** profile named `grok` with the expected email and matching team ID if present. Choose **Make default** and save with **Ctrl+S**. Leave the model on `auto` or enter approved model IDs and use **m** to select one.
3. Detach the old Cursor profile from the project if its executable now runs Grok. Run `python src/slacksor.py doctor --policy "$HOME/.slacksor/policy.json"` with your actual policy path. Start a new Slack thread and send `cli` to confirm the default. Use `cli grok` for an explicit thread switch.

## Claude Code with multiple organizations

1. For each organization, put only `ANTHROPIC_API_KEY=…` in a separate private `.env` (0600) outside Git. Use a private parent directory (0700) and a separate Claude config directory per organization.
2. Press **p** on the mapped project. Choose Claude Code, enter a unique domain, the organization UUID, both absolute paths and the checkout ID from `python src/slacksor.py repo-id /absolute/path/to/repo`. Leave email blank and select **Make default**.
3. Run `python src/slacksor.py doctor --policy "$HOME/.slacksor/policy.json"` with your actual policy path. Each Claude turn checks the selected key’s organization before sending the prompt. This uses [API billing](PROFILES.md#claude-api-keys-per-organization). Your terminal login stays unchanged.

## Requirements

- Python 3.11+ and the dependencies in requirements.txt
- A supported CLI with a verified login or Claude API profile
- A Slack application with Socket Mode

## License

MIT

## Disclaimer

This project is a proof of concept, built primarily with the assistance of Cursor AI. It is provided as-is with no guarantees of reliability or fitness for production use. You are welcome to fork, modify, and redistribute this work, provided you include attribution to the original project.
