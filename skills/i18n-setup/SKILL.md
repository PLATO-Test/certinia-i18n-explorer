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
  1. Run `SETUP doctor`. If a role row is `skip`, `not-logged-in`, `re-login` or `wrong-user`, say now that a login in
     the browser follows for each such user, one after the other, with the password and a verification code.
  2. If the arguments give `--instance-url`, `--staff` and `--manager`, or the `config` row is not ok (then ask the
     person for the Salesforce URL, the staff user and the manager user: the Salesforce admins issue them), run
     `SETUP config --instance-url ... --staff ... --manager ...`. If it says the file has other values, show them
     and ask before adding `--replace`. After a change run `SETUP doctor` again.
  3. If the `sf cli` row is not ok, run `SETUP install` (timeout 600000 ms; tell the person it takes a few minutes),
     then `SETUP doctor` again: the role rows appear only now.
  4. For each other row whose fix starts with `setup`, in the table's order, run that command:
     - `settings`, `clear-auth-cache`: ask first (they change Claude Code's files).
     - `login --role R`: one role at a time, without asking. Say in one or two sentences that a browser opens now, as
       which username (in the row's fix) to log in, that there are 8 minutes, and that the verification code will be
       needed; run it in the same turn (timeout 600000 ms). If the tool moves it to the background, wait for it: do
       not start another. On `no login within` say so and start it once more; the second time, stop and say to type
       `/i18n-setup` when they have the password and the code. `wrong-user`: the browser was still logged in as
       someone else; ask them to log out of Salesforce there and to say when that is done, then run it again.
     - `language --role R`: run it.
     - `install-chromium`: run it (timeout 600000 ms; tell the person it takes a few minutes).
  5. Run `SETUP doctor` again. All ok: say the tool is ready (restart Claude Code if settings changed), and the next
     step: edit `usecases/UC-01.md`, then `/i18n-explore --usecase UC-01 --lang fr:fr_CA`. Rows still not ok:
     explain them; fixes for the Salesforce admins are passed on as they are.
