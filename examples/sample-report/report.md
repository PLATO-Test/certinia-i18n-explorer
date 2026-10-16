# i18n-explorer report: http://localhost:5002

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and Canadian French must review each one before acting on it.

## Run

| | |
|---|---|
| Target | <http://localhost:5002> |
| Site | <http://localhost:5002> |
| Status | completed |
| Started | 2026-10-16 10:04:12 -0400 |
| Finished | 2026-10-16 10:06:25 -0400 |
| Duration | 2 min 13 s |
| Budget used | 79/120 tool calls · 3/20 screenshots · 2.33/25 min |
| Preset | default |
| Model | configured: claude-sonnet-5-5 · used: claude-sonnet-5-5 (21 responses) |
| Effort | configured: high · used: high (21 responses) · at the agent's stop: high |
| Agent | i18n-explorer:explorer |
| Browser | Chromium 141.0.7390.37 (Playwright 1.56.0) · headless · 1920×1080 |
| Plugin version | 0.6.0 |
| Findings | 20 |
| Run ID | 20261016-100412-localhost-5002 |

**Agent's summary:** Covered landing, apply form (empty/invalid/valid), confirmation page, dashboard, calculator (incl. modal and recalculation), 404 in FR with EN comparisons. Reported 20 findings: English banner image and wrong promo image, English footer/heading/validation message, {montant} placeholder, /en/calculator link on FR dashboard, mistranslations (Payer maintenant, Proche, accusation, Déclaration mensuelle), omission of "subject to credit approval", tu/vous register, anglicisms, MM/DD/YYYY dates, $450.91 currency format, plural of 0. Sign-in and statement links are "#" and could not be explored.

## Summary

| Category | High | Medium | Low | Total |
|---|---:|---:|---:|---:|
| mistranslation | 1 | 3 | 0 | 4 |
| terminology | 0 | 1 | 2 | 3 |
| image_text | 1 | 1 | 0 | 2 |
| missing_translation | 0 | 2 | 0 | 2 |
| date_format | 0 | 1 | 0 | 1 |
| hardcoded_text | 0 | 0 | 1 | 1 |
| locale_navigation | 1 | 0 | 0 | 1 |
| number_currency_format | 0 | 1 | 0 | 1 |
| omission | 0 | 1 | 0 | 1 |
| placeholder | 1 | 0 | 0 | 1 |
| plural | 0 | 0 | 1 | 1 |
| register | 0 | 1 | 0 | 1 |
| untranslated_validation | 0 | 1 | 0 | 1 |
| **Total** | **4** | **12** | **4** | **20** |

## Findings

### F001 · image_text · medium

French page uses the English banner image containing English text ("Financing that fits your plans / Competitive rates. Clear terms. No surprises.").

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-banner-image`
- **EN text:** `/static/img/banner-en.png`
- **FR text:** `/static/img/banner-en.png`
- **Suggested fix:** `Provide a French banner image (e.g. banner-fr.png) with French text.`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F002 · missing_translation · medium

Footer is left in English on the French page (and brand name differs from header "Banque Northstar").

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `site-footer`
- **EN text:** `© 2026 Northstar Bank. All rights reserved.`
- **FR text:** `© 2026 Northstar Bank. All rights reserved.`
- **Suggested fix:** `© 2026 Banque Northstar. Tous droits réservés.`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F003 · register · medium

Uses informal "tu" while the heading on the same page uses "vous".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-hero-subtitle`
- **EN text:** `Discover your financing options`
- **FR text:** `Découvre tes options de financement`
- **Suggested fix:** `Découvrez vos options de financement`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F004 · terminology · low

"Appliquer pour" is an anglicism; Quebec French uses "faire une demande de prêt" / "Demander un prêt".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-cta-apply`
- **EN text:** `Apply for a loan`
- **FR text:** `Appliquer pour un prêt`
- **Suggested fix:** `Demander un prêt`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F005 · untranslated_validation · medium

Full name required error is in English on the French page while other fields show the French message.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-error-fullname`
- **EN text:** `This field is required.`
- **FR text:** `This field is required.`
- **Suggested fix:** `Ce champ est obligatoire.`
- **Evidence:** [trajectory.jsonl, entry 20](trajectory.jsonl)

### F006 · terminology · low

Label uses "e-mail" while the validation message uses "courriel"; Quebec usage prefers "courriel" consistently.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-email-label`
- **EN text:** `Email address`
- **FR text:** `Adresse e-mail`
- **Suggested fix:** `Adresse courriel`
- **Evidence:** [trajectory.jsonl, entry 20](trajectory.jsonl)

### F007 · placeholder · high

Placeholder {montant} is shown literally (the variable name was translated so it was not substituted).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/application/AP-100482>
- **EN URL:** <http://localhost:5002/en/application/AP-100482>
- **Element:** `summary-confirmation-message`
- **EN text:** `Thank you. Your application for $12,500.00 has been received.`
- **FR text:** `Merci. Votre demande pour {montant} a été reçue.`
- **Suggested fix:** `Merci. Votre demande de 12 500,00 $ a été reçue.`
- **Evidence:** [trajectory.jsonl, entry 40](trajectory.jsonl)

### F008 · missing_translation · medium

Section heading left in English on the French dashboard.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-recent-transactions-heading`
- **EN text:** `Recent transactions`
- **FR text:** `Recent transactions`
- **Suggested fix:** `Opérations récentes`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F009 · date_format · medium

Transaction dates in French use US MM/DD/YYYY order (09/15/2026, 09/12/2026, 09/08/2026), which is ambiguous and not the Canadian French convention.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-txn-date-0`
- **EN text:** `2026-09-15`
- **FR text:** `09/15/2026`
- **Suggested fix:** `2026-09-15 (or 15 septembre 2026)`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F010 · terminology · medium

"Balance" is an anglicism for the account balance; French uses "solde".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-balance-label`
- **EN text:** `Account balance`
- **FR text:** `Balance du compte`
- **Suggested fix:** `Solde du compte`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F011 · plural · low

In French, zero takes the singular form (0 prêt actif); the plural is used for 0.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-active-loans-count`
- **EN text:** `0 active loans`
- **FR text:** `0 prêts actifs`
- **Suggested fix:** `0 prêt actif`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F012 · mistranslation · medium

"Statement" in banking is "relevé"; "Déclaration" suggests a tax/formal declaration.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-statement-link`
- **EN text:** `Monthly statement`
- **FR text:** `Déclaration mensuelle`
- **Suggested fix:** `Relevé mensuel`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F013 · locale_navigation · high

"Estimer un nouveau prêt" link on the French dashboard points to the English calculator page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-estimate-loan-link`
- **EN text:** `/en/calculator`
- **FR text:** `/en/calculator`
- **Suggested fix:** `/fr/calculator`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F014 · image_text · high

French promo image shows a different rate type and value (fixed 4.9%) than the English image (variable 5.2%) and than its own alt text and the page's rate.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-promo-image`
- **EN text:** `promo-a.png: "Variable rate: 5.2%"`
- **FR text:** `promo-c.png: "Taux fixe : 4,9 %" (alt: "Taux variable : 5,2 %")`
- **Suggested fix:** `French image saying "Taux variable : 5,2 %"`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 60](trajectory.jsonl)

### F015 · number_currency_format · medium

Estimated monthly payment uses English currency format on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-payment-value`
- **EN text:** `$450.91`
- **FR text:** `$450.91`
- **Suggested fix:** `450,91 $`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 60](trajectory.jsonl)

### F016 · mistranslation · high

Meaning reversed: "Pay later" translated as "Pay now", contradicting the help text about a 30-day deferral.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-paylater-label`
- **EN text:** `Pay later`
- **FR text:** `Payer maintenant`
- **Suggested fix:** `Payer plus tard`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 60](trajectory.jsonl)

### F017 · mistranslation · medium

"charges" (fees) rendered as "accusation" (legal accusation), a false-friend error.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-early-repayment-note`
- **EN text:** `No charges apply for early repayment.`
- **FR text:** `Aucune accusation pour un remboursement anticipé.`
- **Suggested fix:** `Aucuns frais pour un remboursement anticipé.`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 60](trajectory.jsonl)

### F018 · omission · medium

French drops the condition "subject to credit approval".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-rate-note`
- **EN text:** `Variable rate of 5.2%, subject to credit approval.`
- **FR text:** `Taux variable de 5,2 %.`
- **Suggested fix:** `Taux variable de 5,2 %, sous réserve de l'approbation du crédit.`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 60](trajectory.jsonl)

### F019 · mistranslation · medium

"Close" translated as "Proche" (near/adjacent), wrong word in context.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator#calc-modal>
- **EN URL:** <http://localhost:5002/en/calculator#calc-modal>
- **Element:** `calculator-modal-close`
- **EN text:** `Close`
- **FR text:** `Proche`
- **Suggested fix:** `Fermer`
- **Evidence:** [screenshots/060.png](screenshots/060.png), [trajectory.jsonl, entry 67](trajectory.jsonl)

### F020 · hardcoded_text · low

The 404 page under /fr/ is the default English server error page, with no French text or site header.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/nonexistent>
- **EN URL:** <http://localhost:5002/en/nonexistent>
- **Element:** `heading "Not Found"`
- **EN text:** `Not Found`
- **FR text:** `Not Found`
- **Suggested fix:** `Page introuvable`
- **Evidence:** [trajectory.jsonl, entry 77](trajectory.jsonl)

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
