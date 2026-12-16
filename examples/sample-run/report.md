# UC-01 · French (fr:fr_CA)

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and French must review each one before acting on it.

## Run

| | |
|---|---|
| Org | `example--test.sandbox.my.salesforce.com` |
| Use case | UC-01: Create a timecard for the current week from an assignment |
| Status | completed |
| Started | 2026-12-16 11:00:14 -0500 |
| Finished | 2026-12-16 11:06:10 -0500 |
| Duration | 5 min 56 s |
| Budget used | 58/120 tool calls · 0/20 screenshots · 6.05/25 min |
| Pass 1 | `en_US:en_CA` · browser locale `en-US` · 7 checkpoints · 0 timecards deleted before it |
| Pass 2 | `fr:fr_CA` · browser locale `fr-CA` · 7 checkpoints · 1 timecard deleted, 1 of them rejected first before it |
| User's language | `en_US:en_CA` · restored |
| Preset | default |
| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (40 responses) |
| Effort | configured: high · used: high (40 responses) · at the agent's stop: high |
| Agent | certinia-i18n-explorer:explorer |
| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headless · 1920×1080 |
| Plugin version | 0.18.6 |
| Findings | 16 |
| Run ID | 20261216-110014-example--test.sandbox.my.salesforce.com |

**Agent's summary:** UC-01 run completed in both passes (en_US:en_CA, fr:fr_CA): empty week, Create from Assignments dialog, created timecard, fill 8h Mon-Fri on Analysis, delete empty row (delete dialog), Save, Submit dialog and confirm. Seven checkpoints compared. 16 findings reported in fr: untranslated home tabs/welcome/demo link, untranslated column headers (Assignment Start/End Date) and statuses (Saved/Submitted), mistranslations (Heures économisées, Rappel, search placeholder "Tâches", "Mes missions", "Réussi notification"), terminology inconsistencies (timecard as fiche de temps / fiche de présence / cartes de pointage / fiches de pointage; Effacer vs Supprimer; Sauvegarder vs enregistrer; articles vs éléments) and plural ("1 fiches ... seront soumises"). html lang is fr; numbers use comma decimals and day names are French. Not covered: other tabs (Skills & Certifications, Time Off), Filters/Record Details panels, Notes, validation messages, Copy from Previous Weeks, Create from Global Projects.

## Summary

| Category | High | Medium | Low | Total |
|---|---:|---:|---:|---:|
| terminology | 0 | 2 | 5 | 7 |
| missing_translation | 0 | 4 | 0 | 4 |
| mistranslation | 0 | 3 | 1 | 4 |
| plural | 0 | 1 | 0 | 1 |
| **Total** | **0** | **10** | **6** | **16** |

## Findings

### F001 · mistranslation · medium

"Saved" here means hours stored in saved timecards, not hours economized; "économisées" means money/time saved and misleads the user.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-empty`
- **Element:** `text "Heures économisées" in resource summary`
- **EN text:** `Saved Hours`
- **FR text:** `Heures économisées`
- **Suggested fix:** `Heures enregistrées`
- **Evidence:** [screenshots/checkpoint-p2-timecard-empty.png](screenshots/checkpoint-p2-timecard-empty.png), [trajectory.jsonl, entry 24](trajectory.jsonl)

### F002 · missing_translation · medium

The tab labels, demo link and welcome text on the home page stay in English while the rest of the page (and html lang=fr) is French.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-empty`
- **Element:** `tablist: tab "Time Entry", tab "Skills & Certifications", tab "Time Off"; link "New Time Entry Demo"; "Welcome to the ACME Resource page."`
- **EN text:** `Time Entry / Skills & Certifications / Time Off / New Time Entry Demo / Welcome to the ACME Resource page.`
- **FR text:** `Time Entry / Skills & Certifications / Time Off / New Time Entry Demo / Welcome to the ACME Resource page.`
- **Suggested fix:** `Saisie du temps / Compétences et certifications / Congés / Nouvelle démo de saisie du temps / Bienvenue sur la page Ressource ACME.`
- **Evidence:** [screenshots/checkpoint-p2-timecard-empty.png](screenshots/checkpoint-p2-timecard-empty.png), [trajectory.jsonl, entry 24](trajectory.jsonl)

### F003 · terminology · low

"Timecard" is "fiche de temps" elsewhere ("Aucune fiche de temps..."); here it becomes "fiche de présence" (attendance sheet), an inconsistent term.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-empty`
- **Element:** `button "Proposer des fiches de présence"`
- **EN text:** `Suggest Timecards`
- **FR text:** `Proposer des fiches de présence`
- **Suggested fix:** `Proposer des fiches de temps`
- **Evidence:** [screenshots/checkpoint-p2-timecard-empty.png](screenshots/checkpoint-p2-timecard-empty.png), [trajectory.jsonl, entry 24](trajectory.jsonl)

### F004 · mistranslation · medium

Placeholder says "Tasks" (Tâches) instead of "Assignments" (affectations) and is not a natural French phrase.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `assignments-dialog`
- **Element:** `searchbox "Recherche Tâches ..."`
- **EN text:** `Search Assignments...`
- **FR text:** `Recherche Tâches ...`
- **Suggested fix:** `Rechercher des affectations...`
- **Evidence:** [screenshots/checkpoint-p2-assignments-dialog.png](screenshots/checkpoint-p2-assignments-dialog.png), [trajectory.jsonl, entry 30](trajectory.jsonl)

### F005 · terminology · low

"Assignment" is "affectation" everywhere else (dialog title, column "Nom de l'affectation"), but the toolbar heading uses "missions".

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `assignments-dialog`
- **Element:** `heading "Mes missions : 13 décembre - 19 décembre"`
- **EN text:** `My Assignments: December 13 - December 19`
- **FR text:** `Mes missions : 13 décembre - 19 décembre`
- **Suggested fix:** `Mes affectations : 13 décembre - 19 décembre`
- **Evidence:** [screenshots/checkpoint-p2-assignments-dialog.png](screenshots/checkpoint-p2-assignments-dialog.png), [trajectory.jsonl, entry 30](trajectory.jsonl)

### F006 · missing_translation · medium

Two timesheet grid column headers are left in English while the other headers (Statut, Heures totales) are translated.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-created`
- **Element:** `columnheader "Colonne Assignment Start Date. ..." / "Colonne Assignment End Date. ..."`
- **EN text:** `Assignment Start Date / Assignment End Date`
- **FR text:** `Assignment Start Date / Assignment End Date`
- **Suggested fix:** `Date de début de l'affectation / Date de fin de l'affectation`
- **Evidence:** [screenshots/checkpoint-p2-timecard-created.png](screenshots/checkpoint-p2-timecard-created.png), [trajectory.jsonl, entry 35](trajectory.jsonl)

### F007 · mistranslation · medium

"Recall" (withdraw a submitted timecard) is an action; "Rappel" is a noun meaning "reminder", so the button reads as a reminder, not an action.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-created`
- **Element:** `button "Rappel"`
- **EN text:** `Recall`
- **FR text:** `Rappel`
- **Suggested fix:** `Rappeler`
- **Evidence:** [screenshots/checkpoint-p2-timecard-created.png](screenshots/checkpoint-p2-timecard-created.png), [trajectory.jsonl, entry 35](trajectory.jsonl)

### F008 · terminology · medium

"Timecard" is rendered as "cartes de pointage" in the toast, "fiche de temps" in the empty state and "fiches de présence" on the Suggest button: three terms for one concept.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-created`
- **Element:** `toast "Les cartes de pointage ont été ajoutées avec succès."`
- **EN text:** `Timecards added successfully.`
- **FR text:** `Les cartes de pointage ont été ajoutées avec succès.`
- **Suggested fix:** `Les fiches de temps ont été ajoutées avec succès.`
- **Evidence:** [screenshots/checkpoint-p2-timecard-created.png](screenshots/checkpoint-p2-timecard-created.png), [trajectory.jsonl, entry 35](trajectory.jsonl)

### F009 · terminology · low

Item count uses "articles" here but "élément(s)" in the other list counters ("0 élément", "1 élément").

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-created`
- **Element:** `status "3 articles"`
- **EN text:** `3 items`
- **FR text:** `3 articles`
- **Suggested fix:** `3 éléments`
- **Evidence:** [screenshots/checkpoint-p2-timecard-created.png](screenshots/checkpoint-p2-timecard-created.png), [trajectory.jsonl, entry 35](trajectory.jsonl)

### F010 · mistranslation · low

The screen-reader toast label has English word order and an adjective; also the text uses the anglicism "notification toast" ("Appuyez sur Ctrl + F6 pour accéder à la notification toast...").

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-created`
- **Element:** `toast status "Réussi notification."`
- **EN text:** `Success notification.`
- **FR text:** `Réussi notification.`
- **Suggested fix:** `Notification de réussite.`
- **Evidence:** [screenshots/checkpoint-p2-timecard-created.png](screenshots/checkpoint-p2-timecard-created.png), [trajectory.jsonl, entry 35](trajectory.jsonl)

### F011 · terminology · low

Delete button (toolbar and dialog) is "Effacer" (erase/clear) while the dialog heading says "Supprimer les enregistrements"; use "Supprimer" consistently.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `delete-dialog`
- **Element:** `button "Effacer"`
- **EN text:** `Delete`
- **FR text:** `Effacer`
- **Suggested fix:** `Supprimer`
- **Evidence:** [screenshots/checkpoint-p2-delete-dialog.png](screenshots/checkpoint-p2-delete-dialog.png), [trajectory.jsonl, entry 44](trajectory.jsonl)

### F012 · missing_translation · medium

After saving, the Status cell shows the English word "Saved" in the French pass, whereas the unsaved state was translated ("Non sauvegardé"). The English reference at this checkpoint still showed "Unsaved" during loading, but the saved state in French stays English.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-saved`
- **Element:** `gridcell "Saved" (Status column, assignment row)`
- **EN text:** `Unsaved`
- **FR text:** `Saved`
- **Suggested fix:** `Enregistré`
- **Evidence:** [screenshots/checkpoint-p2-timecard-saved.png](screenshots/checkpoint-p2-timecard-saved.png), [trajectory.jsonl, entry 48](trajectory.jsonl)

### F013 · terminology · low

The Save button and "Non sauvegardé" status use "sauvegarder", while the status text ("Modifications non enregistrées") and toast ("enregistrées avec succès") use "enregistrer"; Canadian French favours "enregistrer" and one term should be used.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-saved`
- **Element:** `button "Sauvegarder"`
- **EN text:** `Save`
- **FR text:** `Sauvegarder`
- **Suggested fix:** `Enregistrer`
- **Evidence:** [screenshots/checkpoint-p2-timecard-saved.png](screenshots/checkpoint-p2-timecard-saved.png), [trajectory.jsonl, entry 48](trajectory.jsonl)

### F014 · plural · medium

The count 1 is followed by plural "fiches ... seront soumises"; French needs singular for 1. The English also shows "1 timecards", so the message lacks plural handling.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `submit-dialog`
- **Element:** `dialog "Soumettre les fiches de présence" text`
- **EN text:** `1 timecards will be submitted for approval.`
- **FR text:** `1 fiches de pointage seront soumises pour approbation.`
- **Suggested fix:** `1 fiche de temps sera soumise pour approbation. (use a plural-aware message)`
- **Evidence:** [screenshots/checkpoint-p2-submit-dialog.png](screenshots/checkpoint-p2-submit-dialog.png), [trajectory.jsonl, entry 52](trajectory.jsonl)

### F015 · terminology · medium

The same dialog uses "fiches de présence" in the heading and "fiches de pointage" in the body; across the app "timecard" also appears as "cartes de pointage" and "fiches de temps". One term is needed.

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `submit-dialog`
- **Element:** `heading "Soumettre les fiches de présence" and dialog text`
- **EN text:** `Submit Timecards / 1 timecards will be submitted for approval.`
- **FR text:** `Soumettre les fiches de présence / 1 fiches de pointage seront soumises`
- **Suggested fix:** `Soumettre les fiches de temps / fiche de temps`
- **Evidence:** [screenshots/checkpoint-p2-submit-dialog.png](screenshots/checkpoint-p2-submit-dialog.png), [trajectory.jsonl, entry 52](trajectory.jsonl)

### F016 · missing_translation · medium

The timecard status value stays English after submission, while the "Unsaved" status was translated ("Non sauvegardé"); same problem as "Saved".

- **Appears in:** French version
- **Pass:** 2 (`fr:fr_CA`) · checkpoint `timecard-submitted`
- **Element:** `gridcell "Submitted" (Statut column)`
- **EN text:** `Submitted`
- **FR text:** `Submitted`
- **Suggested fix:** `Soumis`
- **Evidence:** [screenshots/checkpoint-p2-timecard-submitted.png](screenshots/checkpoint-p2-timecard-submitted.png), [trajectory.jsonl, entry 56](trajectory.jsonl)

## Coverage

Taken from the trajectory: what the agent did in each pass. There is no map of the application, so states the agent did not reach are not listed.

### Checkpoints

| Checkpoint | Pass 1 (`en_US:en_CA`) | Pass 2 (`fr:fr_CA`) | Note |
|---|---|---|---|
| `timecard-empty` | ✓ | ✓ |  |
| `assignments-dialog` | ✓ | ✓ |  |
| `timecard-created` | ✓ | ✓ |  |
| `delete-dialog` | ✓ | ✓ |  |
| `timecard-saved` | ✓ | ✓ |  |
| `submit-dialog` | ✓ | ✓ |  |
| `timecard-submitted` | ✓ | ✓ |  |

### Dialogs seen

| # | Pass 1 | Pass 2 |
|--:|---|---|
| 1 | `Create from Assignments` | `Créer à partir d’affectations` |
| 2 | `Delete Records` | `Supprimer les enregistrements` |
| 3 | `Submit Timecards` | `Soumettre les fiches de présence` |

### Toasts

| # | Pass 1 | Pass 2 |
|--:|---|---|
| 1 | success: `Timecards added successfully.` | success: `Les cartes de pointage ont été ajoutées avec succès.` |
| 2 | success: `Records deleted successfully.` | success: `Les enregistrements ont été supprimés avec succès.` |
| 3 | success: `Timecards saved successfully.` | success: `Cartes de pointage enregistrées avec succès.` |
| 4 | success: `Timecards submitted successfully.` | success: `Les cartes de pointage ont été soumises avec succès.` |

### Calls

| Tool | Pass 1 | Pass 2 |
|---|---:|---:|
| `read_page` | 4 |  |
| `click` | 9 | 9 |
| `fill` | 1 | 1 |
| `page_info` | 1 | 1 |
| `checkpoint` | 7 | 7 |
| `next_pass` |  | 1 |
| `report_finding` |  | 16 |
| `finish` |  | 1 |
| **Total** | **22** | **36** |
