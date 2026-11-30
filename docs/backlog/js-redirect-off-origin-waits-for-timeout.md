---
worth: yes
where: server/certinia_i18n_explorer/browser.py
added: 2026-10-14
---
# a JS redirect off the origin makes navigate() wait for its 30 s timeout

A page that sets `location.href` to another origin while it loads stays put: the route guard answers
that navigation with 204 No Content. But `navigate()` waits with `goto(wait_until="load")`, which then
times out after 30 s, and the agent gets `error: Page.goto: Timeout 30000ms exceeded.` instead of a
result saying the page tried to leave the site. Seen with a local probe (127.0.0.1 page redirecting to
localhost, Playwright 1.56.0) while fixing the origin lock for 0.5.2; left out of that release on purpose.
