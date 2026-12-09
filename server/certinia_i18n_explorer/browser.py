"""The browser the agent drives: Playwright (async), Chromium only, headless or headed.

Both modes launch the same full Chromium build (not the headless shell), so their results
are comparable. The viewport is 1920x1080 unless --viewport sets it; the rest of the
browser context is fixed: the America/Toronto timezone; the context's locale (navigator.language and the
Accept-Language header) follows the pass: en-US, then the target language (`set_locale`).
The main frame stays on one site: the scheme, host and port the base URL lands on after
redirects (the effective origin), with or without a leading "www." on the host.
navigate() refuses other sites, and a route guard answers any main-frame request (link,
form post, script, new tab) to another site with 204 No Content, so the browser stays
where it is. The guard sees only the first request of an HTTP redirect chain, so the
page's URL is also checked after every navigation: a redirect that ended on another
site is recorded as blocked, and the browser goes back to the page it was on.

A Salesforce run (an Org) opens the org through a one-time frontdoor URL and locks the main
frame to the org's own hosts instead of one origin. Setup and logging out are off limits.
After every action it settles on Lightning's own signals (no visible spinner, no pending
XHR/fetch, a DOM that stays the same for SETTLE_QUIET_S, content in <main>), up to a cap,
and collects every toast the action raised. The frontdoor URL never leaves this module:
redact() strips login URLs and the token from any text a run records.
"""

from __future__ import annotations  # Playwright reads handler signatures; its types load in start()

import asyncio
import ipaddress
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, unquote_plus, urljoin, urlsplit

if TYPE_CHECKING:  # imported in start(): the server answers Claude Code before it loads Playwright
    from playwright.async_api import Browser, BrowserContext, Locator, Page, Playwright

from .options import DEFAULT_VIEWPORT
from .page_js import (CELL_EDITOR_FOCUS_JS, CELL_POSITION_JS, INSPECT_JS, ORG_INIT_JS, PAGE_INFO_JS, PAGE_STATE_JS,
                      READ_PAGE_JS, ROW_TEXTS_JS, SELECTED_ROWS_JS, SETTLE_JS, SUBMIT_INFO_JS, TAKE_TOASTS_JS)

ACTION_TIMEOUT_MS = 5000
# A grid cell's editor: what Enter opens inside the cell (Bryntum: an <input> of a number field).
CELL_EDITOR = ("input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=button])"
               ":not([type=submit]), textarea, [contenteditable=''], [contenteditable='true']")
NAV_TIMEOUT_MS = 30000
MAX_SCREENSHOT_HEIGHT = 7900  # the model's image input refuses a side above 8000 px

DEVICE_SCALE_FACTOR = 1
TIMEZONE_ID = "America/Toronto"
BASELINE_LOCALE = "en-US"  # the browser locale of the first pass, and of a run without passes


async def click_control(loc: Locator, role: str | None) -> None:
    """Click; a checkbox or radio that Playwright cannot click is clicked through its label.

    Lightning (SLDS) draws a checkbox or radio as a styled label and keeps the real input as a
    1-px clipped element, so a pointer click on the input times out (another element takes the
    pointer). The page's own click() on its label (else on the input) toggles it as a person's
    click would. Playwright's dispatch_event timed out on the live datatable checkbox.
    """
    try:
        await loc.click(timeout=ACTION_TIMEOUT_MS)
    except Exception as exc:
        if role not in ("checkbox", "radio") or "Timeout" not in type(exc).__name__:
            raise
        await loc.evaluate("(e) => (e.labels && e.labels[0] ? e.labels[0] : e).click()", timeout=ACTION_TIMEOUT_MS)


def install_command() -> str:
    """The command that installs the Chromium build this Playwright version drives."""
    return f"uvx --from playwright=={version('playwright')} playwright install --no-shell chromium"


class ToolError(Exception):
    """A failure the agent should read, already worded for it."""


class SetupError(Exception):
    """The browser cannot start; worded for the user."""


@dataclass
class Target:
    testid: str | None = None
    role: str | None = None
    name: str | None = None
    index: int | None = None
    # A cell of a grid or table: text of its row (for example a task name) and the visible text of its
    # column header (for example "Mon 7"). Lightning's hour cells have no name of their own to target.
    row: str | None = None
    column: str | None = None

    @classmethod
    def from_args(cls, args: dict[str, Any] | None) -> Target:
        args = args or {}
        index = args.get("index")
        return cls(
            testid=args.get("testid") or None,
            role=args.get("role") or None,
            name=args.get("name"),
            index=int(index) if index is not None else None,
            row=args.get("row") or None,
            column=args.get("column") or None,
        )

    @property
    def cell(self) -> bool:
        return self.row is not None or self.column is not None

    @property
    def addressed(self) -> bool:
        return bool(self.testid or self.role or self.cell)

    def describe(self) -> str:
        if self.cell:
            text = f'cell row "{self.row or ""}" column "{self.column or ""}"'
        elif self.testid:
            text = f"testid={self.testid}"
        elif self.role:
            text = f'{self.role} "{self.name}"' if self.name is not None else self.role
        else:
            text = "(no target)"
        return text if self.index is None else f"{text} index {self.index}"


DEFAULT_PORTS = {"http": 80, "https": 443}


def origin_parts(url: str) -> tuple[str, str, int] | None:
    """(scheme, host, port) of an http(s) URL: host lowercased, userinfo dropped, the
    scheme's default port filled in. None for any other or malformed URL."""
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in DEFAULT_PORTS or not parts.hostname:
            return None
        return scheme, parts.hostname, parts.port or DEFAULT_PORTS[scheme]
    except ValueError:  # a port that is not a number
        return None


def origin_of(url: str) -> str:
    """scheme://host[:port], normalised; the default port is left out."""
    parts = origin_parts(url)
    if parts is None:
        split = urlsplit(url)
        return f"{split.scheme}://{split.netloc}".lower()
    scheme, host, port = parts
    host = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host}" if port == DEFAULT_PORTS[scheme] else f"{scheme}://{host}:{port}"


def www_twin(host: str) -> str | None:
    """www.example.ca <-> example.ca; None for an IP address."""
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    return host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"


def allowed_url(url: str, origin: str) -> bool:
    """The origin lock: an http(s) URL with the origin's scheme and port, on the origin's
    host or its www twin."""
    target, lock = origin_parts(url), origin_parts(origin)
    if target is None or lock is None:
        return False
    (scheme, host, port), (lock_scheme, lock_host, lock_port) = target, lock
    return scheme == lock_scheme and port == lock_port and host in (lock_host, www_twin(lock_host))


# -- Salesforce ----------------------------------------------------------------
# The hosts the main frame passes through when it opens the org and works in Lightning
# (seen on the sandbox 2026-12-07): the login (my.salesforce.com/secur/frontdoor.jsp), the
# content door (file.force.com/secur/contentDoor) and the app (lightning.force.com).
# Static resources and the login iframe use other hosts; the lock does not apply to them.
ORG_HOST_KINDS = ("my.salesforce.com", "lightning.force.com", "file.force.com")
SETUP_HOST_SUFFIX = ".salesforce-setup.com"  # /lightning/setup/ on the app host redirects there
OFF_LIMITS_PATHS = ("/lightning/setup/", "/setup/", "/ui/setup/", "/secur/logout.jsp")
# Certinia's old Time Entry page, a navigation item of the app: not used in this org, so not tested. The
# timesheet is the Time Entry tab on the home page (the LWC Timesheet Entry). Run 20261208-114450 went there.
OLD_UI_PATHS = ("/lightning/n/pse__time_entry/",)
SETTLE_CAP_S = 30.0
SETTLE_QUIET_S = 0.5
SETTLE_POLL_S = 0.1
LONG_POLL_PATHS = ("/cometd/",)  # streaming: always pending, not a sign of loading
SECRET_URL = re.compile(r"(/secur/(?:frontdoor\.jsp|contentDoor))\?[^\s\"'<>\\]*", re.IGNORECASE)


@dataclass(frozen=True)
class Org:
    """The Salesforce org a run is locked to: the hosts its main frame may be on."""
    name: str
    hosts: frozenset[str]
    origin: str  # the Lightning app's origin: the run's effective origin
    scheme: str = "https"
    port: int = 443

    @classmethod
    def from_instance_url(cls, instance_url: str) -> Org:
        """<name>.sandbox.my.salesforce.com or <name>.my.salesforce.com (enhanced My Domain)."""
        host = (urlsplit(instance_url).hostname or "").lower()
        for kind in (".sandbox.", "."):
            suffix = f"{kind}my.salesforce.com"
            name = host.removesuffix(suffix)
            if host.endswith(suffix) and name and "." not in name:
                return cls(name=name, hosts=frozenset(f"{name}{kind}{h}" for h in ORG_HOST_KINDS),
                           origin=f"https://{name}{kind}lightning.force.com")
        raise ValueError(f"the instance URL is not a My Domain URL "
                         f"(<name>[.sandbox].my.salesforce.com): {instance_url}")

    def allows(self, url: str) -> bool:
        """The org lock: one of the org's hosts, with the org's scheme and port, and not off limits."""
        parts = origin_parts(url)
        return (parts is not None and parts[0] == self.scheme and parts[2] == self.port
                and parts[1] in self.hosts and not off_limits(url))


def off_limits_kind(url: str) -> str | None:
    """Why a URL of the org is off limits: "setup" for Setup (it changes the org's configuration) and logging
    out (it ends the run's session), "old_ui" for the old Time Entry page; None if it is not."""
    parts = origin_parts(url)
    if parts is None:
        return None
    path = f"{urlsplit(url).path.lower()}/"
    if parts[1].endswith(SETUP_HOST_SUFFIX) or path.startswith(OFF_LIMITS_PATHS):
        return "setup"
    if path.startswith(OLD_UI_PATHS):
        return "old_ui"
    return None


def off_limits(url: str) -> bool:
    return off_limits_kind(url) is not None


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Drop the query of login URLs (it carries a one-time token) and every known secret."""
    for secret in secrets:
        text = text.replace(secret, "[redacted]")
    return SECRET_URL.sub(r"\1?[redacted]", text)


def effective_origin(base_url: str, landed_url: str | None) -> str:
    """The origin the lock uses: that of the URL the base URL landed on after redirects,
    or the base URL's own when the start page landed on no http(s) URL."""
    if landed_url and origin_parts(landed_url) is not None:
        return origin_of(landed_url)
    return origin_of(base_url)


ADJUST_REASON = "i18n explorer cleanup"
ADJUST_METHOD = "adjustTimecard"


TIMECARD_ID = re.compile(r"aHW[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?")  # pse__Timecard_Header__c's key prefix


def adjust_request_ids(post_data: str) -> list[str] | None:
    """Every timecard Id in an Aura POST that mentions adjustTimecard; None when it does not mention it.

    The Ids are searched for in the whole decoded body, not read from one JSON shape: the live page
    sent more than one POST that names the method (run 20261208-144121 and after), and the guard must not
    depend on how each is laid out. A POST that names the method and holds no timecard Id adjusts nothing
    and the caller lets it through; any Id outside the scan makes the caller abort it."""
    if ADJUST_METHOD not in post_data:
        return None
    return sorted(set(TIMECARD_ID.findall(unquote_plus(post_data))))


SECRET_AURA_FIELDS = ("aura.token", "aura.context", "sid")


def redact_aura_post(post_data: str, limit: int = 1500) -> str:
    """An Aura POST body for a log: the form fields with the token, the context and any sid left out, each
    value cut to `limit` characters. Never log the raw body."""
    fields = []
    for key, value in parse_qsl(post_data or "", keep_blank_values=True):
        shown = f"<{len(value)} chars left out>" if key.lower() in SECRET_AURA_FIELDS else value[:limit]
        fields.append(f"{key}={shown}")
    return "&".join(fields) or f"<{len(post_data or '')} chars, not a form>"


def aura_succeeded(text: str) -> bool:
    """Did every action of an Aura response end in state SUCCESS? (The body may start with `while(1);`.)"""
    body = re.sub(r"^\s*while\s*\(\s*1\s*\)\s*;\s*", "", text or "")
    try:
        actions = json.loads(body).get("actions")
    except (ValueError, AttributeError):
        return False
    return bool(actions) and all(isinstance(a, dict) and a.get("state") == "SUCCESS" for a in actions)


@dataclass
class ActionResult:
    url: str
    navigated: bool
    dialog_open: bool
    submit: dict[str, Any] | None = None
    popup: str | None = None
    redirected: str | None = None  # the other site a redirect ended on; the browser went back
    selection: list[str] | None = None  # the selected grid rows, when the action changed them


@dataclass
class CellFill:
    """fill on a grid cell: what was typed, whether Enter committed it, the cell and its row after."""
    typed: str
    accepted: bool
    cell: str
    row: list[str]


@dataclass
class BrowserSession:
    base_url: str
    messages: Any  # texts.Texts, for the few results worded here
    headless: bool = True
    viewport: tuple[int, int] = DEFAULT_VIEWPORT
    # recorded for the trajectory
    blocked_navigations: list[str] = field(default_factory=list)
    native_dialogs: list[dict[str, str]] = field(default_factory=list)
    # A Salesforce run: the org, and a blocking call that returns a fresh frontdoor URL
    org: Org | None = None
    opener: Callable[[], str] | None = None
    settle_cap_s: float = SETTLE_CAP_S
    last_settle: dict[str, Any] | None = None  # the last settle of the current call, for the trajectory
    adjust_requests: list[dict[str, Any]] = field(default_factory=list)  # POSTs naming adjustTimecard, redacted
    locale: str = BASELINE_LOCALE  # the context's locale (BCP 47), set per pass by set_locale
    _pw: Playwright | None = None
    _browser: Browser | None = None
    _context: BrowserContext | None = None
    page: Page | None = None
    _nav_count: int = 0
    _popups: list[Page] = field(default_factory=list)
    _pending: set[Any] = field(default_factory=set)  # XHR/fetch requests in flight (Salesforce)
    _secrets: tuple[str, ...] = ()
    # the lock: the base URL's own origin until open_base() has seen where it lands
    origin: str = field(init=False)

    def __post_init__(self) -> None:
        self.origin = self.org.origin if self.org else origin_of(self.base_url)

    def redact(self, text: str) -> str:
        return redact(text, self._secrets)

    def info(self) -> dict[str, Any]:
        """The browser this session runs, for the run's outputs. Only valid after start()."""
        return {
            "name": "chromium",
            "version": self._browser.version,
            "playwright_version": version("playwright"),
            "mode": "headless" if self.headless else "headed",
            "viewport": self._viewport(),
        }

    def _viewport(self) -> dict[str, int]:
        width, height = self.viewport
        return {"width": width, "height": height}

    # -- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.launch(headless=self.headless, channel="chromium")
        except Exception as exc:
            await self.close()
            if "Executable doesn't exist" in str(exc):
                raise SetupError(f"Chromium is not installed. Run: {install_command()}") from None
            raise SetupError(f"Chromium could not start: {_short(exc)}") from None
        await self._open_context()

    async def _open_context(self) -> None:
        """A browser context in self.locale with its one page, listeners and route guard."""
        self._context = await self._browser.new_context(
            viewport=self._viewport(),
            device_scale_factor=DEVICE_SCALE_FACTOR,
            timezone_id=TIMEZONE_ID,
            locale=self.locale,
        )
        self.page = await self._context.new_page()
        self._context.on("page", self._on_popup)  # after the main page exists
        self.page.on("framenavigated", self._on_nav)
        self.page.on("dialog", self._on_native_dialog)
        if self.org is not None:
            await self._context.add_init_script(ORG_INIT_JS)  # toasts; every document, from its start
            self._context.on("request", self._on_request)
            self._context.on("requestfinished", self._on_request_done)
            self._context.on("requestfailed", self._on_request_done)
        await self._context.route("**/*", self._guard)  # covers new tabs too

    async def set_locale(self, locale: str) -> None:
        """Use this browser locale from now on. A context's locale cannot change, so a different one
        replaces the context (cookies are lost; the caller opens the org again through a fresh login)."""
        if locale == self.locale:
            return
        old = self._context
        self.locale = locale
        self._popups.clear()
        await self._open_context()
        try:
            await old.close()
        except Exception:
            pass

    async def close(self) -> None:
        for closer in (self._context, self._browser):
            try:
                if closer is not None:
                    await closer.close()
            except Exception:
                pass
        self._context = self._browser = self.page = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
            self._pw = None

    # -- guards and listeners ----------------------------------------------
    async def _guard(self, route) -> None:
        request = route.request
        try:
            main_frame_nav = request.is_navigation_request() and request.frame.parent_frame is None
        except Exception:  # a new tab's first request comes before its frame exists
            main_frame_nav = request.is_navigation_request()
        if main_frame_nav and not self.same_origin(request.url):
            self.blocked_navigations.append(request.url)
            # 204 No Content: the browser stays on the current page (an abort would
            # leave it on Chromium's error page)
            await route.fulfill(status=204, body="")
            return
        await route.continue_()

    def _on_nav(self, frame) -> None:
        if self.page is not None and frame == self.page.main_frame:
            self._nav_count += 1

    def _on_native_dialog(self, dialog) -> None:
        """A native alert/confirm/prompt is accepted: the agent's own action raised it, as a person who meant the
        action would (Salesforce rarely uses them). Each is recorded in the trajectory, and the result of the action
        that raised it shows its type and text; a beforeunload's text is Chrome's own (design §2, brief 21)."""
        self.native_dialogs.append({"type": dialog.type, "message": dialog.message})
        # a prompt is answered with its own default text, as OK on it does (Playwright's accept() would send "")
        asyncio.ensure_future(dialog.accept(dialog.default_value) if dialog.type == "prompt" else dialog.accept())

    def _on_popup(self, page: Page) -> None:
        if page is not self.page:
            self._popups.append(page)

    def _on_request(self, request) -> None:
        if request.resource_type in ("xhr", "fetch") and not any(p in request.url for p in LONG_POLL_PATHS):
            self._pending.add(request)

    def _on_request_done(self, request) -> None:
        self._pending.discard(request)

    # -- helpers -----------------------------------------------------------
    def same_origin(self, url: str) -> bool:
        return self.org.allows(url) if self.org else allowed_url(url, self.origin)

    def resolve(self, url: str) -> str:
        current = self.page.url if self.page and self.page.url.startswith("http") else self.base_url
        return urljoin(current, url)

    def check_navigation(self, url: str) -> str:
        """The absolute URL navigate() would open, or Refused if it is off the origin."""
        absolute = self.resolve(url)
        if self.org and (kind := off_limits_kind(absolute)):
            raise Refused(self.messages.msg("off_limits" if kind == "setup" else "old_ui", url=url))
        if self.org and not self.same_origin(absolute):
            raise Refused(self.messages.msg("refused_org", url=url, hosts=", ".join(sorted(self.org.hosts))))
        if not self.same_origin(absolute):
            raise Refused(self.messages.msg("refused", url=url, origin=self.origin))
        return absolute

    async def _return_if_off_site(self, url_before: str) -> str | None:
        """After a redirect that ended on another site: record it as blocked and go back to
        the page the browser was on. Returns the other site's URL, or None."""
        page = self.page
        off_site = page.url
        if not off_site.startswith(("http://", "https://")) or self.same_origin(off_site):
            return None
        self.blocked_navigations.append(off_site)
        if self.org is None:  # in Salesforce the history starts with the frontdoor URL: never go back there
            try:
                await page.go_back(wait_until="load", timeout=NAV_TIMEOUT_MS)
            except Exception:
                pass
        if not self.same_origin(page.url) and self.same_origin(url_before):
            try:
                await page.goto(url_before, wait_until="load", timeout=NAV_TIMEOUT_MS)
            except Exception:
                pass
        await self._settle()
        return off_site

    def redirected_text(self, off_site: str) -> str:
        if self.org and (kind := off_limits_kind(off_site)):
            return self.messages.msg("off_limits_left" if kind == "setup" else "old_ui_left",
                                     target=off_site, url=self.page.url)
        if self.org:
            return self.messages.msg("redirected_off_org", target=off_site, url=self.page.url)
        return self.messages.msg("redirected_off_site", target=off_site, origin=self.origin, url=self.page.url)

    async def _settle(self) -> None:
        if self.org is not None:
            self.last_settle = await self._settle_org()
            return
        page = self.page
        await page.wait_for_timeout(150)
        for state, timeout in (("load", 10000), ("networkidle", 3000)):
            try:
                await page.wait_for_load_state(state, timeout=timeout)
            except Exception:
                pass
        await page.wait_for_timeout(150)

    async def _settle_org(self) -> dict[str, Any]:
        """Wait until Lightning has rendered: see _waiting_for. A quiet DOM alone is not enough
        (the spike got an empty page): Lightning can sit still for seconds while Apex answers."""
        started = time.monotonic()
        signature, changed = None, started
        while True:
            try:
                state = await self.page.evaluate(SETTLE_JS)
            except Exception:  # a navigation replaced the document
                state = None
            now = time.monotonic()
            if state is None or state["sig"] != signature:
                signature, changed = (state or {}).get("sig"), now
            waiting = self._waiting_for(state, now - changed)
            elapsed_ms = round((now - started) * 1000)
            if not waiting:
                return {"settled": True, "ms": elapsed_ms}
            if now - started >= self.settle_cap_s:
                return {"settled": False, "ms": elapsed_ms, "waiting_for": waiting}
            await asyncio.sleep(SETTLE_POLL_S)

    def _waiting_for(self, state: dict[str, Any] | None, quiet_s: float) -> list[str]:
        if state is None:
            return ["page"]
        waiting = []
        if state["spinner"]:
            waiting.append("spinner")
        if self._pending:
            waiting.append("requests")
        if quiet_s < SETTLE_QUIET_S:
            waiting.append("dom")
        if not state["content"]:
            waiting.append("content")
        return waiting

    def take_settle(self) -> dict[str, Any] | None:
        settle, self.last_settle = self.last_settle, None
        return settle

    async def take_toasts(self) -> list[dict[str, str]]:
        """The toasts shown since the last call, oldest first (Salesforce runs only). A toast
        that comes after the action settled is returned with the next call."""
        if self.org is None or self.page is None:
            return []
        try:
            toasts = await self.page.evaluate(TAKE_TOASTS_JS)
        except Exception:
            return []
        return [t for i, t in enumerate(toasts) if i == 0 or t != toasts[i - 1]]

    async def _follow_popups(self) -> tuple[str | None, str | None]:
        """A link that opens a new tab: close the tab, open its URL in the main page.
        Returns the tab's URL, and the other site it ended on (or None)."""
        if not self._popups:
            return None, None
        popups, self._popups = self._popups, []
        url = None
        for popup in popups:
            try:
                await popup.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            url = url or popup.url
            await popup.close()
        if url and self.same_origin(url):
            url_before = self.page.url
            await self.page.goto(url, wait_until="load", timeout=NAV_TIMEOUT_MS)
            await self._settle()
            return url, await self._return_if_off_site(url_before)
        if not url or url in self.blocked_navigations:  # a link to another site: the guard kept it
            return url, None
        self.blocked_navigations.append(url)
        return url, url if url.startswith(("http://", "https://")) else None

    async def locate(self, target: Target) -> Locator:
        page = self.page
        if target.cell:
            return await self._locate_cell(target)
        if target.testid:
            loc = page.get_by_test_id(target.testid)
        elif target.role:
            if target.name is not None:
                loc = page.get_by_role(target.role, name=target.name, exact=True)
            else:
                loc = page.get_by_role(target.role)
        else:
            raise ToolError(self.messages.msg("no_match", target=target.describe()))
        try:
            count = await loc.count()  # an unknown role fails here
            if count == 0 and target.role and target.name:
                # read_page and Playwright can name a control differently (a Lightning datatable checkbox
                # is "Select Item 1" in read_page, "Select Item 1 Choose a Row" for Playwright): fall back
                # to the name as a part of the accessible name; several matches still need an index
                loose = page.get_by_role(target.role, name=target.name)
                if (loose_count := await loose.count()) > 0:
                    loc, count = loose, loose_count
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        if count == 0:
            raise ToolError(self.messages.msg("no_match", target=target.describe()))
        if target.index is not None:
            if target.index >= count or target.index < 0:
                raise ToolError(self.messages.msg("no_match", target=target.describe()))
            return loc.nth(target.index)
        if count > 1:
            visible = loc.filter(visible=True)
            if await visible.count() == 1:
                return visible.first
            raise ToolError(self.messages.msg("many_matches", count=count, target=target.describe()))
        return loc.first

    async def _locate_cell(self, target: Target) -> Locator:
        """The cell where the row that contains `target.row` meets the column whose header reads
        `target.column`. Rows and headers are ARIA rows and column headers (Bryntum's tree grid in
        Certinia, a plain table); the cell is the row's element with the header's aria-colindex, else
        the row's cell at the header's position. `index` picks one of several matching rows."""
        page = self.page
        if not (target.row and target.column):
            raise ToolError(self.messages.msg("cell_needs_both", target=target.describe()))
        try:
            rows = page.get_by_role("row").filter(has_text=target.row)
            count = await rows.count()
            if count > 1:  # prefer the rows where some element reads exactly the row text
                exact = rows.filter(has=page.get_by_text(target.row, exact=True))
                if (exact_count := await exact.count()) > 0:
                    rows, count = exact, exact_count
            if count == 0:
                raise ToolError(self.messages.msg("no_match", target=f'row "{target.row}"'))
            if target.index is not None:
                if not 0 <= target.index < count:
                    raise ToolError(self.messages.msg("no_match", target=target.describe()))
                row = rows.nth(target.index)
            elif count > 1:
                raise ToolError(self.messages.msg("many_matches", count=count, target=f'row "{target.row}"'))
            else:
                row = rows.first
            header = await self._column_header(target.column)
            colindex = await header.get_attribute("aria-colindex", timeout=ACTION_TIMEOUT_MS)
            if colindex:
                cell = row.locator(f'[aria-colindex="{colindex}"]')
            else:
                position = await header.evaluate(CELL_POSITION_JS, timeout=ACTION_TIMEOUT_MS)
                cells = row.locator("[role=gridcell], [role=cell], [role=rowheader], [role=columnheader], td, th")
                cell = cells.nth(position)
            if await cell.count() == 0:
                raise ToolError(self.messages.msg("no_match", target=target.describe()))
            return cell.first
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None

    async def _column_header(self, column: str) -> Locator:
        """The one column header whose visible text is `column`, else whose accessible name is,
        else whose accessible name contains it."""
        page = self.page
        headers = page.get_by_role("columnheader")
        candidates = (
            headers.filter(has_text=re.compile(rf"^\s*{re.escape(column)}\s*$")),
            page.get_by_role("columnheader", name=column, exact=True),
            page.get_by_role("columnheader", name=column),
        )
        for loc in candidates:
            count = await loc.count()
            if count == 1:
                return loc.first
            if count > 1:
                raise ToolError(self.messages.msg("many_matches", count=count, target=f'column "{column}"'))
        raise ToolError(self.messages.msg("no_match", target=f'column "{column}"'))

    # -- state -------------------------------------------------------------
    async def state(self) -> dict[str, Any]:
        page = self.page
        url = page.url
        try:
            info = await page.evaluate(PAGE_STATE_JS)
        except Exception:
            info = {"testids": [], "dialog_open": False, "dialogs": [], "forms": 0, "lang": None}
        info["url"] = url
        info["path"] = urlsplit(url).path if url.startswith("http") else None
        return info

    async def dialog_open(self) -> bool:
        return bool((await self.state()).get("dialog_open"))

    # -- actions -----------------------------------------------------------
    async def open_org(self) -> tuple[str, str]:
        """Open the org through a fresh frontdoor URL and wait until Lightning has rendered.
        Returns (URL, title). Raises SetupError, worded for the user, if it does not open."""
        try:
            url = await asyncio.to_thread(self.opener)
        except Exception as exc:  # sf_auth.AuthError: says how to fix the login, holds no URL
            raise SetupError(redact(str(exc))) from None
        # the URL and its tokens (otp, cshc), not where it leads (startURL)
        self._secrets += (url, *(v for k, v in parse_qsl(urlsplit(url).query)
                                if len(v) >= 8 and k.lower() not in ("starturl", "returl")))
        try:
            await self.page.goto(url, wait_until="commit", timeout=NAV_TIMEOUT_MS)
            await self.page.wait_for_url(self._landed, timeout=NAV_TIMEOUT_MS)
        except Exception:  # Playwright's message holds the URL: never pass it on
            raise SetupError(self.messages.msg("org_not_opened", seconds=NAV_TIMEOUT_MS // 1000)) from None
        await self._settle()
        return self.page.url, await self.page.title()

    def _landed(self, url: str) -> bool:
        return self.same_origin(url) and not urlsplit(url).path.lower().startswith("/secur/")

    async def open_base(self) -> tuple[str, int | None, str]:
        """Open the base URL, then lock the browser to the origin it landed on. If it does
        not open, the lock stays on the base URL's own origin."""
        try:
            response = await self.page.goto(self.base_url, wait_until="load", timeout=NAV_TIMEOUT_MS)
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        await self._settle()
        self.origin = effective_origin(self.base_url, self.page.url)
        return self.page.url, (response.status if response else None), await self.page.title()

    async def navigate(self, url: str) -> tuple[str, int | None, str]:
        absolute = self.check_navigation(url)
        url_before = self.page.url
        try:
            response = await self.page.goto(absolute, wait_until="load", timeout=NAV_TIMEOUT_MS)
        except Exception as exc:
            # a timeout can come after a redirect to another site has committed
            if off_site := await self._return_if_off_site(url_before):
                raise Refused(self.redirected_text(off_site)) from None
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        await self._settle()
        if off_site := await self._return_if_off_site(url_before):
            raise Refused(self.redirected_text(off_site))
        return self.page.url, (response.status if response else None), await self.page.title()

    # -- the cleanup of Approved timecards (Salesforce runs only) ----------
    async def _approved_rows(self) -> list[str]:
        """A CSS selector per grid record whose Status cell reads Approved (Bryntum draws each record
        twice, with the same data-id and aria-rowindex; the selector matches both rows)."""
        rows = self.page.get_by_role("row").filter(has=self.page.get_by_text("Approved", exact=True))
        selectors: list[str] = []
        for i in range(await rows.count()):
            row = rows.nth(i)
            if data_id := await row.get_attribute("data-id"):
                selector = f'[role=row][data-id="{data_id}"]'
            elif index := await row.get_attribute("aria-rowindex"):
                selector = f'[role=row][aria-rowindex="{index}"]'
            else:
                raise ToolError(self.messages.msg("error", message="an Approved row has no data-id or aria-rowindex"))
            if selector not in selectors:
                selectors.append(selector)
        return selectors

    async def adjust_approved(self, ids: list[str], reason: str = ADJUST_REASON) -> list[str]:
        """Adjust the Approved timecards of the page's week to Canceled (Timesheet Entry's own Adjust).
        The page is the home page's Time Entry tab on the current week, in English. One row at a time:
        its row menu, Adjust Timecard, the reason, Adjust. A route guard aborts any Aura call that would
        adjust a timecard not in `ids`. Never presses Save. Returns the Ids adjusted; raises ToolError."""
        if self.org is None:
            raise ToolError("adjust_approved is for Salesforce runs")
        page, allowed, adjusted, violations = self.page, set(ids), [], []
        self.adjust_requests.clear()
        def failed(why: str) -> ToolError:
            if self.adjust_requests:  # what the page sent, redacted: the evidence for a guard that refused
                why += "; POSTs that named adjustTimecard: " + json.dumps(self.adjust_requests, ensure_ascii=False)[:3000]
            return ToolError(self.messages.msg("error", message=redact(why, self._secrets)))

        async def guard(route) -> None:
            request = route.request
            post = request.post_data if request.method == "POST" else None
            found = adjust_request_ids(post) if post else None
            if found is not None:  # every POST that names the method, kept for diagnosis (redacted)
                self.adjust_requests.append({"timecard_ids": found, "body": redact_aura_post(post)})
            if found and not set(found) <= allowed:
                violations.append(f"an adjust request for {', '.join(sorted(set(found) - allowed))}")
                await route.abort()
                return
            await route.fallback()

        is_aura = lambda url: "/aura" in url  # noqa: E731
        await page.route(is_aura, guard)
        try:
            keys = await self._approved_rows()
            for _ in range(60):  # the grid can fill in after the page settled: wait for the rows, up to 30 s
                if len(keys) >= len(ids):
                    break
                await asyncio.sleep(0.5)
                keys = await self._approved_rows()
            if len(keys) != len(ids):
                raise failed(f"the page shows {len(keys)} Approved rows, the scan found {len(ids)} Approved "
                             "timecards; nothing was adjusted")
            await self.take_toasts()
            for _ in ids:
                keys = await self._approved_rows()
                if not keys:
                    break
                twin = page.locator(keys[0]).filter(has=page.get_by_role("button", name="View Additional Actions"))
                try:
                    await twin.first.get_by_role("button", name="View Additional Actions").click(timeout=ACTION_TIMEOUT_MS)
                    await page.get_by_role("menuitem", name="Adjust Timecard").first.click(timeout=ACTION_TIMEOUT_MS)
                    dialog = page.get_by_role("dialog")
                    await dialog.get_by_label("Adjustment Reason").fill(reason, timeout=ACTION_TIMEOUT_MS)
                    async with page.expect_response(
                            lambda r: "/aura" in r.url and r.request.method == "POST"
                            and bool(adjust_request_ids(r.request.post_data or "")), timeout=NAV_TIMEOUT_MS) as waiting:
                        await dialog.get_by_role("button", name="Adjust", exact=True).click(timeout=ACTION_TIMEOUT_MS)
                    response = await waiting.value
                    request_ids = adjust_request_ids(response.request.post_data or "") or []
                    request_ids = [i for i in request_ids if i in allowed]
                    ok = aura_succeeded(await response.text())
                except Exception as exc:
                    if violations:
                        raise failed(f"stopped: {violations[-1]} was refused by the guard; adjusted so far: "
                                     f"{', '.join(adjusted) or 'none'}") from None
                    raise failed(f"{_short(exc)}; adjusted so far: {', '.join(adjusted) or 'none'}") from None
                await self._settle()
                if not ok:
                    raise failed(f"the Aura response of the adjustment of {', '.join(request_ids)} was not SUCCESS; "
                                 f"adjusted so far: {', '.join(adjusted) or 'none'}")
                adjusted.extend(request_ids)
                errors = [t for t in await self.take_toasts() if t.get("kind") == "error"]
                if errors:
                    raise failed(f"an error toast after the adjustment: {errors[0].get('message') or errors[0].get('title')}")
            if violations:
                raise failed(f"the guard refused {violations[-1]}")
        finally:
            try:
                await page.unroute(is_aura, guard)
            except Exception:
                pass
        if sorted(adjusted) != sorted(ids):
            raise failed(f"adjusted {', '.join(adjusted) or 'nothing'}, expected {', '.join(ids)}")
        await self.open_org()  # a reload: drops the page's Unsaved copy; Save is never pressed
        if await page.get_by_text("Unsaved", exact=True).count():
            raise failed("an Unsaved row is still on the page after the reload; do not Save it")
        return adjusted

    async def _selected_rows(self) -> list[str] | None:
        try:
            return await self.page.evaluate(SELECTED_ROWS_JS)
        except Exception:
            return None

    async def _act(self, loc_or_none: Locator | None, action, *, key: str | None = None,
                   show_selection: bool = False) -> ActionResult:
        """show_selection: report the selected grid rows even if the action did not change them."""
        page = self.page
        submit = None
        selected_before = await self._selected_rows()
        try:
            if loc_or_none is not None:
                submit = await loc_or_none.evaluate(SUBMIT_INFO_JS, key)
            else:
                submit = await page.evaluate(f"(key) => ({SUBMIT_INFO_JS})(document.activeElement, key)", key)
        except Exception:
            submit = None
        url_before, navs_before = page.url, self._nav_count
        try:
            await action()
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        await self._settle()
        redirected = await self._return_if_off_site(url_before)
        popup, popup_off_site = await self._follow_popups()
        redirected = redirected or popup_off_site
        if self.org and not redirected and self.blocked_navigations:
            redirected = self.blocked_navigations[-1]  # a link out of the org: say so
        if redirected:
            navigated = page.url != url_before
        else:
            navigated = self._nav_count != navs_before or page.url != url_before
        selected = await self._selected_rows()
        return ActionResult(url=page.url, navigated=navigated, dialog_open=await self.dialog_open(),
                            submit=submit, popup=popup, redirected=redirected,
                            selection=selected if selected is not None and (show_selection or selected != selected_before)
                            else None)

    async def click(self, target: Target) -> ActionResult:
        loc = await self.locate(target)
        # a click on a checkbox may select rows: always say which rows are selected after it
        return await self._act(loc, lambda: click_control(loc, target.role), show_selection=target.role == "checkbox")

    async def press(self, key: str, target: Target | None) -> ActionResult:
        if target is not None and target.addressed:
            loc = await self.locate(target)
            return await self._act(loc, lambda: loc.press(key, timeout=ACTION_TIMEOUT_MS), key=key)
        return await self._act(None, lambda: self.page.keyboard.press(key), key=key)

    async def fill_cell(self, target: Target, value: str) -> CellFill:
        """Enter a value in a grid cell as a person does: click the cell, Enter opens its editor, type,
        Enter commits. Bryntum then opens the editor of the same column in the next row: Escape
        closes it. If the editor it opened stays in the cell (the value was refused), Escape cancels
        the edit. A cell that already shows a field (no editor to open) only gets fill and Enter."""
        cell = await self._locate_cell(target)
        editor = cell.locator(CELL_EDITOR).filter(visible=True)
        try:
            opened = await editor.count() == 0
            if opened:
                await cell.click(timeout=ACTION_TIMEOUT_MS)
                if await editor.count() == 0:
                    await cell.press("Enter", timeout=ACTION_TIMEOUT_MS)
                try:
                    await editor.first.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)
                except Exception:
                    raise ToolError(self.messages.msg("cell_no_editor", target=target.describe())) from None
            field = editor.first
            await field.fill(value, timeout=ACTION_TIMEOUT_MS)
            typed = await field.evaluate("(e) => 'value' in e ? e.value : e.textContent")
            await field.press("Enter", timeout=ACTION_TIMEOUT_MS)
            await self._settle()
            focus = await cell.evaluate(CELL_EDITOR_FOCUS_JS)
            refused = opened and focus == "in_cell"
            if refused or focus == "same_column":  # Escape goes to the editor that has focus now
                await self.page.keyboard.press("Escape")
                await self._settle()
            text = " ".join((await cell.inner_text(timeout=ACTION_TIMEOUT_MS)).split())
            row = await cell.evaluate(ROW_TEXTS_JS)
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        return CellFill(typed=typed, accepted=not refused, cell=text, row=row)

    async def fill(self, target: Target, value: str) -> str:
        loc = await self.locate(target)
        try:
            await loc.fill(value, timeout=ACTION_TIMEOUT_MS)
            if self.org is not None:  # typeahead, totals, inline validation
                await self._settle()
            return await loc.input_value(timeout=ACTION_TIMEOUT_MS)
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None

    async def select(self, target: Target, value: str) -> str:
        loc = await self.locate(target)
        url_before = self.page.url
        try:
            try:
                await loc.select_option(label=value, timeout=ACTION_TIMEOUT_MS)
            except Exception:
                await loc.select_option(value=value, timeout=ACTION_TIMEOUT_MS)
            await self._settle()
            off_site = await self._return_if_off_site(url_before)
            if off_site is None:
                return await loc.evaluate("(el) => el.selectedOptions[0] ? el.selectedOptions[0].text.trim() : ''")
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        raise Refused(self.redirected_text(off_site))

    # -- reading -----------------------------------------------------------
    async def read_page(self, cap: int) -> str:
        page = self.page
        try:
            body = await page.evaluate(READ_PAGE_JS)
            title = await page.title()
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        header = self.messages.msg("read_page_header", url=page.url, title=title, chars=len(body))
        if len(body) > cap:
            cut = body[:cap]
            cut = cut[: cut.rfind("\n")] if "\n" in cut else cut
            return f"{header}\n{cut}\n{self.messages.msg('read_page_truncated', cap=cap, chars=len(body))}"
        return f"{header}\n{body}"

    async def inspect(self, target: Target) -> str:
        loc = await self.locate(target)
        try:
            m = await loc.evaluate(INSPECT_JS)
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        box = m["box"]
        return "\n".join([
            f'tag: {m["tag"]} · text {json.dumps(m["text"], ensure_ascii=False)}',
            f'box: x={box["x"]} y={box["y"]} width={box["width"]} height={box["height"]}',
            f'scrollWidth {m["scrollWidth"]} / clientWidth {m["clientWidth"]} · '
            f'scrollHeight {m["scrollHeight"]} / clientHeight {m["clientHeight"]}',
            f'overflow-x {m["overflowX"]} · overflow-y {m["overflowY"]} · white-space {m["whiteSpace"]} · '
            f'text-overflow {m["textOverflow"]} · line-clamp {m["lineClamp"]}',
            f'attributes: {json.dumps(m["attributes"], ensure_ascii=False)}',
        ])

    async def page_info(self) -> str:
        page = self.page
        try:
            info = await page.evaluate(PAGE_INFO_JS)
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        alternates = " ; ".join(f'{a["hreflang"]} -> {a["href"]}' for a in info["alternates"]) or "none"
        path = urlsplit(page.url).path
        segment = path.strip("/").split("/", 1)[0] if path.strip("/") else ""
        return "\n".join([
            f'html lang: {info["lang"] if info["lang"] is not None else "(none)"} · dir: {info["dir"]}',
            f"hreflang alternates: {alternates}",
            f"URL: {page.url} · first path segment: {segment or '(none)'}",
        ])

    async def screenshot(self, full_page: bool, path: Path) -> tuple[bytes, bool]:
        """Returns (png bytes, clipped). CSS scale keeps the image inside the model's limits."""
        page = self.page
        clipped = False
        try:
            if full_page:
                height = await page.evaluate("Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0)")
                if height > MAX_SCREENSHOT_HEIGHT:
                    clipped = True
                    width = page.viewport_size["width"]
                    data = await page.screenshot(full_page=True, scale="css", type="png",
                                                 clip={"x": 0, "y": 0, "width": width, "height": MAX_SCREENSHOT_HEIGHT})
                else:
                    data = await page.screenshot(full_page=True, scale="css", type="png")
            else:
                data = await page.screenshot(full_page=False, scale="css", type="png")
        except Exception as exc:
            raise ToolError(self.messages.msg("error", message=_short(exc))) from None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data, clipped


class Refused(ToolError):
    """navigate() to another site."""


def _short(exc: Exception) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text[:300]
