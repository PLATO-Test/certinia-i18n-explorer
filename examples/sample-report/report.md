# i18n-explorer report: http://localhost:5002

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and Canadian French must review each one before acting on it.

## Run

| | |
|---|---|
| Target | <http://localhost:5002> |
| Status | completed |
| Started | 2026-10-08 16:41:25 -0400 |
| Finished | 2026-10-08 16:43:13 -0400 |
| Duration | 1 min 47 s |
| Budget used | 78/120 tool calls · 3/20 screenshots · 1.9/25 min |
| Preset | default |
| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (20 responses) |
| Effort | configured: high · used: high (20 responses) · at the agent's stop: high |
| Agent | i18n-explorer:explorer |
| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headless · 1920×1080 |
| Plugin version | 0.5.0 |
| Findings | 19 |
| Run ID | 20261008-164125-localhost-5002 |

**Agent's summary:** Covered landing, apply form (empty/invalid/valid), confirmation page, dashboard, calculator (incl. modal, recalculation), 404, in fr and en. Reported 19 findings: English footer, tu register, anglicisms (appliquer, balance), untranslated fullname error, {montant} placeholder, MM/DD dates, USD-style payment, /en/calculator link on fr dashboard, "Payer maintenant" vs "Pay later", "Proche", "accusation", omitted credit-approval condition, wrong banner and promo images, zero plural, English 404. Sign-in and statement links are "#" stubs and were not explored.

## Summary

| Category | High | Medium | Low | Total |
|---|---:|---:|---:|---:|
| mistranslation | 1 | 2 | 1 | 4 |
| hardcoded_text | 0 | 1 | 1 | 2 |
| image_text | 1 | 1 | 0 | 2 |
| terminology | 0 | 2 | 0 | 2 |
| date_format | 0 | 1 | 0 | 1 |
| locale_navigation | 1 | 0 | 0 | 1 |
| missing_translation | 0 | 1 | 0 | 1 |
| number_currency_format | 0 | 1 | 0 | 1 |
| omission | 1 | 0 | 0 | 1 |
| placeholder | 1 | 0 | 0 | 1 |
| plural | 0 | 0 | 1 | 1 |
| register | 0 | 1 | 0 | 1 |
| untranslated_validation | 0 | 1 | 0 | 1 |
| **Total** | **5** | **11** | **3** | **19** |

## Findings

### F001 · hardcoded_text · medium

Footer is English on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `site-footer`
- **EN text:** `© 2026 Northstar Bank. All rights reserved.`
- **FR text:** `© 2026 Northstar Bank. All rights reserved.`
- **Suggested fix:** `© 2026 Banque Northstar. Tous droits réservés.`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F002 · register · medium

Uses informal tu while the rest of the page (title "vous ressemble") uses vous.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-hero-subtitle`
- **EN text:** `Discover your financing options`
- **FR text:** `Découvre tes options de financement`
- **Suggested fix:** `Découvrez vos options de financement`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F003 · terminology · medium

"Appliquer pour" is an anglicism calque of "apply for".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-cta-apply`
- **EN text:** `Apply for a loan`
- **FR text:** `Appliquer pour un prêt`
- **Suggested fix:** `Faire une demande de prêt`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F004 · image_text · medium

The French page shows the English banner image with English text embedded.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-banner-image`
- **EN text:** `banner-en.png`
- **FR text:** `banner-en.png: "Financing that fits your plans / Competitive rates. Clear terms. No surprises."`
- **Suggested fix:** `Serve a French banner image (e.g. banner-fr.png)`
- **Evidence:** [screenshots/009.png](screenshots/009.png), [trajectory.jsonl, entry 9](trajectory.jsonl)

### F005 · untranslated_validation · medium

Empty full name error is English on the French form; other fields show French.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-error-fullname`
- **EN text:** `This field is required.`
- **FR text:** `This field is required.`
- **Suggested fix:** `Ce champ est obligatoire.`
- **Evidence:** [trajectory.jsonl, entry 21](trajectory.jsonl)

### F006 · placeholder · high

The template variable {montant} is shown literally instead of the amount.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/application/AP-100482>
- **EN URL:** <http://localhost:5002/en/application/AP-100482>
- **Element:** `summary-confirmation-message`
- **EN text:** `Thank you. Your application for $12,500.00 has been received.`
- **FR text:** `Merci. Votre demande pour {montant} a été reçue.`
- **Suggested fix:** `Merci. Votre demande pour 12 500,00 $ a été reçue.`
- **Evidence:** [trajectory.jsonl, entry 40](trajectory.jsonl)

### F007 · terminology · medium

"Balance" is an anglicism for the banking term "solde".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-balance-label`
- **EN text:** `Account balance`
- **FR text:** `Balance du compte`
- **Suggested fix:** `Solde du compte`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F008 · plural · low

In French, zero takes the singular; the page uses the English plural rule.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-active-loans-count`
- **EN text:** `0 active loans`
- **FR text:** `0 prêts actifs`
- **Suggested fix:** `0 prêt actif`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F009 · missing_translation · medium

Section heading left in English on the French dashboard.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-recent-transactions-heading`
- **EN text:** `Recent transactions`
- **FR text:** `Recent transactions`
- **Suggested fix:** `Opérations récentes`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F010 · date_format · medium

Transaction dates use US MM/DD/YYYY order, not fr-CA convention (ambiguous and wrong); applies to all rows.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-txn-date-0`
- **EN text:** `2026-09-15`
- **FR text:** `09/15/2026`
- **Suggested fix:** `2026-09-15 (or 15 septembre 2026)`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F011 · locale_navigation · high

"Estimer un nouveau prêt" link on the French dashboard goes to the English calculator.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-estimate-loan-link`
- **EN text:** `/en/calculator`
- **FR text:** `/en/calculator`
- **Suggested fix:** `/fr/calculator`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F012 · mistranslation · low

A bank "statement" is a "relevé"; "déclaration" suggests a tax/formal declaration.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-statement-link`
- **EN text:** `Monthly statement`
- **FR text:** `Déclaration mensuelle`
- **Suggested fix:** `Relevé mensuel`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F013 · image_text · high

French promo image states a fixed rate of 4.9%, contradicting the English image, the alt text and the 5.2% variable rate shown on the page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-promo-image`
- **EN text:** `promo-a.png shows "Variable rate: 5.2%"`
- **FR text:** `promo-c.png shows "Taux fixe : 4,9 %" (alt: "Taux variable : 5,2 %")`
- **Suggested fix:** `French promo image should read "Taux variable : 5,2 %", matching the alt text and the rate used.`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F014 · mistranslation · medium

Modal close button translated as "Proche" (near) instead of "Fermer".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator#calc-modal>
- **EN URL:** <http://localhost:5002/en/calculator#calc-modal>
- **Element:** `button "Proche"`
- **EN text:** `Close`
- **FR text:** `Proche`
- **Suggested fix:** `Fermer`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F015 · mistranslation · high

"Pay later" is translated as its opposite, "Pay now", contradicting the help text about deferring the first payment.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-paylater-label`
- **EN text:** `Pay later`
- **FR text:** `Payer maintenant`
- **Suggested fix:** `Payer plus tard`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F016 · mistranslation · medium

"charges" (fees) mistranslated as "accusation" (legal accusation).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-early-repayment-note`
- **EN text:** `No charges apply for early repayment.`
- **FR text:** `Aucune accusation pour un remboursement anticipé.`
- **Suggested fix:** `Aucuns frais en cas de remboursement anticipé.`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F017 · omission · high

French drops the "subject to credit approval" condition.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-rate-note`
- **EN text:** `Variable rate of 5.2%, subject to credit approval.`
- **FR text:** `Taux variable de 5,2 %.`
- **Suggested fix:** `Taux variable de 5,2 %, sous réserve de l'approbation du crédit.`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F018 · number_currency_format · medium

Estimated payment uses English currency format on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-payment-value`
- **EN text:** `$450.91`
- **FR text:** `$450.91`
- **Suggested fix:** `450,91 $`
- **Evidence:** [screenshots/061.png](screenshots/061.png), [trajectory.jsonl, entry 61](trajectory.jsonl)

### F019 · hardcoded_text · low

The 404 page under /fr/ is the default English server error page, unbranded, with no navigation or lang attribute.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/nonexistent>
- **EN URL:** —
- **Element:** `heading "Not Found"`
- **EN text:** —
- **FR text:** `Not Found / The requested URL was not found on the server. If you entered the URL manually please check your spelling and try again.`
- **Suggested fix:** `Localized 404 page: "Page introuvable"`
- **Evidence:** [trajectory.jsonl, entry 74](trajectory.jsonl)

## Coverage

Taken from the trajectory: the pages and states the agent reached, by the page's declared language. There is no site map, so pages the agent did not reach are not listed.

### French

4 pages · 0 dialogs opened · 4 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/fr/` | — | — |
| `/fr/apply` | — | `form #1`: empty, partial, filled |
| `/fr/dashboard` | — | — |
| `/fr/calculator` | — | `form #1`: filled |

### English

8 pages · 0 dialogs opened · 2 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/en/` | — | — |
| `/en/apply` | — | `form #1`: empty, partial |
| `/fr/application/AP-100482` | — | — |
| `/en/application/AP-100482` | — | — |
| `/en/dashboard` | — | — |
| `/en/calculator` | — | — |
| `/fr/nonexistent` | — | — |
| `/fr/application/AP-999` | — | — |
