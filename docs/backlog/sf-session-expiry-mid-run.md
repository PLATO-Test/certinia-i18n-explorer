---
worth: yes
where: server/certinia_i18n_explorer/browser.py
added: 2026-11-30
---
# a Salesforce session that expires during a run is not handled

Design §2 "Session expiry": when the Salesforce login page shows up in the middle of a run, the
server should take a fresh frontdoor URL for the role (`SfRest.frontdoor`) and return to the
last URL. Today the session is checked only when the org is opened (`Browser.open_org`, the identity
check in `SfRest.frontdoor`, `/i18n-setup doctor`); nothing recognises the login page later, so a
session that dies during a run leaves the agent on the login page.

The browser layer for Salesforce exists now (`open_org` opens the org through a frontdoor URL), so
the detection (which URL or page marks the login page) and the re-open go there. If the refresh
token itself is gone, the run should stop with the `/i18n-setup` message, not loop.
