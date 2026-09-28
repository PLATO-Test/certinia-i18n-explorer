# i18n-explorer report: http://localhost:5002

> **Review required.** These findings were produced by an AI agent. They are not deterministic and may be incomplete or wrong. A person who reads both English and Canadian French must review each one before acting on it.

## Run

| | |
|---|---|
| Target | <http://localhost:5002> |
| Status | completed |
| Started | 2026-09-28 16:15:18 -0400 |
| Finished | 2026-09-28 16:18:47 -0400 |
| Duration | 3 min 29 s |
| Budget used | 86/120 tool calls · 4/20 screenshots · 3.49/25 min |
| Model | claude-sonnet-5 (configured) |
| Plugin version | 0.1.0 |
| Findings | 15 |
| Run ID | 20260928-161518-localhost-5002 |

**Agent's summary:** Explored the full Northstar Bank demo app (landing, apply form with empty/invalid/valid submissions, application confirmation page, loan calculator including its modal and recalculate/pay-later states, and account dashboard) comparing fr-CA and en versions throughout. Verified lang attribute/hreflang correctness on multiple pages (all correct).

Confirmed and reported 15 findings:
1. Footer copyright left entirely in English on fr pages (missing_translation, medium).
2. "This field is required." untranslated validation error on fullname field, fr/apply (untranslated_validation, medium).
3. Unresolved {montant} placeholder token in fr application confirmation message (placeholder, high).
4. Calculator "Pay later" checkbox mistranslated to "Payer maintenant" (Pay now) - opposite meaning (mistranslation, high).
5. Calculator monthly payment shown in US currency format ($450.91) instead of fr-CA (450,91 $) (number_currency_format, medium).
6. Calculator rate note omits "subject to credit approval" qualifier in French (omission, medium).
7. "Aucune accusation" mistranslation of "No charges" - accusation is a false friend (terminology, medium).
8. Promo banner image differs between locales in actual content (fr shows "Taux fixe : 4,9 %" vs en "Variable rate: 5.2%"), and alt text doesn't match the French image's real content (image_text, high).
9. Modal close link mistranslated "Proche" instead of "Fermer" (mistranslation, medium).
10. Dashboard "Recent transactions" heading untranslated on fr page (missing_translation, medium).
11. Dashboard transaction dates shown in US MM/DD/YYYY format on fr page vs ISO format on en page (date_format, high).
12. Dashboard "Estimer un nouveau prêt" link incorrectly points to /en/calculator, switching locale (locale_navigation, high).
13. "Déclaration mensuelle" wrong banking term for "Monthly statement", should be "Relevé mensuel" (terminology, medium).
14. "Balance du compte" anglicism, should be "Solde du compte" (terminology, low).
15. Register inconsistency: landing page uses informal "tu" (Découvre tes) while rest of site uses "vous" (register, medium).

Not reached / out of scope: no other routes were discoverable beyond landing, apply, calculator, dashboard, and application summary; the generic framework 404 page was not treated as an app-level i18n issue. Budget used: 85/120 tool calls, 4/20 screenshots, ~3.3/25 minutes.

## Summary

| Category | High | Medium | Low | Total |
|---|---:|---:|---:|---:|
| terminology | 0 | 2 | 1 | 3 |
| missing_translation | 0 | 2 | 0 | 2 |
| mistranslation | 1 | 1 | 0 | 2 |
| date_format | 1 | 0 | 0 | 1 |
| image_text | 1 | 0 | 0 | 1 |
| locale_navigation | 1 | 0 | 0 | 1 |
| number_currency_format | 0 | 1 | 0 | 1 |
| omission | 0 | 1 | 0 | 1 |
| placeholder | 1 | 0 | 0 | 1 |
| register | 0 | 1 | 0 | 1 |
| untranslated_validation | 0 | 1 | 0 | 1 |
| **Total** | **5** | **9** | **1** | **15** |

## Findings

### F001 · missing_translation · medium

The site footer text is left entirely in English on the French version of the site instead of being translated.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `site-footer`
- **EN text:** `© 2026 Northstar Bank. All rights reserved.`
- **FR text:** `© 2026 Northstar Bank. All rights reserved.`
- **Suggested fix:** `© 2026 Banque Northstar. Tous droits réservés.`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

### F002 · untranslated_validation · medium

The validation error for the "Nom complet" field is shown in English while all other required-field errors on the same form are correctly translated to French.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/apply>
- **EN URL:** <http://localhost:5002/en/apply>
- **Element:** `apply-error-fullname`
- **EN text:** `This field is required.`
- **FR text:** `This field is required.`
- **Suggested fix:** `Ce champ est obligatoire.`
- **Evidence:** [trajectory.jsonl, entry 9](trajectory.jsonl)

### F003 · placeholder · high

The French confirmation message shows the raw template token {montant} instead of the formatted loan amount, unlike the English version which correctly interpolates the value.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/application/AP-100482>
- **EN URL:** <http://localhost:5002/en/application/AP-100482>
- **Element:** `summary-confirmation-message`
- **EN text:** `Thank you. Your application for $15,000.00 has been received.`
- **FR text:** `Merci. Votre demande pour {montant} a été reçue.`
- **Suggested fix:** `Merci. Votre demande pour 15 000,00 $ a été reçue.`
- **Evidence:** [trajectory.jsonl, entry 18](trajectory.jsonl)

### F004 · mistranslation · high

The checkbox label is translated with the opposite meaning: "Pay later" becomes "Payer maintenant" (Pay now), contradicting the help text below it which explains the first payment is deferred by 30 days.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-paylater-label`
- **EN text:** `Pay later`
- **FR text:** `Payer maintenant`
- **Suggested fix:** `Payer plus tard`
- **Evidence:** [trajectory.jsonl, entry 23](trajectory.jsonl)

### F005 · number_currency_format · medium

The estimated monthly payment is shown using English currency formatting ($450.91) instead of Canadian French formatting (450,91 $), even though the application submission summary page correctly uses fr-CA formatting (15 000,00 $).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-payment-value`
- **EN text:** `$450.91`
- **FR text:** `$450.91`
- **Suggested fix:** `450,91 $`
- **Evidence:** [trajectory.jsonl, entry 23](trajectory.jsonl)

### F006 · omission · medium

The French rate note omits the qualifier "subject to credit approval" present in the English version, dropping important conditional information.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-rate-note`
- **EN text:** `Variable rate of 5.2%, subject to credit approval.`
- **FR text:** `Taux variable de 5,2 %.`
- **Suggested fix:** `Taux variable de 5,2 %, sous réserve d'approbation de crédit.`
- **Evidence:** [trajectory.jsonl, entry 23](trajectory.jsonl)

### F007 · terminology · medium

"Accusation" is a mistranslation of "charge" in this financial context; it means a legal accusation in French, not a fee. The correct term is "frais".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-early-repayment-note`
- **EN text:** `No charges apply for early repayment.`
- **FR text:** `Aucune accusation pour un remboursement anticipé.`
- **Suggested fix:** `Aucuns frais ne s'appliquent pour un remboursement anticipé.`
- **Evidence:** [trajectory.jsonl, entry 23](trajectory.jsonl)

### F008 · image_text · high

The French page displays a different promotional banner image than the English page: it shows "Taux fixe : 4,9 %" (fixed rate 4.9%) while English shows "Variable rate: 5.2%". This contradicts the surrounding page text ("Taux variable de 5,2 %") and the image's own alt text, which incorrectly claims the image says "Taux variable : 5,2 %".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator>
- **EN URL:** <http://localhost:5002/en/calculator>
- **Element:** `calculator-promo-image`
- **EN text:** `Variable rate: 5.2% (image promo-a.png), alt="Variable rate: 5.2%"`
- **FR text:** `Taux fixe : 4,9 % (image promo-c.png), alt="Taux variable : 5,2 %"`
- **Suggested fix:** `Use the same promo image content as English (Taux variable : 5,2 %) so the image, alt text and page copy all agree.`
- **Evidence:** [screenshots/032.png](screenshots/032.png), [trajectory.jsonl, entry 32](trajectory.jsonl)

### F009 · mistranslation · medium

The modal's close link is translated as "Proche" (an adjective meaning "near/close by") instead of the verb "Fermer" (to close), a false-friend mistranslation of the English "Close" button.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/calculator#calc-modal>
- **EN URL:** <http://localhost:5002/en/calculator#calc-modal>
- **Element:** `calculator-modal-close`
- **EN text:** `Close`
- **FR text:** `Proche`
- **Suggested fix:** `Fermer`
- **Evidence:** [screenshots/032.png](screenshots/032.png), [trajectory.jsonl, entry 38](trajectory.jsonl)

### F010 · missing_translation · medium

The "Recent transactions" section heading on the dashboard is left untranslated on the French page.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-recent-transactions-heading`
- **EN text:** `Recent transactions`
- **FR text:** `Recent transactions`
- **Suggested fix:** `Opérations récentes`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F011 · date_format · high

Transaction dates on the French dashboard are formatted as US-style MM/DD/YYYY (e.g. 09/15/2026) instead of the ISO/fr-CA style used on the English page (2026-09-15), producing an ambiguous and non-Canadian date format.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-txn-date-0`
- **EN text:** `2026-09-15`
- **FR text:** `09/15/2026`
- **Suggested fix:** `2026-09-15 or 15/09/2026`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F012 · locale_navigation · high

On the French dashboard, the "Estimer un nouveau prêt" link points to the English calculator page (/en/calculator) instead of the French one, switching the user's language unexpectedly.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-estimate-loan-link`
- **EN text:** `Estimate a new loan -> /en/calculator`
- **FR text:** `Estimer un nouveau prêt -> /en/calculator`
- **Suggested fix:** `Link should point to /fr/calculator on the French dashboard.`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F013 · terminology · medium

"Déclaration mensuelle" is the wrong banking term for "Monthly statement"; in Canadian French banking terminology a bank statement is called "relevé mensuel", not "déclaration" (which implies a tax/legal declaration).

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-statement-link`
- **EN text:** `Monthly statement`
- **FR text:** `Déclaration mensuelle`
- **Suggested fix:** `Relevé mensuel`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F014 · terminology · low

"Balance" is an anglicism in Canadian French banking; the standard term for account balance is "solde".

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/dashboard>
- **EN URL:** <http://localhost:5002/en/dashboard>
- **Element:** `dashboard-balance-label`
- **EN text:** `Account balance`
- **FR text:** `Balance du compte`
- **Suggested fix:** `Solde du compte`
- **Evidence:** [trajectory.jsonl, entry 43](trajectory.jsonl)

### F015 · register · medium

The landing page hero subtitle uses informal "tu" (Découvre tes) while the rest of the site (e.g. the apply form's consent error "Vous devez donner votre accord...") consistently uses formal "vous", creating an inconsistent register across the application.

- **Appears in:** French version
- **FR URL:** <http://localhost:5002/fr/>
- **EN URL:** <http://localhost:5002/en/>
- **Element:** `landing-hero-subtitle`
- **EN text:** `Discover your financing options`
- **FR text:** `Découvre tes options de financement`
- **Suggested fix:** `Découvrez vos options de financement`
- **Evidence:** [trajectory.jsonl, entry 2](trajectory.jsonl)

## Coverage

Taken from the trajectory: the pages and states the agent reached, by the page's declared language. There is no site map, so pages the agent did not reach are not listed.

### French

4 pages · 0 dialogs opened · 4 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/fr/` | — | — |
| `/fr/apply` | — | `form #1`: empty, filled |
| `/fr/calculator` | — | `form #1`: partial, filled |
| `/fr/dashboard` | — | — |

### English

8 pages · 0 dialogs opened · 1 form submissions

| Page | Dialogs opened | Forms submitted |
|---|---|---|
| `/en/` | — | — |
| `/fr/application/AP-100482` | — | — |
| `/en/application/AP-100482` | — | — |
| `/en/calculator` | — | — |
| `/en/dashboard` | — | — |
| `/en/apply` | — | `form #1`: filled |
| `/fr/application/BOGUS-ID` | — | — |
| `/fr/nonexistent-page` | — | — |
