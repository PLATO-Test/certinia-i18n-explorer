# Getting started

From nothing to a first `report.md`, on Windows, in PowerShell. You need a Claude subscription, access
to the plugin's repository, and two sandbox users of your own (staff and manager) with their passwords: the
Salesforce admins issue them. You create your own working folder in step 2.

## Step 1. Install the tools

```powershell
irm https://claude.ai/install.ps1 | iex
winget install --id=astral-sh.uv -e
winget install --id=Git.Git -e
```

Open a new terminal so it finds the programs, then log in to Claude Code once: run `claude`, log in
with your Claude account, type `/exit`.

Git is needed because Claude Code downloads the plugin from GitHub with it (step 3).

**Check:** `claude --version`, `uv --version` (0.9.0 or later) and `git --version` each print a version.

## Step 2. Create your working folder

The working folder is the folder you start Claude Code in. Nobody hands it out: you create it. It holds your
settings and use cases, and the runs are written there. Create it anywhere, for example `C:\i18n-work`, with two
subfolders, and open it:

```powershell
mkdir C:\i18n-work\config, C:\i18n-work\usecases
cd C:\i18n-work
```

Create `config\run.yaml` (in Notepad, or `notepad config\run.yaml`):

```yaml
instance_url: https://<your-org>.sandbox.my.salesforce.com
roles:
  staff:
    username: <the staff user's name>
  manager:
    username: <the manager user's name>
```

`instance_url` is your sandbox's My Domain URL (it ends in `.my.salesforce.com`, not `lightning.force.com`);
the two usernames are the sandbox users the Salesforce admins issued to you. `staff` enters and submits the
timecard; `manager` is the staff user's People Manager. Each role may also have an `alias` (the sf CLI name of
its login; default `<org>-<role>`).

Create your first use case, `usecases\UC-01.md`: the file name is the id, `role` is a role of `run.yaml`, and
the body says what to do ([format](../README.md#writing-a-use-case)). Use cases are yours; none ship with the plugin.

```markdown
---
role: staff
---
# UC-01 Create a timecard for the current week from an assignment

Open the Time Entry tab. Use Create from Assignments and pick "<your assignment>". Enter 8 hours Monday to
Friday on the <your task> task; delete the empty task row. Save. Then Submit the timecard (the Submit dialog, confirm).
```

## Step 3. Install the plugin

```powershell
claude plugin marketplace add PLATO-Test/certinia-i18n-explorer
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer --scope local
```

Claude Code downloads the plugin itself (you need access to the private GitHub repository; if it asks for
credentials, sign in to GitHub first). `--scope local` enables the plugin in this folder only, for you. Then allow its tools and give its server
time to start while the packages install, in `.claude\settings.local.json` of the working folder:

```json
{ "permissions": { "allow": ["mcp__plugin_certinia-i18n-explorer_explorer"] }, "env": { "MCP_TIMEOUT": "300000" } }
```

(If the file exists, add these two entries to it.)

**Check:** `claude plugin list`, run in the working folder, shows `certinia-i18n-explorer` with
`Status: √ enabled`.

The next commands run the plugin's own scripts from the folder Claude Code downloaded it to. Set a shortcut to
it in each new terminal:

```powershell
$plugin = "$env:USERPROFILE\.claude\plugins\marketplaces\certinia-i18n-explorer"
```

## Step 4. Install the Salesforce CLI and log in as each role (once)

First start `claude` in the working folder once and wait until `/mcp` shows
`plugin:certinia-i18n-explorer:explorer` as connected (this creates the plugin's data folder and installs its
Python packages and Chromium, a few minutes); then `/exit`. Install the CLI (about 2 minutes, 250 MB):

```powershell
uv run --project $plugin python -m certinia_i18n_explorer.sf_cli install
```

**Check:** it ends with `done: ...\sf\<version>`. The CLI and the logins live in the plugin's data folder
(`~/.claude/plugins/data/<plugin id>/`), not in the working folder. Then log in:

```powershell
uv run --project $plugin python -m certinia_i18n_explorer.sf_auth check --fix
```

For each role that is not logged in, the command says which user to use and waits for Enter, then opens a
browser. Log in there as that role's user (password and the second factor). **Log out of Salesforce in that
browser first**, or add `--browser edge` (or `chrome`, `firefox`) to use another one: Salesforce reuses the
browser's session, and you would log in as the wrong user.

**Check:** run `uv run --project $plugin python -m certinia_i18n_explorer.sf_auth check`:

```text
ROLE     ALIAS             STATUS  DETAIL
staff    certinia-staff    ok      <the staff user's name>
manager  certinia-manager  ok      <the manager user's name>
```

Also check your use cases: `uv run --project $plugin python -m certinia_i18n_explorer.usecases check` prints
`ok` and the title of each.

## Step 5. Run a use case

```powershell
claude
```

The first start after an install takes a minute or more: the plugin installs its Python packages and its
browser (about 350 MB). **Type `/mcp` and wait until `plugin:certinia-i18n-explorer:explorer` is connected**;
a run started earlier fails with "spawned with zero tools". Then:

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

## Step 6. Read the report

Open `report.md`. The top table shows the status (`completed`), the passes, and `User's language ...
restored`. Then come the summary by category and severity, one section per finding (the element, the
English and target-language texts, what is wrong, a suggested fix, links to the screenshot and the trajectory),
and coverage. The findings come from an AI model: have someone who reads English and the target language review
each one before acting on it. The files are described in [What you get](../README.md#what-you-get).

To write your own use case, see [Writing a use case](../README.md#writing-a-use-case).

## Update and uninstall

Close every Claude Code session of the working folder first (on Windows a running session keeps the
plugin's files in use). Then, in the working folder:

```powershell
claude plugin marketplace update certinia-i18n-explorer
claude plugin update certinia-i18n-explorer@certinia-i18n-explorer
```

To uninstall:

```powershell
claude plugin uninstall certinia-i18n-explorer@certinia-i18n-explorer --scope local
claude plugin marketplace remove certinia-i18n-explorer
```

## Troubleshooting

| What you see | What to do |
|---|---|
| `claude` or `uv` is not recognized | Open a new terminal. |
| `check` shows `not-logged-in`, `re-login` or `wrong-user` | Run the step 4 `check --fix` command. `wrong-user`: you logged in as another user; log out in that browser and run it again. |
| "the sf CLI is not installed" | Run the step 4 `sf_cli install` command. |
| "no plugin data folder found" or "two plugin data folders found" | Start `claude` in the working folder once, or add `--data-dir "<folder>"` to the `sf_cli` and `sf_auth` commands (`~/.claude/plugins/data/certinia-i18n-explorer-certinia-i18n-explorer`, or `...-inline` for `--plugin-dir`). |
| `check` shows `retry` | A network problem; run it again. |
| `/i18n-explore` is unknown | Start `claude` in the working folder: the plugin is enabled there only. |
| `/mcp` shows the plugin's server as failed | Select it and reconnect. Check `uv --version` works in this terminal and that `MCP_TIMEOUT` is set (step 3). |
| "spawned with zero tools" | The plugin was still installing. Wait until `/mcp` shows it connected, then run again. |
| The run says the week cannot be cleaned | The message lists the timecards (Ids and statuses). Ask your Salesforce admin or the Test Lead; the cleanup handles Saved, Rejected, Submitted (with a manager role), Approved and Canceled. |
| The report says `User's language ... NOT restored` | Set the staff user's language and locale back by hand (Personal settings). The next run with `--lang` refuses to start until then. |
| "Chromium is not installed" | The download failed (network). Restart Claude Code, or run the command the message prints. |

More in the [README](../README.md#troubleshooting).
