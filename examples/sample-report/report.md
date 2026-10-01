# i18n-explorer report: http://localhost:5002

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and Canadian French must review each one before acting on it.

## Run

| | |
|---|---|
| Target | <http://localhost:5002> |
| Status | completed |
| Started | 2026-10-01 16:34:57 -0400 |
| Finished | 2026-10-01 16:36:51 -0400 |
| Duration | 1 min 53 s |
| Budget used | 79/120 tool calls · 4/20 screenshots · 1.89/25 min |
| Model | claude-sonnet-5-5 (configured) |
| Plugin version | 0.2.0 |
| Findings | 20 |
| Run ID | 20261001-163457-localhost-5002 |

**Agent's summary:** Covered landing, apply form (empty, invalid, valid), confirmation, dashboard, calculator with modal, 404, in fr and en. Reported 20 findings: footer, banner/promo images, tu/vous register, anglicisms, English validation message, {montant} placeholder, reversed "Payer maintenant", dropped credit-approval condition, "accusation", "Proche", plural, date and currency formats, link to /en/calculator from fr dashboard, and the English 404. Not reached: sign-in and statement links (href "#"), and calculator recalculation (ignored input).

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
| omission | 1 | 0 | 0 | 1 |
| placeholder | 1 | 0 | 0 | 1 |
| plural | 0 | 0 | 1 | 1 |
| register | 0 | 1 | 0 | 1 |
| untranslated_validation | 0 | 1 | 0 | 1 |
| **Total** | **5** | **11** | **4** | **20** |

## Findings

### F001 · image_text · medium

The French page uses the English banner image, which contains English text; the French alt text describes it as French content.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-banner-image`
- **EN text:** `/static/img/banner-en.png`
- **FR text:** `/static/img/banner-en.png ("Financing that fits your plans / Competitive rates. Clear terms. No surprises.")`
- **Suggested fix:** `Serve a French banner image (e.g. banner-fr.png) with translated text.`
- **Evidence:** [screenshots/006.png](screenshots/006.png), [trajectory.jsonl, entry 6](trajectory.jsonl)

### F002 · missing_translation · medium

Footer is left in English on the French page (also brand name differs from header "Banque Northstar").

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `site-footer`
- **EN text:** `© 2026 Northstar Bank. All rights reserved.`
- **FR text:** `© 2026 Northstar Bank. All rights reserved.`
- **Suggested fix:** `© 2026 Banque Northstar. Tous droits réservés.`
- **Evidence:** [screenshots/006.png](screenshots/006.png), [trajectory.jsonl, entry 6](trajectory.jsonl)

### F003 · register · medium

Uses informal "tu" while the title on the same page uses "vous".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-hero-subtitle`
- **EN text:** `Discover your financing options`
- **FR text:** `Découvre tes options de financement`
- **Suggested fix:** `Découvrez vos options de financement`
- **Evidence:** [screenshots/006.png](screenshots/006.png), [trajectory.jsonl, entry 6](trajectory.jsonl)

### F004 · terminology · low

"Appliquer pour" is an anglicism; Quebec French uses "faire une demande de prêt" / "Demander un prêt".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-cta-apply`
- **EN text:** `Apply for a loan`
- **FR text:** `Appliquer pour un prêt`
- **Suggested fix:** `Demander un prêt`
- **Evidence:** [screenshots/006.png](screenshots/006.png), [trajectory.jsonl, entry 6](trajectory.jsonl)

### F005 · untranslated_validation · medium

Empty full-name validation error is in English on the French form; other fields show the French message.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-error-fullname`
- **EN text:** `This field is required.`
- **FR text:** `This field is required.`
- **Suggested fix:** `Ce champ est obligatoire.`
- **Evidence:** [trajectory.jsonl, entry 21](trajectory.jsonl)

### F006 · placeholder · high

The template variable {montant} is shown literally instead of the amount (the variable name was translated).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/application/AP-100482>
- **EN URL:** <http://localhost:5002/en/application/AP-100482>
- **Element:** `summary-confirmation-message`
- **EN text:** `Thank you. Your application for $12,500.00 has been received.`
- **FR text:** `Merci. Votre demande pour {montant} a été reçue.`
- **Suggested fix:** `Merci. Votre demande pour 12 500,00 $ a été reçue.`
- **Evidence:** [trajectory.jsonl, entry 40](trajectory.jsonl)

### F007 · terminology · medium

"Balance" is an anglicism/wrong word for an account balance; French uses "solde".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-balance-label`
- **EN text:** `Account balance`
- **FR text:** `Balance du compte`
- **Suggested fix:** `Solde du compte`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F008 · mistranslation · medium

"Statement" in the banking sense is a "relevé"; "déclaration" suggests a tax/formal declaration.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-statement-link`
- **EN text:** `Monthly statement`
- **FR text:** `Déclaration mensuelle`
- **Suggested fix:** `Relevé mensuel`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F009 · plural · low

In French, zero takes the singular (0 prêt actif); the plural is used here.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-active-loans-count`
- **EN text:** `0 active loans`
- **FR text:** `0 prêts actifs`
- **Suggested fix:** `0 prêt actif`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F010 · missing_translation · medium

Section heading left in English on the French dashboard.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-recent-transactions-heading`
- **EN text:** `Recent transactions`
- **FR text:** `Recent transactions`
- **Suggested fix:** `Opérations récentes`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F011 · date_format · medium

Transaction dates use US MM/DD/YYYY, ambiguous and not fr-CA (09/12/2026, 09/08/2026 too). The due date "2026-10-01" is also unlocalized, whereas the confirmation page uses "16 septembre 2026".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-txn-date-0`
- **EN text:** `2026-09-15`
- **FR text:** `09/15/2026`
- **Suggested fix:** `2026-09-15 (or 15 septembre 2026)`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F012 · locale_navigation · high

"Estimer un nouveau prêt" on the French dashboard links to the English calculator.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-estimate-loan-link`
- **EN text:** `/en/calculator`
- **FR text:** `/en/calculator`
- **Suggested fix:** `/fr/calculator`
- **Evidence:** [trajectory.jsonl, entry 45](trajectory.jsonl)

### F013 · mistranslation · high

Label says "Pay now" while the English is "Pay later" and the help text describes a deferred first payment; meaning is reversed.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-paylater-label`
- **EN text:** `Pay later`
- **FR text:** `Payer maintenant`
- **Suggested fix:** `Payer plus tard`
- **Evidence:** [trajectory.jsonl, entry 55](trajectory.jsonl)

### F014 · omission · high

The French drops the condition "subject to credit approval".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-rate-note`
- **EN text:** `Variable rate of 5.2%, subject to credit approval.`
- **FR text:** `Taux variable de 5,2 %.`
- **Suggested fix:** `Taux variable de 5,2 %, sous réserve de l'approbation du crédit.`
- **Evidence:** [trajectory.jsonl, entry 55](trajectory.jsonl)

### F015 · mistranslation · medium

"charges" (fees) was translated as "accusation" (legal accusation), which is wrong in context.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-early-repayment-note`
- **EN text:** `No charges apply for early repayment.`
- **FR text:** `Aucune accusation pour un remboursement anticipé.`
- **Suggested fix:** `Aucuns frais ne s'appliquent en cas de remboursement anticipé.`
- **Evidence:** [trajectory.jsonl, entry 55](trajectory.jsonl)

### F016 · number_currency_format · medium

Monthly payment uses English currency format on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-payment-value`
- **EN text:** `$450.91`
- **FR text:** `$450.91`
- **Suggested fix:** `450,91 $`
- **Evidence:** [trajectory.jsonl, entry 55](trajectory.jsonl)

### F017 · mistranslation · medium

"Close" was translated as the adjective "Proche" (near) instead of the verb "Fermer".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator#calc-modal>
- **EN URL:** <http://localhost:5002/en/calculator#calc-modal>
- **Element:** `calculator-modal-close`
- **EN text:** `Close`
- **FR text:** `Proche`
- **Suggested fix:** `Fermer`
- **Evidence:** [screenshots/064.png](screenshots/064.png), [trajectory.jsonl, entry 64](trajectory.jsonl)

### F018 · image_text · high

The French promo image states a fixed rate of 4.9%, contradicting the English image, the alt text and the page rate (variable, 5.2%).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-promo-image`
- **EN text:** `promo-a.png shows "Variable rate: 5.2%"`
- **FR text:** `promo-c.png shows "Taux fixe : 4,9 %"; alt="Taux variable : 5,2 %"`
- **Suggested fix:** `Use a French image saying "Taux variable : 5,2 %".`
- **Evidence:** [screenshots/071.png](screenshots/071.png), [trajectory.jsonl, entry 71](trajectory.jsonl)

### F019 · terminology · low

Label uses "e-mail" while the validation message says "adresse courriel"; Quebec usage is "courriel", and terms should be consistent.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-email-label`
- **EN text:** `Email address`
- **FR text:** `Adresse e-mail`
- **Suggested fix:** `Adresse courriel`
- **Evidence:** [trajectory.jsonl, entry 38](trajectory.jsonl)

### F020 · hardcoded_text · low

The 404 page under /fr/ is the default English server error page without site layout.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/nonexistent>
- **EN URL:** <http://localhost:5002/en/nonexistent>
- **Element:** —
- **EN text:** —
- **FR text:** `Not Found — The requested URL was not found on the server. If you entered the URL manually please check your spelling and try again.`
- **Suggested fix:** `A localized 404 page in French with site header.`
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
| `/fr/calculator` | — | `form #1`: partial |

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
