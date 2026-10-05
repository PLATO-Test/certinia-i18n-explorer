# i18n-explorer report: http://localhost:5002

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and Canadian French must review each one before acting on it.

## Run

| | |
|---|---|
| Target | <http://localhost:5002> |
| Status | completed |
| Started | 2026-10-05 10:42:17 -0400 |
| Finished | 2026-10-05 10:44:17 -0400 |
| Duration | 2 min 00 s |
| Budget used | 80/120 tool calls · 3/20 screenshots · 2.1/25 min |
| Preset | default |
| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (21 responses) |
| Effort | configured: high · used: high (21 responses) · at the agent's stop: high |
| Agent | i18n-explorer:explorer |
| Plugin version | 0.3.0 |
| Findings | 20 |
| Run ID | 20261005-104217-localhost-5002 |

**Agent's summary:** Covered landing, apply form (empty/invalid/valid), confirmation page, dashboard, calculator with modal, 404, and lang switch/attributes in FR and EN. 20 findings reported: placeholder {montant}, English-link on FR dashboard, inverted "Payer maintenant", "Proche", "accusation", dropped credit-approval qualifier, wrong promo/banner images, US date and currency formats, English footer/heading/validation, register, anglicisms. Sign-in and statement links are "#" so not explorable.

## Summary

| Category | High | Medium | Low | Total |
|---|---:|---:|---:|---:|
| terminology | 0 | 1 | 3 | 4 |
| missing_translation | 0 | 2 | 1 | 3 |
| mistranslation | 1 | 2 | 0 | 3 |
| image_text | 1 | 1 | 0 | 2 |
| date_format | 0 | 1 | 0 | 1 |
| locale_navigation | 1 | 0 | 0 | 1 |
| number_currency_format | 0 | 1 | 0 | 1 |
| omission | 0 | 1 | 0 | 1 |
| placeholder | 1 | 0 | 0 | 1 |
| plural | 0 | 0 | 1 | 1 |
| register | 0 | 1 | 0 | 1 |
| untranslated_validation | 0 | 1 | 0 | 1 |
| **Total** | **4** | **11** | **5** | **20** |

## Findings

### F001 · missing_translation · medium

Footer is left in English on the French page (also brand name differs from the header "Banque Northstar").

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `site-footer`
- **EN text:** `© 2026 Northstar Bank. All rights reserved.`
- **FR text:** `© 2026 Northstar Bank. All rights reserved.`
- **Suggested fix:** `© 2026 Banque Northstar. Tous droits réservés.`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F002 · register · medium

Uses informal tu/tes while the title ("vous ressemble") and the rest of the site use vous.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-hero-subtitle`
- **EN text:** `Discover your financing options`
- **FR text:** `Découvre tes options de financement`
- **Suggested fix:** `Découvrez vos options de financement`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F003 · terminology · low

"Appliquer pour" is an anglicism (calque of "apply for").

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-cta-apply`
- **EN text:** `Apply for a loan`
- **FR text:** `Appliquer pour un prêt`
- **Suggested fix:** `Faire une demande de prêt`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F004 · image_text · medium

French page uses the English banner image with English text embedded.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-banner-image`
- **EN text:** `/static/img/banner-en.png`
- **FR text:** `/static/img/banner-en.png ("Financing that fits your plans / Competitive rates. Clear terms. No surprises.")`
- **Suggested fix:** `Provide a French banner image (e.g. banner-fr.png)`
- **Evidence:** [screenshots/009.png](screenshots/009.png), [trajectory.jsonl, entry 9](trajectory.jsonl)

### F005 · untranslated_validation · medium

Full name required-field error is in English on the French form; the other fields show the French message.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-error-fullname`
- **EN text:** `This field is required.`
- **FR text:** `This field is required.`
- **Suggested fix:** `Ce champ est obligatoire.`
- **Evidence:** [trajectory.jsonl, entry 19](trajectory.jsonl)

### F006 · placeholder · high

Template variable {montant} is displayed literally instead of the loan amount.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/application/AP-100482>
- **EN URL:** <http://localhost:5002/en/application/AP-100482>
- **Element:** `summary-confirmation-message`
- **EN text:** `Thank you. Your application for $12,500.00 has been received.`
- **FR text:** `Merci. Votre demande pour {montant} a été reçue.`
- **Suggested fix:** `Merci. Votre demande pour 12 500,00 $ a été reçue.`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F007 · missing_translation · medium

Section heading left in English on the French dashboard.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-recent-transactions-heading`
- **EN text:** `Recent transactions`
- **FR text:** `Recent transactions`
- **Suggested fix:** `Opérations récentes`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F008 · date_format · medium

Transaction dates use US MM/DD/YYYY order in French (09/15/2026, 09/12/2026, 09/08/2026), ambiguous and not fr-CA convention.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-txn-date-0`
- **EN text:** `2026-09-15`
- **FR text:** `09/15/2026`
- **Suggested fix:** `2026-09-15 (or 15 septembre 2026)`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F009 · plural · low

In French, zero takes the singular form.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-active-loans-count`
- **EN text:** `0 active loans`
- **FR text:** `0 prêts actifs`
- **Suggested fix:** `0 prêt actif`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F010 · terminology · medium

"Balance" is an anglicism for an account balance; fr-CA uses "solde".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-balance-label`
- **EN text:** `Account balance`
- **FR text:** `Balance du compte`
- **Suggested fix:** `Solde du compte`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F011 · terminology · low

A bank "statement" is a "relevé", not a "déclaration" (which means a tax/declaration filing).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-statement-link`
- **EN text:** `Monthly statement`
- **FR text:** `Déclaration mensuelle`
- **Suggested fix:** `Relevé mensuel`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F012 · locale_navigation · high

The French dashboard link points to the English calculator page, switching the user to English.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-estimate-loan-link`
- **EN text:** `Estimate a new loan -> /en/calculator`
- **FR text:** `Estimer un nouveau prêt -> /en/calculator`
- **Suggested fix:** `Link to /fr/calculator`
- **Evidence:** [trajectory.jsonl, entry 50](trajectory.jsonl)

### F013 · mistranslation · high

Opposite meaning: "Pay later" translated as "Pay now", contradicting the help text about a 30-day deferral.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-paylater-label`
- **EN text:** `Pay later`
- **FR text:** `Payer maintenant`
- **Suggested fix:** `Payer plus tard`
- **Evidence:** [trajectory.jsonl, entry 58](trajectory.jsonl)

### F014 · omission · medium

The French drops the condition "subject to credit approval".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-rate-note`
- **EN text:** `Variable rate of 5.2%, subject to credit approval.`
- **FR text:** `Taux variable de 5,2 %.`
- **Suggested fix:** `Taux variable de 5,2 %, sous réserve de l'approbation du crédit.`
- **Evidence:** [trajectory.jsonl, entry 58](trajectory.jsonl)

### F015 · mistranslation · medium

"Charges" mistranslated as "accusation" (criminal accusation) instead of fees.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-early-repayment-note`
- **EN text:** `No charges apply for early repayment.`
- **FR text:** `Aucune accusation pour un remboursement anticipé.`
- **Suggested fix:** `Aucuns frais pour un remboursement anticipé.`
- **Evidence:** [trajectory.jsonl, entry 58](trajectory.jsonl)

### F016 · number_currency_format · medium

Estimated monthly payment uses English currency format on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-payment-value`
- **EN text:** `$450.91`
- **FR text:** `$450.91`
- **Suggested fix:** `450,91 $`
- **Evidence:** [trajectory.jsonl, entry 58](trajectory.jsonl)

### F017 · mistranslation · medium

Modal close button translated as the adjective "Proche" (near) instead of the verb "Fermer".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator#calc-modal>
- **EN URL:** <http://localhost:5002/en/calculator#calc-modal>
- **Element:** `calculator-modal-close`
- **EN text:** `Close`
- **FR text:** `Proche`
- **Suggested fix:** `Fermer`
- **Evidence:** [screenshots/067.png](screenshots/067.png), [trajectory.jsonl, entry 67](trajectory.jsonl)

### F018 · image_text · high

The French promo image shows a different offer (fixed rate 4,9 %) from its alt text and the English page (variable rate 5.2%).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-promo-image`
- **EN text:** `/static/img/promo-a.png; alt "Variable rate: 5.2%"`
- **FR text:** `/static/img/promo-c.png shows "Taux fixe : 4,9 %"; alt "Taux variable : 5,2 %"`
- **Suggested fix:** `Use a French promo image saying "Taux variable : 5,2 %", matching the alt text and English.`
- **Evidence:** [screenshots/073.png](screenshots/073.png), [trajectory.jsonl, entry 73](trajectory.jsonl)

### F019 · missing_translation · low

The 404 page under /fr/ is the default English server error page with no French content or site chrome.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/nonexistent>
- **EN URL:** <http://localhost:5002/en/nonexistent>
- **Element:** —
- **EN text:** `Not Found`
- **FR text:** `Not Found / The requested URL was not found on the server.`
- **Suggested fix:** `Localized 404 page, e.g. "Page introuvable"`
- **Evidence:** [trajectory.jsonl, entry 77](trajectory.jsonl)

### F020 · terminology · low

Label uses "e-mail" while the error message uses "courriel" (the fr-CA term); inconsistent terminology.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-email-label`
- **EN text:** `Email address`
- **FR text:** `Adresse e-mail`
- **Suggested fix:** `Adresse courriel`
- **Evidence:** [trajectory.jsonl, entry 41](trajectory.jsonl)

## Coverage

Taken from the trajectory: the pages and states the agent reached, by the page's declared language. There is no site map, so pages the agent did not reach are not listed.

### French

4 pages · 0 dialogs opened · 3 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/fr/` | — | — |
| `/fr/apply` | — | `form #1`: empty, partial, filled |
| `/fr/dashboard` | — | — |
| `/fr/calculator` | — | — |

### English

7 pages · 0 dialogs opened · 2 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/en/` | — | — |
| `/en/apply` | — | `form #1`: empty, partial |
| `/fr/application/AP-100482` | — | — |
| `/en/application/AP-100482` | — | — |
| `/en/dashboard` | — | — |
| `/en/calculator` | — | — |
| `/fr/nonexistent` | — | — |
