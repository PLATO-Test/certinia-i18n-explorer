---
worth: yes
where: examples/sample-report/
added: 2026-12-08
---
# put a real UC-01 report in examples/sample-report/

0.9.1 removed `examples/sample-report/`: it was upstream's output for a public demo site. The user wants a real
report there later. Start `/i18n-explore --usecase UC-01 --lang fr:fr_CA` from a neutral folder outside this
repo (ground rule), commit the run folder as produced (never edit it by hand). It holds sandbox data (user and
project names, timecard Ids); the repo is private. Then link it from `README.md` ("What you get", which now
says there is no example run) and `docs/getting-started.md`.
