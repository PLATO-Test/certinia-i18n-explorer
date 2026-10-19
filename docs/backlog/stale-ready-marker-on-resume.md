---
worth: yes
where: hooks/sync_venv.py:138
added: 2026-10-19
---
# a stale ready marker releases the hook at once on --resume

The server removes its `ready/<session ID>.starting` and `.ready` markers in an `atexit`
handler, so a server that is killed (Claude Code ending the process, a crash, a power loss)
leaves them behind. `wait_for_server` accepts the session's own `.ready` whatever its age, so a
later `claude --resume <that session ID>` releases the SessionStart hook at once, before the new
server is up, and the fork can again be refused with "zero tools" when that server is slow.
Markers are removed only after a day (`STALE`).

Seen while testing 0.6.2: a rig server killed during its start left
`ready/23c98db6-….starting` in its data folder (05.14, §5).

Possible fix: count the session's own `.ready` (and `.starting`) only if it is newer than the
hook's start, less `SAME_START`, as `recent_marker` already does for other sessions. Add a test
with an old own `.ready` that must not release the hook.
