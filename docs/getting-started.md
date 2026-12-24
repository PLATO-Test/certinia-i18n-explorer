# Getting started

From a clean Windows laptop to a first report. Each step: what to do, what you should see, what to do if you
don't. Stuck: [Troubleshooting](#troubleshooting).

## Before you start

- A Claude Team seat.
- Your own **staff** and **manager** sandbox users, and the sandbox URL (`https://<name>.sandbox.my.salesforce.com`),
  from the Salesforce admins. The staff user enters and submits the
  timesheet; the manager user is its Manager in Salesforce. Do not share them with anyone else who runs the tool:
  a run deletes the staff user's timecards of the current week and switches its language.
- **A sandbox only.** The tool refuses any other org: the URL must be `https://<name>.sandbox.my.salesforce.com`, and
  Salesforce must name the org's domain as a sandbox's.
- Log in once as each user (sandbox login: `https://test.salesforce.com`): set the password, register MFA, check
  that the Time Entry tab opens, then **log out**. The setup's login has 8 minutes: too short for a first login.
- Admin rights on the laptop.
- The test data your use cases need (for example an assignment of the staff user with a task).

No GitHub account and no API key are needed.

## Step 1. Install Claude Code, uv and Git

In PowerShell:

```powershell
irm https://claude.ai/install.ps1 | iex
winget install --id=astral-sh.uv -e --accept-source-agreements --accept-package-agreements
winget install --id=Git.Git -e --accept-source-agreements --accept-package-agreements
```

Open a **new** PowerShell window, then:

```powershell
claude --version
uv --version
git --version
```

**You should see** three versions, for example `2.1.355 (Claude Code)` (2.1.354 or later;
older: `claude update`), `uv 0.13.13 (...)` (0.9.0 or later),
`git version 2.56.1.windows.1`.

**If not:** `is not recognized`: the window is older than the install; open a new one (or restart the laptop).

Then run `claude` once: choose **Claude account with subscription** (not the Console/API option), log in in the
browser it opens, trust the folder if asked, and type `/exit`.

## Step 2. Create your working folder

Claude Code is started in this folder; your configuration, use cases and reports go there. Not under OneDrive
(Desktop and Documents often are):

```powershell
mkdir C:\i18n-work
```

## Step 3. Install the plugin

```powershell
claude plugin marketplace add https://github.com/PLATO-Test/certinia-i18n-explorer.git
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer
```

**You should see**:

```text
√ Added marketplace: certinia-i18n-explorer (declared in user settings)
√ Installed plugin: certinia-i18n-explorer@certinia-i18n-explorer (scope: user)
```

`claude plugin list` shows the plugin with `Scope: user` and `Status: √ enabled`. It is installed for every
folder.

**If not:** an error about `git`: repeat step 1 in a new window. A GitHub sign-in window: close it and run the
command again (the repository is public).

## Step 4. First start

```powershell
cd C:\i18n-work
claude
```

Trust the folder. Type `/mcp` (`Esc` closes it).

**You should see** `plugin:certinia-i18n-explorer:explorer` as **connected**, within seconds.

**The first start takes a few minutes more**: the plugin downloads Python, its packages and Chromium (several hundred MB) in the
background, with little on screen, and your first message waits until it is done.

**If not connected:** still connecting: wait and check again. Failed: select it and reconnect (see
[Troubleshooting](#troubleshooting)).

The Claude desktop app works too, from this step on: a local Code session on `C:\i18n-work`, the same commands.
The install (steps 1 and 3) needs PowerShell.

## Step 5. Set up: `/i18n-setup`

Only after `/mcp` shows the plugin connected:

```text
/i18n-setup
```

It walks you through the rest; answer in the chat:

1. **The sandbox URL, the staff user and the manager user.** It writes `config\run.yaml` and a first use case,
   `usecases\UC-01.md`. A `...sandbox.lightning.force.com` URL is accepted and turned into the My Domain URL; a
   production URL is refused.
2. **The Salesforce CLI** is installed into the plugin's data folder (a few minutes).
3. **Settings:** it asks to add the plugin's tool permission and `MCP_TIMEOUT` to `.claude\settings.local.json`.
   Say yes: without them every step of a run asks for approval, and the first start can time out.
4. **Logins, one user at a time.** A browser opens by itself, and you have 8 minutes: log in as the user Claude names
   (password, verification code), click **Allow** if Salesforce asks, and go back to Claude Code when the browser says
   the login succeeded. If the time runs out, the setup opens the browser once more.
   If Salesforce does not ask for a password, the browser was still logged in, perhaps as the other user: the setup
   then says `wrong-user`. Log out of Salesforce in that browser and tell Claude; it runs the login again.

At the end it shows the check table. **You should see `ok` in every row**:

```text
CHECK         STATUS  DETAIL
plugin        ok      0.18.2, data folder C:\Users\<you>\.claude\plugins\data\certinia-i18n-explorer-certinia-i18n-explorer
folder        ok      C:\i18n-work
uv            ok      uv 0.13.13
environment   ok      packages and Chromium installed for this plugin version
chromium      ok      C:\Users\<you>\.claude\plugins\data\certinia-i18n-explorer-certinia-i18n-explorer\ms-playwright\chromium-1194\chrome-win\chrome.exe
config        ok      https://<name>.sandbox.my.salesforce.com, roles staff, manager
sf cli        ok      version 2.161.16
role staff    ok      <staff user>, en_US:en_CA, own User editable, login link ok, sandbox, Manager: manager
role manager  ok      <manager user>, en_US:en_CA, own User editable, login link ok, sandbox
use cases     ok      UC-01 (staff)
settings      ok      tool permission and MCP_TIMEOUT are set
mcp cache     ok      no entry for the plugin's server
```

**If not:** each row that is not `ok` has a line under `To fix:` below the table, and Claude explains it. `warn`
works but should be fixed, `fail` must be fixed, `skip` was not checked because of an earlier row, `retry` is a
network problem. A fix that says "ask the Salesforce admins" is for them: send them the line.

**Then restart Claude Code** (`/exit`, `claude`) so the settings apply, and check `/mcp` again.

`/i18n-setup` can be run again at any time; it skips what is done. `/i18n-setup doctor` only shows the table.

## Step 6. Write your use case

`usecases\UC-01.md` is an example to adapt:

```markdown
---
role: staff
---
# UC-01 Create a timecard for the current week from an assignment

Open the Time Entry tab. Use Create from Assignments and pick "<your assignment>". Enter 8 hours Monday to
Friday on the <your task> task; delete the empty task row. Save. Then Submit the timecard (the Submit dialog, confirm).
```

Replace `<your assignment>` and `<your task>`, including the `<>`, by names the staff user really has: Time Entry,
**Create from Assignments** lists them.

- `role`: the user who does it, `staff` (the usual case) or `manager`.
- The ID is the file name and starts the heading: `UC-01.md`, `# UC-01 <title>`. Letters, digits, `_`, `-`.
  A run takes it without `.md`: `--usecase UC-01`.
- The body says what to do, in plain words. The tool does it in English, then in the target language.
- Not in the file: the start page (always the Salesforce home page), what to check (always every kind of
  localization problem), the language (given when you start the run).
- The tool submits, and deletes saved rows, only when the use case says so. It never recalls, approves or rejects,
  and never goes to other weeks or to Setup.
- The tool never logs out: a run signs in with the saved `sf` CLI login, without a password or 2FA code, so after a
  logout it could not sign in again. It skips a "log out and log in again" step, goes on in the same session, and the
  report lists the step under **Use case steps not done**, with this explanation below the table.
- A line such as `Requires: ...` notes the data that must exist; it is for people.

More use cases: more files (`UC-02.md`, ...). The `use cases` row of `/i18n-setup doctor` checks them and
says what to change in each file that is wrong.

## Step 7. Run

Do not use the staff user in a browser until the run ends.

```text
/i18n-explore --usecase UC-01 --lang fr:fr_CA
```

**You should see**, in the terminal, two lines above the prompt: the whole run, and what it is doing now. The time ticks all along:

```text
UC-01 · Running for 5:12, a run usually takes 4-10 min
Pass 2 of 2: fr:fr_CA · Filling in a field · Screen 5 of about 12 · Problems: 8
```

The row under the prompt is Claude Code's own; you do not need it. After about 4 to 10 minutes the two lines go away,
and a summary with the report's path follows, for example
`i18n-explorer-runs\20261210-194650-<name>.sandbox.my.salesforce.com\report.md`. The browser is hidden, and Claude
Code asks nothing meanwhile. Keep the window open. After 25 minutes (`--max-minutes`) the agent only reports
what it has found and ends the run, which takes a little longer. No summary after 30 minutes: something is probably wrong.

**If not:** [Troubleshooting](#troubleshooting). A run that stops early keeps what it found; its report says
`incomplete`.

### Options

| Option | Default | Meaning |
|---|---|---|
| `--usecase ID` | | Required. The use case (`usecases/<ID>.md`). It sets the user. |
| `--lang LANGUAGE:LOCALE` | | The target language, as Salesforce language and locale (`fr:fr_CA`, `de:de_DE`); `fr` alone means `fr:fr_CA`. It must be active in the sandbox. Without `--lang`: one pass in the user's own language; the week is not cleaned and the language is not switched. |
| `--headed` | off | Run the browser in headed mode: its window is visible during the run. Do not click or type in it. |
| `--max-tool-calls` | 200 | Max number of tool calls (steps) the agent may make. |
| `--max-screenshots` | 35 | Max number of screenshots the agent may take. |
| `--max-minutes` | 25 | Max exploration time in minutes. |
| `--output-dir` | `i18n-explorer-runs` | Where the run folders go, in the working folder. |
| `--viewport` | `1920x1080` | Browser size. Runs with different sizes are not directly comparable. |

From 90% of a limit the agent is told to wrap up and write what it found. For full coverage, raise that limit.

| Command | Model | Effort | |
|---|---|---|---|
| `/i18n-explore` | `claude-sonnet-5-6` | `medium` | The default. |
| `/i18n-explore-sonnet-high` | `claude-sonnet-5-6` | `high` | A few more minor problems, takes longer. |
| `/i18n-explore-opus-low` | `claude-opus-5-6` | `low` | Uses your plan's limits faster. |
| `/i18n-explore-opus-medium` | `claude-opus-5-6` | `medium` | Uses your plan's limits faster. |

All four take the same options; results depend on the model and effort.

### What a run changes in the sandbox

Timecards of the **current week** only, with the run user's own permissions:

- The agent creates and saves timecards, and submits them when the use case says so.
- The agent deletes the rows the use case tells it to delete, saved ones too, if Salesforce lets the user. On its own
  it deletes only an unsaved row it added that blocks a Save. Without `--lang` the week is not emptied first, so the use
  case can also delete a row that was there before the run.
- With `--lang`, **before each pass the tool empties the user's own week:**

  | Status | Action |
  |---|---|
  | Saved, Rejected | deleted |
  | Submitted | rejected by the manager user, then deleted |
  | Approved | adjusted to Canceled (it cannot be deleted) |
  | Canceled | left; stays in the sandbox for good, hidden in Time Entry |
  | anything else | the run stops before any change and lists the timecards |

  So the last run's timecard stays in the week until the next run, and Canceled timecards add up. Both are expected.
- With `--lang`, **it switches the user's language and locale** (`en_US:en_CA`, then the target) and restores the
  usual ones at the end, also after an error. If the restore fails, the report says `NOT restored`, `doctor` shows
  the user as `language`, and runs with `--lang` refuse to start until `/i18n-setup` puts it back.
- It never opens Setup, never logs out, never leaves the configured org's domains. Tokens and login links never
  reach the run folder.

## Step 8. Read the report

`report.md` in the run folder (named by date and time, under `i18n-explorer-runs\`). It is Markdown with tables;
VS Code's preview (`Ctrl+Shift+V`) shows it with tables and screenshot links
(`winget install --id=Microsoft.VisualStudioCode -e`). It has:

- **A review warning.** Findings come from an AI model: not deterministic, possibly wrong or incomplete. Someone
  who reads both English and the target language reviews each one before anyone acts on it.
- **Run:** `Status` (`completed`; `budget exhausted` when it hit a limit; `incomplete` when it stopped early), the
  two passes, `User's language ... restored`. `completed · told to wrap up near the time limit` is not a timeout: the
  agent finished by itself, but may have left out steps to stay within the limit. Below the table, if there are any:
  the **use case steps not done**, each with the reason (`Status` says that there are some), and the **rows the agent
  deleted**. Both are what the agent reported.
- **Summary:** findings by category (`missing_translation`, `mistranslation`, `terminology`, `plural`,
  `date_format`, ...) and severity.
- **Findings:** per problem, the English and target-language texts, what is wrong, a suggested fix, the screenshot
  and the step it came from.
- **Coverage:** the states compared, the dialogs and messages seen. What the agent reached, not what it missed.

Also in the run folder: `findings.json` (the same findings as data, [schema](findings-schema.md)),
`trajectory.jsonl` (every step), `checkpoints/` (page text per compared state), `screenshots/`.

A sample run (UC-01, French), without its screenshots: [`examples/sample-run/report.md`](../examples/sample-run/report.md).

Expect many `missing_translation` findings in an untranslated sandbox: Salesforce translates its own texts, but
Certinia's stay English until the org adds translations.

## Logins and security

- The two logins are kept by the plugin on this laptop, in
  `C:\Users\<you>\.claude\plugins\data\certinia-i18n-explorer-certinia-i18n-explorer\sf-home`. They work like your
  Salesforce session: **do not copy, zip or sync that folder.** The working folder holds no secrets.
- A login can stop working at any time (Salesforce policy, a sandbox refresh, a revoke). A run then stops and says
  to run `/i18n-setup`, which logs in again only the users that need it. Changes the run made before it stopped
  stay (the next run cleans the week). `/i18n-setup doctor` before a series of runs shows it early.
- Before you hand the laptop on or uninstall: `/i18n-setup logout`. It removes both logins from this laptop but
  **does not revoke them at Salesforce**. To revoke (a lost laptop): Salesforce, your name, **Settings**,
  **Advanced User Details**, **OAuth Connected Apps**, **Salesforce CLI**, **Revoke**, for each user.

## Update

The plugin does not update itself. The newest version and what changed are
at the top of [CHANGELOG.md](../CHANGELOG.md); yours is in the `plugin` row of `/i18n-setup doctor`.

1. Close every Claude Code session (terminal and desktop app): a running session keeps the plugin's files in use.
2. In PowerShell:

   ```powershell
   claude update
   claude plugin marketplace update certinia-i18n-explorer
   claude plugin update certinia-i18n-explorer@certinia-i18n-explorer
   ```

   **You should see** `√ Updated marketplace: certinia-i18n-explorer`, then `updated from <old> to
   <new>` or `√ certinia-i18n-explorer is already at the latest version (<version>).`
3. Start Claude Code in the working folder and wait until `/mcp` shows the plugin connected. The first start after
   an update takes longer: it prepares the new version. `/i18n-setup doctor` shows the new version in the `plugin` row.

## Uninstall

1. `/i18n-setup logout` in Claude Code.
2. Close every Claude Code session, then:

   ```powershell
   claude plugin uninstall certinia-i18n-explorer@certinia-i18n-explorer
   claude plugin marketplace remove certinia-i18n-explorer
   ```

   **You should see** `√ Uninstalled plugin: ...` and `√ Removed marketplace: ...`.
   The plugin's data folder (with the logins) goes with it. The working folder stays.

## Troubleshooting

**First run `/i18n-setup doctor`.** It changes nothing and says what to fix; its output holds no secrets, so you can
paste it to whoever helps you.

| What you see | What to do |
|---|---|
| `claude`, `uv` or `git` `is not recognized` | Open a new PowerShell window (or restart the desktop app). |
| `/i18n-setup` or `/i18n-explore` is unknown | `claude plugin list` must show the plugin enabled; else step 3. If another plugin has the same command: `/certinia-i18n-explorer:i18n-explore`. |
| Another `/i18n-explore-...` command is unknown | It was removed, or your version is older than the command. Current commands: [Options](#options); changes: [CHANGELOG.md](../CHANGELOG.md); then [Update](#update). |
| `/i18n-setup` cannot find the plugin's Python, or `doctor`: `environment` `fail` | The first start is not finished. Wait until `/mcp` shows the plugin connected; if it never does, restart Claude Code in the working folder. |
| `/mcp`: the plugin failed | Reconnect it. On a slow connection the first start can miss Claude Code's 30 s: `/i18n-setup` sets `MCP_TIMEOUT` (5 minutes), then restart Claude Code. |
| A run stops at once: "the plugin is still preparing" | The first start after an install or update is not finished. Wait a minute, run again. |
| The run stops at once: "spawned with zero tools" | The plugin was not connected yet. Wait for `/mcp` to show it connected, then run again. |
| The run stops at once and `/mcp` never shows the plugin starting; `doctor`: `mcp cache` `fail` | Claude Code marked the plugin as needing a login. `/i18n-setup` (it offers to clear the mark), then restart Claude Code. If it comes back, close every session first. |
| Every step of a run asks for approval; `doctor`: `settings` `warn` | `/i18n-setup`, say yes to the settings, restart Claude Code. |
| `doctor`: `folder` `warn`, "is under OneDrive" | Make a working folder outside OneDrive, start Claude Code there, run `/i18n-setup`. |
| `doctor`: `config` `fail`, or "is not a Salesforce My Domain URL" | `/i18n-setup` and give the URL and both users. Copy the URL from the browser after logging in to the sandbox. |
| "is not a sandbox", "is not a sandbox URL" or "Salesforce says this org is ..., not a sandbox" | The URL or the login is of an org that is not a sandbox; the tool refuses it before any change. `/i18n-setup` with the sandbox's URL (and log in to the sandbox). |
| "config/run.yaml already exists with other values" | Claude shows them; say to replace them if they are wrong (a copy goes to `config\run.yaml.bak`). |
| `doctor`: `sf cli` `fail` | `/i18n-setup` installs it. |
| A user is `not-logged-in` or `re-login` | `/i18n-setup` logs it in. `re-login`: the login stopped working (policy, sandbox refresh, revoke). |
| A user is `wrong-user` | The browser was logged in as someone else. Log out of Salesforce there, then `/i18n-setup`. |
| "no login within 8 minutes" | `/i18n-setup` again, with the password and the verification code ready. |
| "another Salesforce login is open" | Another login is still waiting, perhaps in another Claude Code session, or another program uses port 1717. Finish that login or wait 8 minutes, then `/i18n-setup`. |
| A user is `inactive`, or "cannot edit its own User record", "cannot get a one-time login link", "has no Manager in Salesforce", "the Manager of ... is ..." | A Salesforce setting: send the `doctor` lines to the admins. |
| A user is `retry`, or "no answer from Salesforce (network)" | Network. Check the connection and run `doctor` again. |
| A user is `error` | Send the line to the admins or whoever helps you. |
| A user is `language`, the report says `NOT restored`, or `--lang` is refused because the language was not put back | `/i18n-setup` restores the usual language and locale. |
| `--lang` is refused for another reason | The message says why: not in the tool's list, not active in the sandbox, or English. Pick another, or ask the admins to activate it. |
| The run stops: the week cannot be cleaned (for example "expected one resource Contact", "approval workitems", "not Pending for the Manager") | The message lists the timecards or the setting. Send it to the admins or your Test Lead. |
| The run stops with a login problem | `/i18n-setup`, then run again. |
| The report says `incomplete` | The run stopped early (a Claude usage limit, an interruption). The findings so far are in it. Run again later. |
| The agent reports that something of the use case is not there | The data is missing for this user (assignment, task). Check the use case and the data. |
| "Chromium is not installed" | Its download failed. Run `/i18n-setup`: it installs Chromium. |
| After an update, Claude Code starts without the plugin | Another session kept its files in use. Close every session and start again. |
| "no plugin data folder found" / "two plugin data folders found" (PowerShell only, below) | Start Claude Code with the plugin once, or add `--data-dir "$env:USERPROFILE\.claude\plugins\data\certinia-i18n-explorer-certinia-i18n-explorer"`. |
| The report shows "used: not observed" for the model | Harmless: the run could not read which model was used. |

### `/i18n-setup` from PowerShell

When Claude Code does not start, the same commands run from PowerShell, in the working folder:

```powershell
cd C:\i18n-work
$plugin = "$env:USERPROFILE\.claude\plugins\marketplaces\certinia-i18n-explorer"
uv run --project $plugin python -m certinia_i18n_explorer.setup doctor
```

Other commands: `config`, `install`, `settings`, `login --role staff`, `language --role staff`,
`clear-auth-cache`, `logout` (`setup --help` lists them). The output never contains a token or a login link.
