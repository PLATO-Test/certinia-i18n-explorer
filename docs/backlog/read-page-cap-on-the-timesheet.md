---
worth: yes
added: 2026-12-08
---
# read_page on a filled Timesheet Entry grid in French: measure against the 12,000 cap

Seen live on 2026-12-08 (brief 07): the home page with the Time Entry tab, after Create from Assignments (three
grid rows) and one open cell editor, was 12,445 characters; `read_page` cut it at 12,000 (after the grid).
Since 0.5.0 `read_page` drops role="presentation" wrappers that have no name, text, state or tabindex (Bryntum has
many): the same page with three rows is 9,459 characters (12,205 before), so the cap stays at 12,000.

Not measured: a filled grid (five days, more rows: UC-02 with added tasks, UC-04) in French, whose texts are
longer. Measure it on the first plugin run of UC-01 (the trajectory has each read_page result and its length). If
it passes the cap, raise `READ_PAGE_CAP` (session.py; it also caps checkpoint texts) to 16,000, about 1,000 more
tokens for a read that fills it.
