# Getting started

This guide installs the i18n-explorer plugin on a Windows computer and runs a first check.
The commands are for PowerShell.

## What you need

- Windows 10 or 11 with [Git for Windows](https://git-scm.com/downloads/win). It includes
  Git Credential Manager, used in step 2.
- A Claude plan with Claude Code: Pro, Max, Team or Enterprise. No API key is needed.
- A GitHub account with access to <https://github.com/PLATO-Test/i18n-explorer>. Open the
  link in your browser: if you see the files, you have access; if you see a 404 page, ask the
  repository owner for access.
- A website with English and Canadian French versions that link to each other (language
  switcher or `hreflang`). A test or staging site is fine; pages behind a login are not explored.

## Step 1. Install the tools

Install Claude Code and uv:

```powershell
irm https://claude.ai/install.ps1 | iex
winget install --id=astral-sh.uv -e
```

Open a new terminal, so it finds the new programs, and log in to Claude Code:

```powershell
claude      # log in with your Claude account, then type /exit
```

The browser the plugin drives is installed by the plugin itself, at its first start (step 5).

**Check:** `claude --version` and `uv --version` each print a version (uv 0.9.0 or later).

## Step 2. Get access to the repository

The repository is private. Git needs its own GitHub sign-in to download it: being signed
in to GitHub in your browser is not enough. One command signs Git in and checks the access.
Replace `YOUR-GITHUB-USERNAME` with the GitHub username that has access:

```powershell
git ls-remote https://YOUR-GITHUB-USERNAME@github.com/PLATO-Test/i18n-explorer.git
```

The first time, a GitHub sign-in window opens: sign in as `YOUR-GITHUB-USERNAME` and allow
access. Git remembers it, so you sign in only once.

**Check:** the command prints a few lines that end in `HEAD`, `refs/heads/main` and
`refs/tags/…`. `Repository not found` means Git used an account without access; see
[Troubleshooting](#troubleshooting).

Keep your username in the address, here and in step 4. It makes Git use that account for
this repository even when it also knows another GitHub account, such as a personal one.

## Step 3. Create a working folder

The plugin runs from a folder of its own: it is installed for that folder only (step 4), and
its reports are written into it. Use a new, empty folder, not a code repository: a
`CLAUDE.md` in the folder would be read by the agent.

```powershell
mkdir $HOME\i18n-runs; cd $HOME\i18n-runs
mkdir .claude; Set-Content .claude\settings.local.json '{ "permissions": { "allow": ["mcp__plugin_certinia-i18n-explorer_explorer"] }, "env": { "MCP_TIMEOUT": "300000" } }'
```

The `settings.local.json` line does two things in this folder: it allows the plugin's tools,
so Claude Code does not ask you to approve each browser action, and it gives the plugin's
server 5 minutes instead of 30 seconds to start while its packages install.

## Step 4. Install the plugin in the working folder

In the working folder, with the same address as in step 2:

```powershell
claude plugin marketplace add https://YOUR-GITHUB-USERNAME@github.com/PLATO-Test/i18n-explorer.git
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer --scope local
```

`--scope local` enables the plugin in this folder only, for you. Claude Code sessions in other
folders do not load it: they do not wait for its start-up check, and they do not keep its
files in use when you update it.

**Check:** the commands print

```text
✔ Successfully added marketplace: i18n-explorer (declared in user settings)
✔ Successfully installed plugin: certinia-i18n-explorer@certinia-i18n-explorer (scope: local)
```

and `claude plugin list`, run in the working folder, shows `Status: ✔ enabled` for
`certinia-i18n-explorer@certinia-i18n-explorer` (in other folders it shows `disabled`).

## Step 5. Run a first check

Start Claude Code in the working folder:

```powershell
cd $HOME\i18n-runs
claude
```

The first start after an install or update takes a minute or more before you can type: the
plugin installs its Python packages and its browser (Chromium, about 350 MB on disk) first.
Later starts are fast.

**Before the first run, type `/mcp` and wait until `plugin:certinia-i18n-explorer:explorer` shows
as connected.** A run started before that fails with "spawned with zero tools"; if that
happens, wait for `/mcp` and run the command again.

Then start a run with your site's address:

```text
/i18n-explore https://www.example.ca
```

Add `--headed` to watch the agent in a browser window, for example
`/i18n-explore https://www.example.ca --headed`. Do not use that window during the run.

The agent explores the site in both languages, which takes a few minutes (25 at most),
and then shows a summary with the path to the report:
`i18n-explorer-runs\<date>-<time>-<host>\report.md`.
`/i18n-explore-quick` is faster and finds fewer problems. `/i18n-explore-opus-low` and
`/i18n-explore-opus-medium` run on Claude Opus, which uses a subscription's usage limits
faster and takes longer; see [Presets](../README.md#presets).

The findings come from an AI model and can be wrong. Have someone who reads both English
and Canadian French review each one before acting on it. The report is described in
[Output](../README.md#output); an example is in
[examples/sample-report](../examples/sample-report/report.md).

## Update and uninstall

Close every Claude Code session in the working folder before updating; on Windows a
running session keeps the plugin's files in use. Then, in the working folder:

```powershell
cd $HOME\i18n-runs
claude plugin marketplace update i18n-explorer
claude plugin update certinia-i18n-explorer@certinia-i18n-explorer
```

To uninstall, in the working folder:

```powershell
cd $HOME\i18n-runs
claude plugin uninstall certinia-i18n-explorer@certinia-i18n-explorer --scope local
claude plugin marketplace remove i18n-explorer
```

Without `--scope local`, `uninstall` answers that the plugin "is installed in local scope, not user".

Options (budget, output folder), running without the interactive UI, and more
troubleshooting are in the [README](../README.md).

## Troubleshooting

| What you see | What to do |
|---|---|
| `Repository not found` in step 2 or 4 | Check in the browser that `YOUR-GITHUB-USERNAME` sees the repository, and that the address in the command contains `YOUR-GITHUB-USERNAME@`. Then run the step 2 command again. |
| `Repository not found`, though the browser shows the repository with the same account | Your organization may block the app Git signs in with. Ask an organization owner to approve *Git Credential Manager* in the organization's third-party access settings. |
| No sign-in window in step 2 and `Repository not found` | Git already has a saved sign-in for this username that no longer works. Run `git credential-manager github logout YOUR-GITHUB-USERNAME` and run step 2 again. |
| `Plugin "certinia-i18n-explorer" not found in marketplace` | The first command of step 4 failed. Fix its error and run both commands again. |
| `claude` or `uv` is not recognized | Open a new terminal. |
| `/mcp` shows the plugin's server as failed | Select it in `/mcp` and reconnect. If it fails again, check that `uv --version` works in the terminal you start `claude` from, and that you started Claude Code from the working folder of step 3. |
| The run fails at once with "spawned with zero tools" | The plugin was still installing. Wait until `/mcp` shows it connected, then run again. |
| `/i18n-explore` is unknown | Start Claude Code in the working folder: the plugin is enabled there only. |
| After an update, `/mcp` shows the server as failed | Another Claude Code session in the working folder keeps the plugin's files in use. Close it, then restart Claude Code. |
| The run stops with "Chromium is not installed" | The browser download failed during the first start, for example because of the network. Restart Claude Code: the plugin tries again. Or run the command the message shows. |
