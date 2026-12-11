# certinia-i18n-explorer

A Claude Code plugin that sends an AI agent through Certinia PSA in a Salesforce sandbox, first in
English, then in a target language (for example Canadian French), in a real browser, and writes a
report of the localization problems it finds.

The agent follows a **use case**, a short text that says what to do (for example "create a timecard
from an assignment, enter 8 hours Monday to Friday, save, submit"). It does it twice, once per
language, and compares what it sees at the same states. Every finding needs a human review.

## Documentation

| Document | For |
|---|---|
| [Getting started](docs/getting-started.md) | Everyone who runs the tool: install, set up, first run, use cases, the report, security, update, troubleshooting. |
| [Checklist for the Salesforce admins](docs/salesforce-admins.md) | The admins who issue the sandbox users: what each user needs, and what the tool changes in the sandbox. |
| [How it works](docs/how-it-works.md) | The parts: the command, the agent, the server, the two passes, the cleanup. |
| [Findings schema](docs/findings-schema.md) | `findings.json`, for tools that read it. |
| [Releasing](docs/releasing.md) | Maintainers: how a version is published. |

## In short

You need Windows, a Claude Team seat, Claude Code, uv and Git, and two sandbox users of your own (staff and
manager) from the Salesforce admins. Then:

```powershell
claude plugin marketplace add https://github.com/PLATO-Test/certinia-i18n-explorer.git
claude plugin install certinia-i18n-explorer@certinia-i18n-explorer
```

In Claude Code, in your own working folder:

| Command | What it does |
|---|---|
| `/i18n-setup` | Asks for the Salesforce URL and the two users, installs the Salesforce CLI, logs both users in, checks everything. |
| `/i18n-setup doctor` | Checks everything and changes nothing. |
| `/i18n-explore --usecase UC-01 --lang fr:fr_CA` | Runs a use case in English, then in French, and writes `report.md`. |
| `/i18n-setup logout` | Removes the logins from this laptop. |

[Getting started](docs/getting-started.md) has every step, what you should see, and what to do if you don't.

## Limitations

- One role per use case; use cases live in the working folder, none ship with the plugin.
- `/i18n-setup` cannot pin the browser login to a user: Salesforce reuses the browser's session. It catches the
  wrong user after the login.
- Salesforce translates its platform strings; Certinia's own strings are English unless the org adds
  translations (Translation Workbench). Expect many untranslated findings in a fresh org.
- The budget bounds coverage: coverage lists what the agent reached, not what it missed.
- Findings come from an AI model: runs are not deterministic, and findings can be wrong or incomplete.

## Development

```powershell
uv sync                  # creates .venv with the test dependencies
uv run pytest            # tests; none calls the model
claude plugin validate .
```

To try a working copy without installing it, start Claude Code with `claude --plugin-dir <this folder>`.
Versions are listed in [CHANGELOG.md](CHANGELOG.md). Notes for Claude sessions are in [CLAUDE.md](CLAUDE.md).
