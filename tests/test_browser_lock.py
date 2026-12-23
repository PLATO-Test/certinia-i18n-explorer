"""The browser's org lock without a browser: the org's hosts from the instance URL, Setup and other sites off
limits, origins and relative paths, and the frontdoor URL and secrets kept out of text (browser.redact)."""


import asyncio
import json
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from certinia_i18n_explorer.browser import (ADJUST_METHOD, BrowserSession, Org, Refused, ToolError, off_limits,
                                            origin_of, redact)
from certinia_i18n_explorer.texts import load_texts
from sfdoubles import FAKE_TOKEN, FRONTDOOR_SECRET, FRONTDOOR_URL


SANDBOX = "https://example--test.sandbox.my.salesforce.com"
ORG = Org.from_instance_url(SANDBOX)


def test_the_org_hosts_come_from_the_instance_url():
    assert ORG.name == "example--test"
    assert ORG.hosts == {"example--test.sandbox.my.salesforce.com", "example--test.sandbox.lightning.force.com",
                         "example--test.sandbox.file.force.com"}
    assert ORG.origin == "https://example--test.sandbox.lightning.force.com"
    prod = Org.from_instance_url("https://acme.my.salesforce.com/")
    assert prod.hosts == {"acme.my.salesforce.com", "acme.lightning.force.com", "acme.file.force.com"}


@pytest.mark.parametrize("url", ["https://login.salesforce.com", "https://my.salesforce.com",
                                 "https://a.b.my.salesforce.com", "https://acme.lightning.force.com"])
def test_an_instance_url_that_is_not_my_domain_is_rejected(url):
    with pytest.raises(ValueError, match="not a My Domain URL"):
        Org.from_instance_url(url)


@pytest.mark.parametrize("url, allowed", [
    ("https://example--test.sandbox.lightning.force.com/lightning/page/home", True),
    ("https://example--test.sandbox.my.salesforce.com/lightning/page/home", True),
    ("https://example--test.sandbox.file.force.com/secur/contentDoor", True),
    ("https://EXAMPLE--TEST.sandbox.lightning.force.com:443/lightning/n/x", True),
    ("http://example--test.sandbox.lightning.force.com/", False),  # other scheme
    ("https://example--test.sandbox.lightning.force.com:8443/", False),  # other port
    ("https://evil--test.sandbox.lightning.force.com/", False),  # another org
    ("https://example--test.sandbox.lightning.force.com.evil.example/", False),
    ("https://example--test.lightning.force.com/", False),  # production of the same name
    ("https://test.salesforce.com/", False),
    ("https://example-tenant.sharepoint.com/:v:/r/sites/TEAM/x", False),
    ("https://example--test.sandbox.lightning.force.com/lightning/setup/SetupOneHome/home", False),
    ("https://example--test.sandbox.my.salesforce-setup.com/lightning/setup/SetupOneHome/home", False),
    ("https://someone@example--test.sandbox.lightning.force.com/", True),  # userinfo is not part of the host
    ("https://example--test.sandbox.lightning.force.com@evil.example/", False),
    ("https://example--test.sandbox.lightning.force.com:notaport/", False),
    ("https://www.example--test.sandbox.lightning.force.com/", False),  # no www twin, no other subdomain
    ("javascript:alert(1)", False),
    ("mailto:someone@example--test.sandbox.lightning.force.com", False),
])
def test_the_org_lock(url, allowed):
    assert ORG.allows(url) is allowed


@pytest.mark.parametrize("url, blocked", [
    ("https://x.sandbox.lightning.force.com/lightning/setup/SetupOneHome/home", True),
    ("https://x.sandbox.lightning.force.com/lightning/setup", True),
    ("https://x.sandbox.my.salesforce.com/setup/forcecomHomepage.apexp", True),
    ("https://x.sandbox.my.salesforce.com/ui/setup/Setup", True),
    ("https://x.sandbox.my.salesforce-setup.com/", True),
    ("https://x.sandbox.lightning.force.com/secur/logout.jsp", True),
    ("https://x.sandbox.lightning.force.com/lightning/page/home", False),
    ("https://x.sandbox.lightning.force.com/lightning/setupassistant", False),
    ("https://x.sandbox.lightning.force.com/lightning/n/pse__Timesheet_Entry", False),
    ("https://x.sandbox.lightning.force.com/lightning/n/pse__Time_Entry", True),
    ("https://x.sandbox.lightning.force.com/lightning/n/PSE__TIME_ENTRY?c__week=1", True),
    ("javascript:void(0);", False),
])
def test_setup_log_out_and_the_old_time_entry_page_are_off_limits(url, blocked):
    assert off_limits(url) is blocked


def test_origin_of_normalises_scheme_host_and_port():
    assert origin_of("HTTPS://user:pw@X.Sandbox.My.Salesforce.com:443/x?y=1") == "https://x.sandbox.my.salesforce.com"
    assert origin_of("http://127.0.0.1:5001/") == "http://127.0.0.1:5001"
    assert origin_of("http://[::1]:5001/") == "http://[::1]:5001"


def test_relative_paths_resolve_against_the_current_page():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    assert browser.check_navigation("/lightning/o/Account/home") == SANDBOX + "/lightning/o/Account/home"
    assert browser.check_navigation("other") == SANDBOX + "/lightning/page/other"
    with pytest.raises(Refused, match="is not in the Salesforce org"):
        browser.check_navigation("//other.example/path")


def test_a_setup_url_gets_its_own_refusal():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    assert browser.origin == ORG.origin
    with pytest.raises(Refused, match="is Setup or log out, which are off limits"):
        browser.check_navigation("/lightning/setup/SetupOneHome/home")
    with pytest.raises(Refused, match="never logs out: .* saved sf CLI login, without a password or 2FA code"):
        browser.check_navigation("/secur/logout.jsp")
    with pytest.raises(Refused, match="is not in the Salesforce org"):
        browser.check_navigation("https://example-tenant.sharepoint.com/x")
    assert browser.check_navigation("/lightning/n/pse__Timesheet_Entry") == \
        SANDBOX + "/lightning/n/pse__Timesheet_Entry"
    with pytest.raises(Refused, match="is the old Time Entry page, which this org does not use .* the Time Entry "
                                      "tab on the home page"):
        browser.check_navigation("/lightning/n/pse__Time_Entry")


def test_redact_drops_login_urls_and_secrets():
    url = f"{SANDBOX}/secur/frontdoor.jsp?otp=abc123SECRET456&startURL=%2Flightning%2Fpage%2Fhome&cshc=x"
    text = redact(f'url "{url}" and {url}\nnext line', ("abc123SECRET456",))
    assert "SECRET" not in text and "startURL" not in text
    assert text == (f'url "{SANDBOX}/secur/frontdoor.jsp?[redacted]" and {SANDBOX}/secur/frontdoor.jsp?[redacted]'
                    "\nnext line")
    assert redact("https://h/secur/contentDoor?startURL=x&skipRedirect=1 rest") == \
        "https://h/secur/contentDoor?[redacted] rest"
    assert redact("https://h/lightning/page/home?a=1") == "https://h/lightning/page/home?a=1"


def test_the_one_time_token_is_redacted_outside_a_login_url_too():
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG,
                             opener=lambda: FRONTDOOR_URL)

    async def done(*args, **kwargs):
        return "Home"

    browser.page = SimpleNamespace(goto=done, wait_for_url=done, title=done, url=SANDBOX)
    browser._settle = done
    asyncio.run(browser.open_org())
    assert browser.redact(f"the page shows {FRONTDOOR_SECRET}") == "the page shows [redacted]"


@pytest.mark.parametrize("cut", ["a field of a POST", "all POSTs"])
def test_a_token_across_a_cut_of_the_adjust_evidence_leaves_no_part(cut):
    browser = BrowserSession(base_url=SANDBOX + "/lightning/page/home", messages=load_texts(), org=ORG)
    browser.scrub = lambda text: redact(text, (FAKE_TOKEN,))  # the session's redaction
    guards = []

    async def route(matches, guard):
        guards.append(guard)

    async def rows():  # the page has sent its POST; two rows where the scan found one: the adjust stops
        if cut == "a field of a POST":
            post = urlencode({"message": ADJUST_METHOD + "x" * (1500 - 13 - len(ADJUST_METHOD)) + FAKE_TOKEN})
            await guards[0](SimpleNamespace(request=SimpleNamespace(method="POST", post_data=post), fallback=done))
        else:
            start = len(json.dumps([{"body": ""}])) - 3
            browser.adjust_requests.append({"body": "x" * (3000 - 13 - start) + FAKE_TOKEN})
        return ["row 1", "row 2"]

    async def done(*args):
        pass

    browser.page, browser._approved_rows = SimpleNamespace(route=route, unroute=done), rows
    with pytest.raises(ToolError) as error:
        asyncio.run(browser.adjust_approved(["aHW000000000101"]))
    assert "xxx" in str(error.value) and FAKE_TOKEN[:12] not in str(error.value)
