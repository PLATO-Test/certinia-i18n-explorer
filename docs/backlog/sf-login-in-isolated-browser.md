---
worth: yes
added: 2026-12-07
---
# `setup login` (`/i18n-setup`) logs in through the system browser, which can pick the wrong user

`sf org login web` opens the system browser with its cookies. If that browser already has a session on the
sandbox's My Domain (for example the staff user), the OAuth flow silently authorizes that user and the alias of
another role (the manager) gets the wrong user. The sf CLI has only `--browser chrome|edge|firefox`: no private
window, no profile, no device flow. Today the workaround is to log out first or use another browser, and `check`
then reports `wrong-user`.

Fix (design §4 "One-time login", option 2): log in through Playwright in a fresh headed context with no cookies.
Run the same web server flow as the sf CLI (connected app `PlatformCLI`, redirect `http://localhost:1717/OauthRedirect`,
PKCE). The person enters the password and 2FA, the redirect with the code is intercepted, the code is exchanged
for a refresh token, and the token is handed to the sf CLI with `sf org login sfdx-url --alias <role alias>`.
Never print the token or the auth URL.

Deferred on 2026-12-07: the manager was logged in once by hand (after logging out), and the user chose not to
build this now.
