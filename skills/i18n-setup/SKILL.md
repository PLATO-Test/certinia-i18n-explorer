---
name: i18n-setup
description: Set up certinia-i18n-explorer in this working folder (Salesforce URL and users, sf CLI, logins, settings) and check it. `doctor` only checks; `logout` removes the logins.
argument-hint: [doctor | logout | --instance-url URL --staff USERNAME --manager USERNAME]
disable-model-invocation: true
allowed-tools: Bash("${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -P -m certinia_i18n_explorer.setup *)
---
SETUP means this command, run with the Bash tool (with the PowerShell tool, put `& ` in front):
`"${CLAUDE_PLUGIN_DATA}/venv/Scripts/python.exe" -P -m certinia_i18n_explorer.setup --project-dir "${CLAUDE_PROJECT_DIR}" --data-dir "${CLAUDE_PLUGIN_DATA}"`
Run only SETUP commands: never `sf`, never read files under the data folder. Show each command's output as it is,
then say in plain words what it means.

Arguments: $ARGUMENTS

- `doctor`: run `SETUP doctor`, explain the rows that are not ok, stop.
- `logout`: say what it does (removes the logins from this laptop; revoking at Salesforce is separate), ask, then
  run `SETUP logout`.
- Otherwise:
  1. Run `SETUP doctor`.
  2. If the arguments give `--instance-url`, `--staff` and `--manager`, or the `config` row is not ok (then ask the
     person for the Salesforce URL, the staff user and the manager user: the Salesforce admins issue them), run
     `SETUP config --instance-url ... --staff ... --manager ...`. If it says the file has other values, show them
     and ask before adding `--replace`.
  3. If the `config` or `sf cli` row was not ok, run `SETUP install` when needed (timeout 600000 ms; tell the person
     it takes a few minutes), then `SETUP doctor` again: the role rows appear only now.
  4. For each other row whose fix starts with `setup`, in the table's order, run that command:
     - `settings`, `clear-auth-cache`: ask first (they change Claude Code's files).
     - `login --role R`: one role at a time. Before each, tell the person that a browser opens, to log in as the
       username in the table, and that if Salesforce opens without asking for a password it is logged in as someone
       else: log out there first (after the first role this is always so). Timeout 600000 ms. On `wrong-user`, say
       so and offer to run it again.
     - `language --role R`: run it.
     - `install-chromium`: run it (timeout 600000 ms; tell the person it takes a few minutes).
  5. Run `SETUP doctor` again. All ok: say the tool is ready (restart Claude Code if settings changed), and the next
     step: edit `usecases/UC-01.md`, then `/i18n-explore --usecase UC-01 --lang fr:fr_CA`. Rows still not ok:
     explain them; fixes for the Salesforce admins are passed on as they are.
