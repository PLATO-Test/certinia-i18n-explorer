# Getting started

From nothing to a first `report.md`, on Windows. You need a Claude subscription and two sandbox users of your own (staff and manager) with their passwords: the
Salesforce admins issue them. You create your own working folder in step 2.

## Step 1. Install the tools

```powershell
irm https://claude.ai/install.ps1 | iex
winget install --id=astral-sh.uv -e
winget install --id=Git.Git -e
```

Open a new terminal so it finds the programs, then log in to Claude Code once: run `claude`, log in
with your Claude account, type `/exit`.

Git is needed because Claude Code downloads the plugin from GitHub with it (step 3). The repository is public:
no GitHub account is needed.

**Check:** `claude --version`, `uv --version` (0.9.0 or later) and `git --version` each print a version.

## Step 2. Create your working folder

The working folder is the folder you start Claude Code in. Nobody hands it out: you create it, empty, outside
OneDrive (it syncs the run folders). It will hold your settings and use cases, and the runs are written there:

```powershell
mkdir C:\i18n-work
cd C:\i18n-work
```

## Step 3. Install the plugin

In any terminal:

```powershell
claude plugin marketplace add https://github.com/PLATO-Test/certinia-i18n-explorer.git
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer
```

Claude Code downloads the plugin from GitHub with Git. The plugin is installed for you (user scope): it works in
every folder you start Claude Code in.

**Check:** `claude plugin list` shows `certinia-i18n-explorer@certinia-i18n-explorer` with `Scope: user` and
`Status: √ enabled`.

## Step 4. Start Claude Code in the working folder

Terminal: `cd C:\i18n-work; claude`. Desktop app: open a local Code session on that folder. The first start installs
the plugin's Python packages and its Chromium (about 350 MB, a few minutes): wait until it is done (`/mcp` shows
`plugin:certinia-i18n-explorer:explorer` as connected).

## Step 5. Set up: `/i18n-setup`

```text
/i18n-setup
```

It asks for your sandbox's My Domain URL (`https://<your-org>.sandbox.my.salesforce.com`) and the two sandbox
usernames the Salesforce admins issued to you: **staff** (enters and submits the timecard) and **manager** (the
staff user's Manager in Salesforce). Then it:

1. writes `config/run.yaml` and a first use case, `usecases/UC-01.md`;
2. installs the Salesforce CLI into the plugin's data folder (a few minutes);
3. asks to add the plugin's tool permission and `MCP_TIMEOUT` to `.claude/settings.local.json`;
4. logs each role in: a browser opens, you log in as that role's user (password and verification code). **Log out
   of Salesforce in the browser before the second role**, or Salesforce reuses the session and you log in as the
   wrong user (the setup says when that happened). A login the machine already has is reused without a browser.

**Check:** the last table, which `/i18n-setup` prints at the end, is all `ok`:

```text
CHECK        STATUS  DETAIL
plugin       ok      0.18.1, data folder ...
...
role staff   ok      <staff user>, en_US:en_CA, own User editable, login link ok, Manager: manager
role manager ok      <manager user>, en_US:en_CA, own User editable, login link ok
use cases    ok      UC-01 (staff)
```

Restart Claude Code if it added settings (they apply from the next session). `/i18n-setup doctor` shows the table
any time and changes nothing.

## Step 6. Edit your use case

Open `usecases\UC-01.md` and change the assignment and the task to yours
([format](../README.md#writing-a-use-case)). `examples/usecase.md` in the plugin is the same text; use cases are yours,
none ship with the plugin.

## Step 7. Run a use case

In the working folder, in Claude Code (check `/mcp`: `plugin:certinia-i18n-explorer:explorer` is connected; a run
started earlier fails with "spawned with zero tools"):

```text
/i18n-explore --usecase UC-01 --lang fr:fr_CA
```

Add `--headed` to watch the browser (do not click in it). The agent runs UC-01 in English, then in
Canadian French, and the run takes about 5 to 10 minutes. It changes the staff user's language during the
run and restores it at the end, and it creates, saves and submits a timecard of the current week and
cleans the week before each pass: see [Safety](../README.md#safety-what-a-run-changes-in-the-sandbox).
Do not use the staff user in a browser meanwhile.

At the end Claude shows a summary and the path of the report, for example
`i18n-explorer-runs\20261208-154805-<org>\report.md`.

## Step 8. Read the report

Open `report.md`. The top table shows the status (`completed`), the passes, and `User's language ...
restored`. Then come the summary by category and severity, one section per finding (the element, the
English and target-language texts, what is wrong, a suggested fix, links to the screenshot and the trajectory),
and coverage. The findings come from an AI model: have someone who reads English and the target language review
each one before acting on it. The files are described in [What you get](../README.md#what-you-get).

To write your own use case, see [Writing a use case](../README.md#writing-a-use-case).

## Update and uninstall

Close every Claude Code session first (on Windows a running session keeps the plugin's files in use). Then, in
any terminal:

```powershell
claude plugin marketplace update certinia-i18n-explorer
claude plugin update certinia-i18n-explorer@certinia-i18n-explorer
```

The second command says `updated from <old> to <new>`, or `already at the latest version`. The first session after
an update prepares the new version (a few seconds, minutes when Chromium changes): wait until `/mcp` shows the
server connected. `/i18n-setup doctor` shows the version in its `plugin` row.

To uninstall, first run `/i18n-setup logout` in Claude Code (it removes the Salesforce logins from this laptop;
revoking them at Salesforce is separate, see the [README](../README.md#security-logins)). Then:

```powershell
claude plugin uninstall certinia-i18n-explorer@certinia-i18n-explorer
claude plugin marketplace remove certinia-i18n-explorer
```

## Troubleshooting

Start with `/i18n-setup doctor`: it checks everything and says what to do. Without Claude Code (a terminal):
`$plugin = "$env:USERPROFILE\.claude\plugins\marketplaces\certinia-i18n-explorer"`, then
`uv run --project $plugin python -m certinia_i18n_explorer.setup --project-dir C:\i18n-work doctor`.

| What you see | What to do |
|---|---|
| `claude` or `uv` is not recognized | Open a new terminal (or restart the desktop app). |
| A role is `not-logged-in`, `re-login` or `wrong-user` | Run `/i18n-setup`. `wrong-user`: you logged in as another user; log out of Salesforce in that browser first. |
| "the sf CLI is not installed" | Run `/i18n-setup`. |
| "no plugin data folder found" or "two plugin data folders found" | Start `claude` in the working folder once. In a terminal, add `--data-dir "<folder>"` (`~/.claude/plugins/data/certinia-i18n-explorer-certinia-i18n-explorer`, or `...-inline` for `--plugin-dir`). |
| A role is `retry` | A network problem; run `/i18n-setup doctor` again. |
| `/i18n-explore` or `/i18n-setup` is unknown | `claude plugin list` must show the plugin as enabled; install it (step 3). If another plugin has the same command, type `/certinia-i18n-explorer:i18n-explore`. |
| `/mcp` shows the plugin's server as failed | Select it and reconnect. Check that `uv --version` works and that `MCP_TIMEOUT` is set (`/i18n-setup` adds it). |
| "spawned with zero tools" | The plugin was still installing. Wait until `/mcp` shows it connected, then run again. |
| The run says the week cannot be cleaned | The message lists the timecards (Ids and statuses). Ask your Salesforce admin or the Test Lead; the cleanup handles Saved, Rejected, Submitted (with a manager role), Approved and Canceled. |
| The report says `User's language ... NOT restored` | Run `/i18n-setup`: it puts the usual language back. The next run with `--lang` refuses to start until then. |
| "Chromium is not installed" | The download failed (network). Restart Claude Code, or run the command the message prints. |

More in the [README](../README.md#troubleshooting).
