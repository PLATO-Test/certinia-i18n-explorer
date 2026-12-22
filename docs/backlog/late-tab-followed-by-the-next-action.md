---
worth: yes
where: server/certinia_i18n_explorer/browser.py
added: 2026-12-22
---
# a new tab that answers late is followed by the next action, not by the click that opened it

`_act` settles, then `_follow_popups` closes the tabs the action opened and opens their URL in the main page.
Playwright reports a tab only once its page has started to load. If the tab's server takes longer to answer than
the settle (about 0.5 s on a quiet page), the click ends without the tab: its result says that nothing happened.
The tab stays in `_popups`, and the next action, whatever it is, follows it: the main page jumps to the tab's URL,
and the result names a new tab that this action did not open.

Seen only in a local probe (2026-12-22, a tab whose page answers after 2 s; the same on 0.19.0 and 0.19.1), not in
a real run: 1 of the 40 runs checked opened a tab, and its click followed it.

A possible fix, not tried: a new tab's first request passes the route guard (`_guard`) before the tab is known, so
the settle could wait for the tab from then on, up to its cap. A test: a click on a link to a slow tab follows it,
and the next action stays on the page.
