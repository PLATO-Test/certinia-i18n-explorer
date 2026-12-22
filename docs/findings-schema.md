# Findings schema

`findings.json` in every run folder follows the JSON Schema
[`server/certinia_i18n_explorer/schema/findings.schema.json`](../server/certinia_i18n_explorer/schema/findings.schema.json)
(draft 2020-12, `$id` `urn:i18n-explorer:findings:4.3.0`).

**Current version: 4.3.0.** The version is in `run.schema_version`. It follows semantic
versioning: a new optional field is a minor version; a removed, renamed or retyped field,
or a new required one, is a major version; a change of descriptions only is a patch. Changes are listed in the [changelog](../CHANGELOG.md).

| Version | Plugin | Change |
|---|---|---|
| 4.3.0 | 0.22.0 | `run.preset` accepts one more value: `sonnet-high`. `quick` stays in the list, but runs no longer write it. Since 0.22.0 `default` runs at effort `medium` (before: `high`); `effort_configured` tells which. |
| 4.2.0 | 0.20.0 | New optional `run.budget_used.wrap_up`: when the agent was told to wrap up near a limit. `budget_used.minutes` and `exhausted` no longer change after `finish`. Existing fields are unchanged. |
| 4.1.0 | 0.19.0 | New optional `run` fields `skipped_steps` (the use case steps the agent did not do, with the reason) and `deleted_rows` (the rows it deleted). Existing fields are unchanged. |
| 4.0.0 | 0.15.0 | Removed `target_url` and `en_url` from a finding: Timesheet Entry is a single-page app, so the page URL did not say where a finding is. A finding is located by `pass`, `checkpoint`, `evidence` (screenshot and trajectory step) and `element`. A document with either field does not validate against 4.0.0. `run.base_url` stays. |
| 3.1.1 | 0.12.0 | Descriptions only: the base-URL mode for a public site is gone, so `typed_origin` is always the org's My Domain and `effective_origin` its Lightning app. Documents are unchanged. |
| 3.1.0 | 0.11.0 | New optional `run.passes[].browser_locale`: the browser context's locale in that pass (`en-US`, `fr-CA`); its `Accept-Language` header carries the same value. |
| 3.0.0 | 0.10.0 | Findings for any target language. Renamed: `fr_url` → `target_url`, `fr_text` → `target_text`; `locale` value `fr` → `target` (`en` unchanged). New optional `run.target` (`language`, `locale`, `name`) records which language "target" is. The `en_*` fields stay the baseline. To read a 2.x file: `fr_*` are `target_*` and `locale` `fr` is `target`. |
| 2.2.0 | 0.8.0 | The cleanup before a pass handles every status: new optional `passes[]` fields `rejected_timecards`, `adjusted_timecards`, `canceled_timecards`. `deleted_timecards` now lists every timecard deleted (Saved, Rejected, and the Submitted ones after their Reject), not only the Saved ones. Existing fields are unchanged. |
| 2.1.0 | 0.7.0 | New optional finding field `checkpoint_pass` (set by the server). `checkpoint` of a finding about the English version (`locale` `en`) is a checkpoint of pass 1, also when the finding is reported in pass 2. Existing fields are unchanged. |
| 2.0.0 | 0.5.0 | `run.charter` is renamed `run.usecase` (charters are now use cases, `--usecase`). A document with `run.charter` does not validate against 2.0.0. Other fields are unchanged. |
| 1.6.0 | 0.4.0 | A run with a charter (`--charter`): new optional `run` field `charter`. Existing fields are unchanged. |
| 1.5.0 | 0.3.0 | A run with two passes (`--lang`): new optional `run` fields `language_original`, `language_restored`, `passes`; new optional finding fields `pass`, `pass_lang` (set by the server) and `checkpoint` (given by the agent). Existing fields are unchanged. |
| 1.4.0 | 0.6.0 | `run.preset` accepts two more values: `opus-low`, `opus-medium`. Existing documents stay valid. |
| 1.3.0 | 0.5.2 | New optional `run` fields: `typed_origin`, `effective_origin`. Existing fields are unchanged. |
| 1.2.0 | 0.5.0 | New optional `run` field: `browser`. Existing fields are unchanged. |
| 1.1.0 | 0.3.0 | New optional `run` fields: `preset`, `effort_configured`, `observed`. Existing fields are unchanged. |
| 1.0.0 | 0.1.0 | First version. |

## Document

```json
{ "run": { ... }, "findings": [ { ... }, ... ] }
```

## `run`

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `"4.3.0"` | Version of this schema. |
| `run_id` | string | Also the run folder's name: `<YYYYMMDD-HHMMSS>-<host>[-<port>]`, local time. |
| `plugin_version` | string | Version of the plugin that produced the run. |
| `preset` | `default`, `sonnet-high`, `quick`, `opus-low` or `opus-medium` | Since 1.1.0; `opus-low` and `opus-medium` since 1.4.0, `sonnet-high` since 4.3.0. The preset the run was started with: `default` (`/i18n-explore`), `sonnet-high` (`/i18n-explore-sonnet-high`), `opus-low` (`/i18n-explore-opus-low`) or `opus-medium` (`/i18n-explore-opus-medium`). `quick` (`/i18n-explore-quick`) only in runs of 0.21.0 and earlier. |
| `model_configured` | string | The model set in the explorer agent's configuration. |
| `effort_configured` | enum | Since 1.1.0. The effort level set in the explorer agent's configuration: `low`, `medium`, `high`, `xhigh` or `max`. |
| `base_url` | string | The URL the run started from: the org's instance URL plus the home page path. |
| `typed_origin` | string | Since 1.3.0. Optional in the schema; the server always writes it. The base URL's origin, `scheme://host[:port]`: the org's My Domain (`my.salesforce.com`). |
| `effective_origin` | string | Since 1.3.0. Optional in the schema; the server always writes it. The origin of the Lightning app the run works in (`lightning.force.com`, where the `my.salesforce.com` login lands). `report.md` shows it, and the typed origin when they differ. |
| `started_at` | date-time | When `start_run` was called, with the UTC offset. |
| `finished_at` | date-time or null | When `finish` was called; null if it was not called (yet). |
| `duration_s` | number | Seconds from start to finish, or to the last write. |
| `status` | enum | `completed`: `finish` was called within the budget, also when the agent was told to wrap up near a limit (`budget_used.wrap_up`). `budget_exhausted`: a limit was reached before `finish`. `incomplete`: `finish` was not called; the run is in progress, or the agent stopped early. |
| `limits` | object | `max_tool_calls`, `max_screenshots`, `max_minutes`. |
| `budget_used` | object | `tool_calls`, `screenshots`, `minutes` (up to `finish`), and `exhausted`: the first limit that reached 100% before `finish` (`tool_calls`, `screenshots`, `time`) or null. Calls refused after the limit are counted too. Since 4.2.0 `wrap_up`: the first message that told the agent to wrap up, sent from 90% of a limit: `limit` (as in `exhausted`), and the `tool_call` and `minutes` it came with; null if none was sent. |
| `finish_summary` | string or null | The agent's own summary of what it covered. |
| `skipped_steps` | object[] | Since 4.1.0. The steps of the use case the agent did not do, or did only in part, as it reported them to `finish`: `passes` (`[1]`, `[2]` or `[1, 2]`; `[1]` in a run with one pass), `step` (as the use case writes it) and `reason`. Empty: none. Absent: `finish` was not called or gave no valid list. |
| `deleted_rows` | object[] | Since 4.1.0. The timesheet rows the agent deleted, as it reported them to `finish`: `passes`, `row` (the row's text) and `saved` (whether it had been saved). Empty or absent as above. The timecards the cleanup deleted are in `passes[].deleted_timecards`. |
| `observed` | object or null | Since 1.1.0. What the agent actually ran on; see [below](#runobserved). Null until the agent stops, and when nothing was recorded. |
| `browser` | object or null | Since 1.2.0. The browser the run used; see [below](#runbrowser). The server writes the run's files only once the browser has started, so it is always set; the schema allows null. |
| `target` | object | Since 3.0.0. A run with two passes: the target language, so a reader knows what `target` means in the findings: `language` (the User language key, `de`), `locale` (`de_DE`) and `name` (English name from `languages.yaml`: `German`; the key itself if the file has none). `report.md` takes the language name and the `DE` label of its fields from it. Absent in a run without passes; the report then says "the target language" and `TARGET`. |
| `language_original` | string or null | Since 1.5.0. A run with two passes (`--lang`): the user's own language and locale before the run, `<LanguageLocaleKey>:<LocaleSidKey>`. |
| `language_restored` | boolean or null | Since 1.5.0. True once they are back; false if restoring failed and the user must set them back by hand; null while the run is in progress. |
| `passes` | object[] | Since 1.5.0. The passes started so far: `pass` (1, 2), `pass_lang` (`<LanguageLocaleKey>:<LocaleSidKey>`), `deleted_timecards` (Ids of every timecard deleted before the pass: the Saved and Rejected ones, and the Submitted ones after their Reject), since 2.2.0 `rejected_timecards` (the Submitted ones the approver rejected; also in `deleted_timecards`), `adjusted_timecards` (the Approved ones adjusted to Canceled) and `canceled_timecards` (the Canceled ones found and left), and `checkpoints` (names), since 3.1.0 `browser_locale` (the browser's locale in the pass, e.g. `fr-CA`). |
| `usecase` | object | Since 2.0.0 (1.6.0: `charter`). A run started with `--usecase`: `id` and `title` of the use case it followed (`usecases/<id>.md` in the working folder). Optional in the schema; runs write it always since plugin 0.23.0. |

### `run.observed`

The server cannot see the model it is serving. When the explorer agent stops, the plugin's
`SubagentStop` hook (`hooks/hooks.json`) calls the server's `record_agent` tool, which
rewrites `findings.json` and `report.md`. `agent_type` and `effort_at_stop` come from the
hook input, which Claude Code documents. `models` and `effort_levels` are counted from
the agent's own transcript, whose format is internal to Claude Code and can change
between versions. A value that cannot be read is null. The transcript may not yet hold
the agent's last response when the hook runs, so the counts can be one short.

| Field | Type | Meaning |
|---|---|---|
| `source` | `"subagent_stop_hook"` | How the values were recorded. |
| `recorded_at` | date-time | When they were recorded. |
| `agent_type` | string or null | The agent that ran: `certinia-i18n-explorer:explorer` (default), `certinia-i18n-explorer:explorer-sonnet-high` (sonnet-high), `certinia-i18n-explorer:explorer-quick` (quick, up to 0.21.0), `certinia-i18n-explorer:explorer-opus-low` (opus-low) or `certinia-i18n-explorer:explorer-opus-medium` (opus-medium). |
| `models` | object or null | API responses per model, from the transcript, for example `{"claude-sonnet-5-6": 22}`. More than one model means Claude Code switched models during the run, for example after a safety fallback. |
| `effort_levels` | object or null | API responses per effort level, from the transcript, for example `{"high": 22}`. |
| `effort_at_stop` | enum or null | The agent's effort level when it stopped, from the hook input. |

A document of version 1.0.0 has none of these fields.

### `run.browser`

Both modes launch the same full Chromium build, so a headed and a headless run of the same
site can be compared. `version` and `playwright_version` are read from the running browser
and the installed Playwright package.

| Field | Type | Meaning |
|---|---|---|
| `name` | `"chromium"` | The browser. |
| `version` | string | The browser build's version, for example `141.0.7390.37`. |
| `playwright_version` | string | The version of Playwright that drove the browser, for example `1.56.0`. |
| `mode` | enum | `headless`, or `headed` when the run was started with `--headed`. |
| `viewport` | object | `width` and `height` in CSS pixels: `1920` and `1080`, or the size given with `--viewport`. |

A document of version 1.1.0 or earlier has no `browser` field.

## `findings[]`

The agent reports every field except `id` and `evidence`, which the server adds.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `F001`, `F002`, … in reporting order. |
| `category` | enum | See [categories](#categories). |
| `severity` | enum | `high`: a user of the target language would understand something materially different, or could not complete a task. `medium`: clearly wrong or untranslated. `low`: minor or cosmetic. |
| `locale` | `target` or `en` | The version in which the problem appears: `target` the target-language pass (`run.target`; the `target_*` fields hold that version), `en` the English pass. Before 3.0.0 `target` was `fr`. |
| `element` | string or null | The element's `data-testid` (Salesforce has none: normally its role and accessible name, `button "Enregistrer"`). A value with exactly one testid written as `[testid=X]`, `testid=X` or `<role> [testid=X]` is recorded as `X`; `trajectory.jsonl` keeps the value as reported. |
| `target_text` | string or null | The exact text, value, attribute or image file name in the target-language pass. Required when `locale` is `target`. |
| `en_text` | string or null | The same in the English pass. Required when `locale` is `en`. |
| `suggested_fix` | string or null | What it should be: corrected text or format. |
| `description` | string | What is wrong, in English. |
| `evidence` | string[] | Paths relative to the run folder: the latest screenshot of the pass, if any, then the reporting call's trajectory entry, as `trajectory.jsonl#seq=N` (the line whose `seq` is N). With a checkpoint: the checkpoint's screenshot and its trajectory entry. In a run with two passes, from the pass of the version the finding is about (`locale` `en`: pass 1). |
| `pass` | integer | Since 1.5.0, only in a run with two passes. Set by the server: the pass the finding was reported in. |
| `pass_lang` | string | Since 1.5.0. Set by the server: `<LanguageLocaleKey>:<LocaleSidKey>` of that pass. |
| `checkpoint` | string or null | Since 1.5.0. Given by the agent: the checkpoint the finding was made at. Since 2.1.0 a checkpoint of `checkpoint_pass`. |
| `checkpoint_pass` | integer or null | Since 2.1.0, only in a run with two passes. Set by the server: the pass of `checkpoint` (null without one). A finding about the English version (`locale` `en`) names a checkpoint of pass 1, the English pass, even when reported in pass 2; any other finding one of the pass it was reported in. |

A report that does not validate is not recorded. The agent receives every field-level
error in one message and reports again.

## Categories

The meanings are written for French, the language the tool was calibrated on; for another target language read "French" (and "Canadian French", "Quebec French") as that language and its locale.

| Category | Meaning |
|---|---|
| `missing_translation` | Text left in English, or identical in both versions, where a French translation is expected. |
| `hardcoded_text` | English text built into a French page rather than translated, including attributes and assembled messages. |
| `placeholder` | A template variable, key or formatting token shown instead of a value, or a value in the wrong place. |
| `number_currency_format` | Numbers, amounts or currencies not in Canadian French format. |
| `date_format` | Dates or times not in Canadian French format. |
| `plural` | A singular or plural form that does not agree with the number shown. |
| `truncation` | Text cut off, overflowing or overlapping, typically because the French is longer. |
| `untranslated_validation` | Validation or error messages in English, or not matching the English message. |
| `lang_attribute` | The declared document language or the language alternates do not match the page. |
| `locale_navigation` | A link, redirect, form submission or language switch that lands in the other language, or loses the page or state. |
| `image_text` | An image with text in the wrong language, or wrong or untranslated alternative text. |
| `mistranslation` | The French says something different from the English, or uses a wrong word in context. |
| `omission` | The French drops information present in the English. |
| `terminology` | Quebec French usage problems, anglicisms, or different terms for the same concept. |
| `register` | Inconsistent register (tu / vous). |
| `other` | Anything else a native fr-CA speaker would consider wrong or unnatural. |
