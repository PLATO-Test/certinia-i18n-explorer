# Checklist for the Salesforce admins

certinia-i18n-explorer is a test tool: an AI agent works through Certinia PSA Time Entry in a **sandbox**, once in
English and once in another language, and reports localization problems. Each person who runs it needs two sandbox
users from you. The person checks the setup with `/i18n-setup doctor`; a failing row names the setting, and they
send you that line.

## Per person: a staff user and a manager user

Never shared with anyone else who runs the tool: a run deletes the staff user's timecards of the current week and
switches its language, so two people on one user break each other's runs.

| | Staff | Manager |
|---|:-:|:-:|
| Active, with a password and MFA | ✓ | ✓ |
| Certinia PSA licence and the **Time Entry** tab | ✓ | ✓ |
| **API Enabled** | ✓ | ✓ |
| Not API-only: the tool opens Salesforce with a one-time login link (`/services/oauth2/singleaccess`) | ✓ | ✓ |
| The **Salesforce CLI** connected app is not blocked (the login goes through it) | ✓ | ✓ |
| Can **edit its own User record** (a run switches its Language and Locale and puts them back) | ✓ | ✓ |
| Exactly **one PSA resource Contact** with `pse__Salesforce_User__c` = this user | ✓ | only for `manager` use cases |
| Can create, save, submit and delete (Saved, Rejected) its own timecards, and **Adjust** an approved one of the current week | ✓ | only for `manager` use cases |
| The staff user's **Manager** field (User record) is the manager user | ✓ | |
| The staff user's submitted timecards go for approval to the manager user **directly** (one pending approval workitem, not a queue), and the manager can reject them | | ✓ |

Use cases that run as the manager user need more setup; the person's Test Lead says when.

Send the person both usernames, their first passwords and the sandbox's My Domain URL
(`https://<name>.sandbox.my.salesforce.com`). They log in once as each user to set the password and register MFA
before the setup.

## In the org

- **A sandbox.** The tool refuses any other org: its URL must be `https://<name>.sandbox.my.salesforce.com`, and
  Salesforce's answer for the user (the org's domain) must name a sandbox.
- The target languages are **active** (Language Settings), for example French with the locale `fr_CA`. English
  (`en_US`, locale `en_CA`) is the baseline of every run.
- A time period that covers the current week is open for timecards.
- **The data the person's use cases need**, for example an assignment of the staff user with a task. Each person
  writes their own use cases; a use case may name its data in a line `Requires: ...`.

## What a run changes

Only the run user's own data, in the **current week**:

- The agent creates and saves timecards, and submits them when the use case says so. It never approves, rejects
  or recalls, and never opens Setup.
- In a run with a target language (`--lang`), **before each pass the tool empties that week**:

  | Status | Action |
  |---|---|
  | Saved, Rejected | deleted by the run user |
  | Submitted | rejected by the manager user through the REST API, then deleted |
  | Approved | Adjusted to Canceled in Timesheet Entry (it cannot be deleted) |
  | Canceled | left |
  | anything else | the run stops before any change |

  So **Canceled timecards and their approval history accumulate** (one per cleaned Approved timecard, hidden in
  Time Entry), and the last run's timecard stays in the week until the next run. Both are expected.
- In a run with `--lang`, **it switches the run user's Language and Locale** (to `en_US`/`en_CA`, then the target)
  and sets the user's own values back at the end. If that fails, further runs refuse to start until the person
  runs `/i18n-setup`. Setting the values back by hand is safe too.

## Logins

The person logs both users in once with the Salesforce CLI (OAuth); the refresh tokens stay on their laptop. To
cut a laptop off, revoke the Salesforce CLI access of both users (the user's **Settings**, **Advanced User
Details**, **OAuth Connected Apps**). After a sandbox refresh the logins stop working (and users created only in
the sandbox are gone): check this list again; the person runs `/i18n-setup` to log in again.
