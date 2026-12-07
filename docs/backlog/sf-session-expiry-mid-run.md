---
worth: yes
added: 2026-11-30
---
# a Salesforce session that expires during a run is not handled

Design §2 "Session expiry": when the Salesforce login page shows up in the middle of a run, the
server should take a fresh frontdoor URL for the role (`sf_auth.frontdoor_url`) and return to the
last URL. Today only the check before opening exists (`frontdoor_url`, `sf_auth check --fix`); a
session that dies during a run leaves the agent on the login page.

Deferred when `frontdoor_url` was added (2026-11-30): the browser layer for Salesforce (§2) is not
written yet, and the detection (which URL or page marks the login page) belongs there. If the
refresh token itself is gone, the run should stop with the `check --fix` message, not loop.
