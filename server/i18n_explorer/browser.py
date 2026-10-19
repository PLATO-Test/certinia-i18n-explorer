"""The browser the agent drives: Playwright (async), Chromium only, headless or headed.

Both modes launch the same full Chromium build (not the headless shell), so their results
are comparable. The viewport is 1920x1080 unless --viewport sets it; the rest of the
browser context is fixed: the America/Toronto timezone and an fr-CA Accept-Language.
The main frame stays on one site: the scheme, host and port the base URL lands on after
redirects (the effective origin), with or without a leading "www." on the host.
navigate() refuses other sites, and a route guard answers any main-frame request (link,
form post, script, new tab) to another site with 204 No Content, so the browser stays
where it is. The guard sees only the first request of an HTTP redirect chain, so the
page's URL is also checked after every navigation: a redirect that ended on another
site is recorded as blocked, and the browser goes back to the page it was on.
"""

from __future__ import annotations  # Playwright reads handler signatures; its types load in start()

import asyncio
import ipaddress
import json
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlsplit

if TYPE_CHECKING:  # imported in start(): the server answers Claude Code before it loads Playwright
    from playwright.async_api import Browser, BrowserContext, Locator, Page, Playwright

from .options import DEFAULT_VIEWPORT
from .page_js import INSPECT_JS, PAGE_INFO_JS, PAGE_STATE_JS, READ_PAGE_JS, SUBMIT_INFO_JS

ACTION_TIMEOUT_MS = 5000
NAV_TIMEOUT_MS = 30000
MAX_SCREENSHOT_HEIGHT = 7900  # the model's image input refuses a side above 8000 px

DEVICE_SCALE_FACTOR = 1
TIMEZONE_ID = "America/Toronto"
ACCEPT_LANGUAGE = "fr-CA"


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

    @classmethod
    def from_args(cls, args: dict[str, Any] | None) -> Target:
        args = args or {}
        index = args.get("index")
        return cls(
            testid=args.get("testid") or None,
            role=args.get("role") or None,
            name=args.get("name"),
            index=int(index) if index is not None else None,
        )

    def describe(self) -> str:
        if self.testid:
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


def effective_origin(base_url: str, landed_url: str | None) -> str:
    """The origin the lock uses: that of the URL the base URL landed on after redirects,
    or the base URL's own when the start page landed on no http(s) URL."""
    if landed_url and origin_parts(landed_url) is not None:
        return origin_of(landed_url)
    return origin_of(base_url)


@dataclass
class ActionResult:
    url: str
    navigated: bool
    dialog_open: bool
    submit: dict[str, Any] | None = None
    popup: str | None = None
    redirected: str | None = None  # the other site a redirect ended on; the browser went back


@dataclass
class BrowserSession:
    base_url: str
    messages: Any  # texts.Texts, for the few results worded here
    headless: bool = True
    viewport: tuple[int, int] = DEFAULT_VIEWPORT
    # recorded for the trajectory
    blocked_navigations: list[str] = field(default_factory=list)
    native_dialogs: list[dict[str, str]] = field(default_factory=list)
    _pw: Playwright | None = None
    _browser: Browser | None = None
    _context: BrowserContext | None = None
    page: Page | None = None
    _nav_count: int = 0
    _popups: list[Page] = field(default_factory=list)
    # the lock: the base URL's own origin until open_base() has seen where it lands
    origin: str = field(init=False)

    def __post_init__(self) -> None:
        self.origin = origin_of(self.base_url)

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
        self._context = await self._browser.new_context(
            viewport=self._viewport(),
            device_scale_factor=DEVICE_SCALE_FACTOR,
            timezone_id=TIMEZONE_ID,
            locale=ACCEPT_LANGUAGE,
        )
        self.page = await self._context.new_page()
        self._context.on("page", self._on_popup)  # after the main page exists
        self.page.on("framenavigated", self._on_nav)
        self.page.on("dialog", self._on_native_dialog)
        await self._context.route("**/*", self._guard)  # covers new tabs too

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
        if main_frame_nav and not allowed_url(request.url, self.origin):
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
        self.native_dialogs.append({"type": dialog.type, "message": dialog.message})
        asyncio.ensure_future(dialog.accept())

    def _on_popup(self, page: Page) -> None:
        if page is not self.page:
            self._popups.append(page)

    # -- helpers -----------------------------------------------------------
    def same_origin(self, url: str) -> bool:
        return allowed_url(url, self.origin)

    def resolve(self, url: str) -> str:
        current = self.page.url if self.page and self.page.url.startswith("http") else self.base_url
        return urljoin(current, url)

    def check_navigation(self, url: str) -> str:
        """The absolute URL navigate() would open, or Refused if it is off the origin."""
        absolute = self.resolve(url)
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
        return self.messages.msg("redirected_off_site", target=off_site, origin=self.origin, url=self.page.url)

    async def _settle(self) -> None:
        page = self.page
        await page.wait_for_timeout(150)
        for state, timeout in (("load", 10000), ("networkidle", 3000)):
            try:
                await page.wait_for_load_state(state, timeout=timeout)
            except Exception:
                pass
        await page.wait_for_timeout(150)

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

    async def _act(self, loc_or_none: Locator | None, action, *, key: str | None = None) -> ActionResult:
        page = self.page
        submit = None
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
        if redirected:
            navigated = page.url != url_before
        else:
            navigated = self._nav_count != navs_before or page.url != url_before
        return ActionResult(url=page.url, navigated=navigated, dialog_open=await self.dialog_open(),
                            submit=submit, popup=popup, redirected=redirected)

    async def click(self, target: Target) -> ActionResult:
        loc = await self.locate(target)
        return await self._act(loc, lambda: loc.click(timeout=ACTION_TIMEOUT_MS))

    async def press(self, key: str, target: Target | None) -> ActionResult:
        if target is not None and (target.testid or target.role):
            loc = await self.locate(target)
            return await self._act(loc, lambda: loc.press(key, timeout=ACTION_TIMEOUT_MS), key=key)
        return await self._act(None, lambda: self.page.keyboard.press(key), key=key)

    async def fill(self, target: Target, value: str) -> str:
        loc = await self.locate(target)
        try:
            await loc.fill(value, timeout=ACTION_TIMEOUT_MS)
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
