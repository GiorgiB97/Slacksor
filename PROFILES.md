# CLI profiles and account routing

Slacksor routes owner messages from a configured Slack channel to the CLI profile approved for its mapped checkout. The account check happens **before each prompt**, including queued turns. A different identity, missing tool, unsupported status command or unavailable profile stops that request. No automatic provider fallback or login switching occurs.

**Routing controls attribution.** The process runs under the current OS user in the real checkout. Its provider permissions, normal filesystem access, Git configuration and OS services still apply. Asking an already running agent to work elsewhere still uses that agent’s account. Slacksor does not provide a separate OS account, Keychain, VM, Git identity, security sandbox or billing guarantee. Never route employer material through a personal project. Use only accounts, Slack channels and repositories authorized for the material.

## Opt-in upgrade

1. Keep the old checkout, environment and database. Back up the SQLite database with SQLite backup tooling and keep the backup private. Use a backup owned by you in a private directory. After closing writers, set the backup to mode 0600 with chmod 600 on the backup file and point SLACKSOR_DB_PATH at it. The listener rejects non-private database files and SQLite sidecars before opening the database. It never changes an existing file’s permissions. Test the new release against a **copy**, never two active bridges on the same app or database.
2. Activate the project virtual environment. The dashboard entry point is `python src/slacksor.py`. If your local alias runs this command, append the subcommands below to that alias after it points at the chosen release.
3. Run `python src/slacksor.py doctor` to check local installations and logins. This does not start Socket Mode or submit a prompt. Run sign-in commands yourself in the correct local account, outside Slack. Login profiles require no API keys. For API billing, follow [Claude API keys per organization](#claude-api-keys-per-organization).
4. Ask your workspace administrator to verify the installed app ID, workspace ID and authorized owner’s **member ID**. Confirm channel IDs in Slack and review the corresponding canonical paths on the Mac. Workspace membership, a channel name or a previous message cannot establish authority. Use the offline setup below and keep existing Slack tokens unchanged.
5. Set `SLACKSOR_POLICY` locally to the absolute path of the new private policy. Run `python src/slacksor.py doctor --policy /absolute/path/to/policy.json`. Review each check. This confirms available login metadata at check time. It does not submit a paid completion or confirm tool permissions. Avoid switching accounts during a turn.
6. After local review, stop the old instance before starting the new one. Use the dashboard to bind further projects with **p** or run `serve` with previously reviewed bindings. Verify one personal project in a new thread. Roll back by stopping the new instance and restoring the old checkout and pre-upgrade database.

### Offline setup for existing installs

An alias such as `sc` or `slacksor` can run the same subcommands once it points at this release. Run `sc init-policy --help` or use the Python entry point. Replace all example IDs with locally verified values. The following creates a new policy with **zero agent access**.

```sh
mkdir -m 700 "$HOME/.slacksor"
python src/slacksor.py init-policy "$HOME/.slacksor/policy.json" \
    --team TEXAMPLE --owner UOWNER --app AEXAMPLE
```

To attach Grok Build to reviewed personal mappings during setup, use the following form **instead**. Supply a local SQLite backup, repeat `--personal CHANNEL ROOT` for each personal mapping, then enter the expected login email at the local prompt. An exact, unique ID and path match is required. The setup command never starts Slack, reads the old environment, changes the database or overwrites a policy. It never infers work authorization. Leave employer projects out and explicitly bind them in the dashboard after setup.

```sh
python src/slacksor.py init-policy "$HOME/.slacksor/policy.json" \
    --team TEXAMPLE --owner UOWNER --app AEXAMPLE \
    --from-db /absolute/path/to/backup.db --cli grok \
    --personal CPROJECT /absolute/path/to/checkout
```

For an existing home mapping, add `--general CGENERAL` for the fixed shortcuts only. To authorize an agent, also name that exact ID and home path with `--personal CGENERAL "$HOME"` and choose `--cli grok`, `--cli codex` or `--cli cursor` explicitly. Review the broad access described below. The existing alias, credential files, database, startup service and any live process are untouched by this setup command.

### Example personal policy

```json
{
  "team": "TEXAMPLE",
  "owner": "UOWNER",
  "app": "AEXAMPLE",
  "profiles": {
    "grok": {
      "label": "Personal Grok Build",
      "cli": "grok",
      "domain": "personal",
      "email": "owner@example.test"
    },
    "codex": {
      "label": "Personal Codex",
      "cli": "codex",
      "domain": "personal",
      "email": "owner@example.test",
      "auth": "login",
      "model": "auto",
      "models": ["gpt-5"]
    }
  },
  "projects": {
    "CPROJECT": {
      "root": "/absolute/path/to/checkout",
      "default": "grok",
      "profiles": ["grok", "codex"]
    }
  }
}
```

The existing SQLite mapping must match both channel ID and canonical directory. Names and Slack text never become paths. A new dashboard mapping alone grants no agent access. An old environment file still loads. A listener without explicit authorization fails closed. No defaults are guessed from the owner of the Mac or a channel name.

### Local dashboard

Press **p** on the main dashboard. Pick *Add a profile* or choose an existing record. Enter a short lowercase ID for Slack and a non-sensitive label. Choose Grok Build, Codex, Claude Code or Legacy Cursor, expected email, optional local executable and supported configuration directory. Specify an approved model list and a default from that list, or use `auto`. Leave the executable blank for a trusted installation preset. The executable field accepts an absolute executable path, never a shell command. Only fixed adapter arguments are used.

Use **m** on the selected project to choose a model for its default profile. A gold ◆ shows an active project override. Personal Cursor retains the legacy global model picker. Use `model` in a Slack thread to adjust a different approved profile.

Choose *Make default*, *Allow in this project*, *Detach* or *Leave unchanged* for the highlighted project. Save with Ctrl+S. The first binding must be a default. A disabled profile cannot be a default. Stop active and queued turns before editing. Change a default and detach all references before removal. Removal asks for confirmation. Editing or replacing identity information requires detaching the profile first. External file changes require a reload. Adding a profile, editing a label or changing models preserves existing sessions. A disabled, removed or replaced profile invalidates only the threads in which that identity participated. Re-adding its name cannot revive those threads after Slacksor has observed the revocation. Changing the workspace, owner, app, channel, checkout or domain also requires a new thread. The bridge explains the refusal to the authorized owner.

### Work accounts

Use a unique `domain` slug for each organization and the same domain in its project and profile entries. Obtain the stable local checkout ID with `python src/slacksor.py repo-id /absolute/path/to/checkout`. This reads directory metadata only. For a work profile, enter the permitted IDs in `repos`, the exact expected organization ID in `organization`, and the expected email for login profiles. API-key profiles omit email. A work project must include its `repo` ID. The dashboard computes it when binding a new work project. The ID includes canonical path and filesystem identities of the root and its ordinary `.git` directory. Replaced or moved checkouts require reauthorization. Linked Git worktrees, symlink roots and non-Git work folders are unsupported for employer profiles.

Each channel has one domain. Its approved profiles may use different providers in that domain. Multiple profiles of the same provider with different accounts require separate project bindings. A configured work checkout cannot also be assigned a personal profile. An employer profile cannot be selected by name from other projects or the general channel. Review changes to permissions or repo ownership locally before sending messages.

### Provider checks and limits

| Provider | Auth and account selection | Execution |
| --- | --- | --- |
| Grok Build 2.x | `grok whoami --format json` must return a signed-in account and matching email. Work requires a matching team ID. Run `grok login` locally if needed. | One prompt on stdin with `--single --verbatim`, explicit `--cwd`, `stream-json`, `dontAsk` and the workspace sandbox. Native resume uses exact session UUIDs. Cross-session memory, subagents and web search are disabled. |
| Legacy Cursor | `agent status --format json` must confirm a signed-in user and expected email. A work binding also requires a matching team ID. Use `agent login` locally. Profiles do not switch Cursor accounts. | `agent` or `cursor agent` with print, stream JSON, explicit workspace, sandbox enabled and native resume. No forced trust or blanket approvals. Some changes may require a local session. |
| Codex | `codex login status` indicates login mode. Slacksor uses the local stdio app-server `account/read` with refresh disabled to check ChatGPT identity. It rejects API-key mode, unknown unbound plans and ambiguous team names. Work requires a verifiable account or workspace ID. Use `codex login` locally. | `codex exec --json` and `exec resume` in the checkout with workspace-write, no shared daemon, ignored user config, hooks and apps disabled, web search off. Native workspace-write can modify and delete files in its writable areas. It is not a read boundary. Older CLI versions may lack these switches. |
| Claude Code | Approved work bindings only. Requires version 2.1.268+ and a dedicated directory per identity. Choose a verified claude.ai subscription login or an organization-checked API key. | Print, stream JSON, native resume and `dontAsk`. Read and search tools, checkout-relative edits and writes, and Bash subject to the native sandbox. API profiles also use `--bare`. |

Slacksor checks common local executable paths and the macOS ChatGPT bundled Codex CLI. Set `SLACKSOR_GROK_BIN`, `SLACKSOR_CURSOR_BIN`, `SLACKSOR_CODEX_BIN` or `SLACKSOR_CLAUDE_BIN` to an absolute path for a custom installation. Each named profile can specify its own `binary`. Executables must resolve outside mapped checkouts. A Codex profile can select a pre-existing `config_dir` for the child’s `CODEX_HOME`. Sign in directly with the CLI in that home. Support for distinct Codex accounts depends on its credential store and available identity metadata. Slacksor refuses a mismatch. Never assume different directories guarantee different macOS Keychain accounts.

### Grok Build after a Cursor upgrade

Follow the [migration steps](README.md#moving-from-cursor-to-grok-build). Slacksor looks for `grok` first and also recognizes upgraded `~/.local/bin/agent` and `~/.local/bin/cursor-agent` aliases. It checks the version before accessing the account. An upgraded alias cannot serve a Cursor profile. Add a new Grok profile and start a new thread to keep earlier turns private. For a custom installation, set the profile’s executable path or export `SLACKSOR_GROK_BIN` in the shell before running `doctor`. The diagnostic command skips the bridge’s `.env` file.

Use the [local Grok login](https://docs.grok.com/build/cli/reference). Leave the config directory and key file empty. The bridge omits inherited `GROK_API_KEY` and `XAI_API_KEY`. The account check may need a network connection even after login. A signed-in response without an email blocks the turn. Enter the returned team ID in the organization field if present. A login without a verifiable team ID cannot serve a work project. Run `doctor --policy` with the policy path after changes. It exits nonzero if any bound profile fails its check.

The [Grok sandbox](https://docs.grok.com/build/features/sandbox) can read outside the checkout. Its read-only mode still allows writes to Grok state and temporary directories. Local tool permissions can prevent unattended edits or builds.

### Claude API keys per organization

Use this mode only with permission to use **API billing**. It verifies the [organization associated with the key](https://platform.claude.com/docs/en/api/http/organization/retrieve). It cannot verify a personal email or distinguish billing workspaces inside the same organization.

1. Outside all repositories, create a separate private directory for each organization. For example, with `~/.slacksor` already set up, run `mkdir -m 700 "$HOME/.slacksor/acme" "$HOME/.slacksor/acme/state"`. Use a private editor to create `~/.slacksor/acme/.env` with permissions 0600. Put just one literal assignment `ANTHROPIC_API_KEY=…` in it, using a Claude Console developer key. Keep the key out of Slack, the bridge’s own `.env`, the policy and shell history.
2. Get the organization's UUID from its Console and run `python src/slacksor.py repo-id /absolute/path/to/repo`. In the dashboard, highlight the existing project and press **p**. Add a Claude Code profile with a distinct domain, that organization UUID and the approved checkout ID. Leave the login email empty, enter the absolute paths to the new state directory and key file, select **Make default** and save with Ctrl+S. Use a new profile for a different identity.
3. Run `python src/slacksor.py doctor --policy "$HOME/.slacksor/policy.json"` using your actual path. For API profiles this sends the selected key to Anthropic over HTTPS to check its organization. It sends no prompt or checkout content. A failed lookup blocks that profile. Confirm the displayed organization check succeeds before using a fresh thread.

For manual setup, merge this example into your existing policy’s `profiles` object. Replace the example paths, UUID and checkout ID. Give the matching project the same `domain`, its exact `repo` ID and this profile in both `profiles` and `default`.

```json
{
  "acme": {
    "cli": "claude",
    "domain": "acme",
    "auth": "api_key",
    "organization": "00000000-0000-0000-0000-000000000001",
    "config_dir": "/Users/you/.slacksor/acme/state",
    "env_file": "/Users/you/.slacksor/acme/.env",
    "repos": ["REPLACE_WITH_CHECKOUT_ID"]
  }
}
```

Slacksor rereads the file on every launch, including resumed and queued turns. It passes only the verified key to the selected Claude process. [Bare mode](https://code.claude.com/docs/en/headless) skips login fallback and auto-discovered project instructions, including CLAUDE.md. The bridge omits user and project settings such as `apiKeyHelper`. [Managed login restrictions](https://code.claude.com/docs/en/authentication) may still prohibit API keys. Use a subscription profile in that case. A same-user process can still access local files and the selected CLI can access its own environment. Use separate OS accounts when you need stronger separation.

### Two Claude Code work logins on one Mac

Anthropic [documents separate claude.ai login directories](https://code.claude.com/docs/en/authentication#log-in-with-multiple-accounts). Slacksor requires **Claude Code 2.1.268 or later** because the [CLI reference](https://code.claude.com/docs/en/cli-reference) specifies that minimum for `configDirectory`. Older clients stop at the version check. The successful 2.1.268 protocol is covered by simulated clients. Verify it against your actual employer-approved installation before enabling work.

Use the unmodified CLI with each employer’s permission. Sign in once per dedicated directory in a terminal outside the repositories. Confirm the intended organization in each login. These environment assignments apply to individual commands.

```sh
mkdir -m 700 "$HOME/.slacksor/account-one" "$HOME/.slacksor/account-two"
CLAUDE_CONFIG_DIR="$HOME/.slacksor/account-one" claude auth login
CLAUDE_CONFIG_DIR="$HOME/.slacksor/account-one" claude auth status
CLAUDE_CONFIG_DIR="$HOME/.slacksor/account-two" claude auth login
CLAUDE_CONFIG_DIR="$HOME/.slacksor/account-two" claude auth status
```

In **p**, create two named Claude profiles. Give each the absolute path to its own directory, a distinct employer domain, its expected email and organization ID and its approved checkout IDs. Make each the default for its own project. One executable can serve both. Keep the directories private and separate from the default Claude directory. Do not paste auth output into Slack.

For each subscription probe and turn Slacksor creates an independent child environment. It sets `CLAUDE_CONFIG_DIR`, requests the expected login method and organization through native settings, and omits inherited API keys, OAuth variables and Slack credentials. It requires `loggedIn`, a matching `configDirectory`, email and `orgId`, `authMethod=claude.ai`, `apiProvider=firstParty`, a Team or Enterprise `subscriptionType` and no API key source. Subscription profiles reject missing or different metadata, API billing, keyless Console logins and externally injected tokens. Review local status and run `doctor --policy` after any update. Slacksor does not read login files, obtain tokens, change the global login or configure Claude Desktop. See [Anthropic’s credential rules](https://code.claude.com/docs/en/legal-and-compliance).

For builds and tests the adapter requests [Claude’s native sandbox](https://code.claude.com/docs/en/settings-reference#sandbox-failifunavailable) with fail-if-unavailable, no sandbox exceptions and automatic permission only for sandboxed Bash. It supplies no blanket Bash allow rule. Managed policy retains precedence. A missing sandbox, denied tool, missing dependency or blocked network can prevent completion. Review those tasks locally. No live build, sandbox enforcement or employer billing was tested. Preflight checks cannot lock an account between status and launch, protect secrets from same-user programs or guarantee how a provider bills a turn.

See [Slack Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/), [Codex noninteractive execution](https://developers.openai.com/codex/noninteractive/) and [Codex account status](https://developers.openai.com/codex/app-server/).

## Slack usage

| Message | Effect |
| --- | --- |
| `cli` or `/cli` | Show current and default profile and enabled choices for this project |
| `cli grok` or `/cli codex` | Switch that thread to the named approved profile |
| `cli clear` | Resume the project default |
| `model` or `/model NAME` | Show choices or set this profile’s model |
| `model-override NAME` or `model-override clear` | Set or clear a project override |
| `ping`, `help`, `stop`, `exit` | Check status, show commands or stop this thread’s running agent |

Use the bare forms if Slack intercepts leading slashes. These commands use the existing message handler. No Slack configuration changes are needed for the bare forms on existing subscribed channels. Personal Cursor retains the project override and the legacy global model when configured for auto. Other model settings are scoped by project and profile and limited to `auto` and approved IDs. Profile selection is captured at admission, so queued messages keep their originally selected profile.

Grok Build and Cursor post completed assistant text events progressively. Slacksor suppresses tool events, raw protocol output and likely credentials. Only a successful final result commits the turn. If a process fails after a partial reply, that visible text is excluded from subsequent handoffs.

Switching providers authorizes sending the missing confirmed user and assistant turns to the chosen profile in the same approved domain. Each profile has its own native session and history position. A return trip sends only turns since its last completion. Slacksor never fetches unrelated Slack links, bot history, hook transcripts, tool results or credentials for handoff. Oversized handoffs fail instead of silently dropping history. An interrupted native turn starts fresh next time from committed history. A failure before prompt submission retains the old native checkpoint. Legacy chat IDs and hook data stay in SQLite, but old threads cannot prove their owner and account. Start a fresh thread after migration.

### Local command review

1. Use a private, unshared channel in the configured workspace. Invite the bot and enable [private channel events](INSTRUCTIONS.md#configure-event-subscriptions). A dedicated channel without a project mapping uses your home directory for local review. A mapped personal project must be authorized in the policy and uses its checkout. An existing `general` mapping must point to your home. Work projects cannot opt in.
2. Add the top-level field `"shell_channel": "CEXAMPLE"` to the private policy, replacing the example with the verified channel ID. Keep the owner, workspace, app and existing project mappings. Start the dashboard with `sc` or `python src/slacksor.py` after stopping any older listener. Headless `serve` ignores drafts.
3. Send a plain, single-line message from the owner account, for example `!printf '%s' 'hello world' | tr a-z A-Z`. Use straight quotes, up to 2,048 printable characters and no Slack-formatted links or mentions. The listener accepts ordinary private-channel client events with a client message ID. It rejects rich formatting, forwards, edits, files, bot and app markers and likely secrets. No agent or transcript submits commands.
4. On the Mac, press **b** within two minutes. Check the channel, directory and full command. Type **RUN** and press Enter only for a command you wrote. Escape discards it. A second draft cannot replace a pending one. Remove `shell_channel` and reload the listener to turn the feature off.

Slack can identify an account but [software can also post with a user token](https://docs.slack.dev/reference/methods/chat.postMessage/). A client ID cannot prove human authorship. The local confirmation is required for each command. The dashboard runs the reviewed text with `/bin/sh` as your Mac user, with only HOME, PATH and LANG supplied and no interactive stdin. It permits pipes, quoting and redirection. It stops waiting after 30 seconds and shows up to 1 KiB of output only on the Mac. Commands can still read files accessible to you. Neither command text nor output is saved in bridge history or sent to a model. Slack retains the original message.

## Security and compatibility

- Outbound Socket Mode only. The bot’s workspace is verified with Slack. Admission checks the envelope app, team, bot authorization, configured owner, channel, mapping and timestamps. Slacksor checks channel membership and rejects shared channels at admission, before a queued turn runs, before prompt delivery and before sending agent text. A failed metadata lookup withholds delivery. Slack cannot make this check atomic with a post or prevent future sharing of channel history. The app requires the appropriate channel read scope. New, ordinary typed messages only. Bot, file, transcript, edited and forwarded events are ignored. Duplicate events and late arrivals are rejected durably. Delivery is at most once. Resubmit a new message after a crash or transient failure.
- Protect the Slack account, app tokens, local configuration and database. Owner account takeover can issue apparently valid prompts. Compromised tokens can expose workspace data or disrupt the bridge within their scopes. Socket authentication does not establish that the human behind an authenticated session is trustworthy. Replies are visible to channel members. Token-pattern suppression is best effort. Never put secrets in prompts.
- A designated `general` ID in the policy permits `ping` and, by default, `!pwd` for the existing mapping. To continue an existing broad home mapping, also add the **same channel ID** to `projects` with the exact home root and an explicitly approved personal Grok Build, Codex or legacy Cursor profile. Cursor uses its sandbox with that broad workspace. Grok Build and Codex request read-only access for the home mapping. Use a mapped checkout for edits and builds. A home-root agent may still read personal or employer files. Never assume account routing is file isolation. No work profile or automatic provider migration. Unmapped channels cannot start agents.
- With [local command review](#local-command-review) enabled, all `!` requests go through the private draft workflow. Use bare `ping` for bridge status. Without it, only the fixed `!ping` and `!pwd` shortcuts are available. IDE hooks and transcript mirroring are dormant in this listener. Existing installed hook files are untouched. No model output or fetched history is re-dispatched as commands. macOS sleep prevention still uses `caffeinate -s`.
- SQLite adds event receipts, routes, native checkpoints and confirmed turns. Treat the database as private plaintext and set mode 0600. History clearing removes the matching bridge turns and checkpoints. Replay receipts remain. Native provider session files have separate retention. State is local and one running bridge per database is supported.

## Acceptance checklist

- Run `python -m pytest -q` in the project environment. The integration tests mock Slack and launch temporary fake CLIs. They exercise simultaneous project routes, state directories, rejected account metadata, streaming, revocation, offline setup and restart continuity. They do not validate live account switching, model billing or provider filesystem enforcement.
- Verify local doctor results, open **p**, add and edit a profile, set a project default, and check the removal guard.
- In an approved test channel after rollout, use `ping`, `cli`, `model` and a fresh thread. Confirm a profile switch stays in one thread, a new thread uses the default, and the original thread’s choice survives a restart.
- Verify a different channel does not list the profile. Confirm the actual account and billing in each provider before authorizing work use.
