import pytest

from certinia_i18n_explorer.browser import BrowserSession, Refused, allowed_url, effective_origin, origin_of, www_twin
from certinia_i18n_explorer.texts import load_texts

BASE = "http://site.example:8080/en/"


def test_origin_includes_scheme_host_and_port():
    assert origin_of("HTTP://Site.Example:8080/fr/page?x=1") == "http://site.example:8080"


def test_origin_leaves_out_the_default_port_and_userinfo():
    assert origin_of("HTTPS://user:pw@WWW.Canada.ca:443/x") == "https://www.canada.ca"
    assert origin_of("http://example.ca:80/") == "http://example.ca"
    assert origin_of("http://[::1]:5001/") == "http://[::1]:5001"


@pytest.mark.parametrize("url, allowed", [
    ("http://site.example:8080/fr/", True),
    ("http://site.example:8080/", True),
    ("https://site.example:8080/fr/", False),  # other scheme
    ("http://site.example/fr/", False),  # other port
    ("http://other.example:8080/", False),  # other host
    ("http://site.example:8080.evil.example/", False),
    ("mailto:someone@site.example", False),
    ("javascript:alert(1)", False),
])
def test_allowed_url(url, allowed):
    assert allowed_url(url, origin_of(BASE)) is allowed


@pytest.mark.parametrize("lock, url, allowed", [
    # the base URL https://canada.ca lands on https://www.canada.ca
    ("https://www.canada.ca", "https://www.canada.ca/fr.html", True),
    ("https://www.canada.ca", "https://canada.ca/en.html", True),  # the www twin
    ("https://www.canada.ca", "https://travel.gc.ca/", False),
    ("https://www.canada.ca", "http://www.canada.ca/", False),  # other scheme
    ("https://www.canada.ca", "https://www.canada.ca:8443/", False),  # other port
    ("https://example.ca", "https://www.example.ca/x", True),
    ("https://www.example.ca", "https://example.ca/x", True),
    ("https://example.ca", "https://shop.example.ca/", False),  # no other subdomain
    ("http://127.0.0.1:5001", "http://localhost:5001/", False),
    ("https://www.canada.ca", "https://canada.ca/x", True),  # where a redirect may end
])
def test_the_lock_allows_the_www_twin_and_nothing_else(lock, url, allowed):
    assert allowed_url(url, lock) is allowed


@pytest.mark.parametrize("url, allowed", [
    ("https://www.canada.ca:443/x", True),  # the default port, written out
    ("HTTPS://WWW.CANADA.CA/x", True),
    ("https://someone@www.canada.ca/", True),  # userinfo is not part of the host
    ("https://www.canada.ca@evil.example/", False),
    ("https://notwww.canada.ca/", False),
    ("https://www.www.canada.ca/", False),
    ("https://canada.ca.evil.example/", False),
    ("https://www.canada.ca:notaport/", False),
])
def test_hosts_and_ports_are_compared_normalised(url, allowed):
    assert allowed_url(url, "https://www.canada.ca") is allowed


def test_the_www_twin():
    assert www_twin("www.canada.ca") == "canada.ca"
    assert www_twin("canada.ca") == "www.canada.ca"
    assert www_twin("127.0.0.1") is None
    assert www_twin("::1") is None
    assert not allowed_url("http://www.127.0.0.1:5001/", "http://127.0.0.1:5001")


@pytest.mark.parametrize("landed, origin", [
    ("https://www.canada.ca/en.html", "https://www.canada.ca"),
    ("https://b.ca/home", "https://b.ca"),  # another site: the lock follows the redirect
    (None, "https://a.ca"),  # the start page did not open
    ("about:blank", "https://a.ca"),
    ("chrome-error://chromewebdata/", "https://a.ca"),
])
def test_the_effective_origin_is_where_the_base_url_landed(landed, origin):
    assert effective_origin("https://a.ca/start", landed) == origin


def test_the_lock_follows_the_landing_origin():
    lock = effective_origin("https://a.ca/", "https://b.ca/")
    assert not allowed_url("https://a.ca/x", lock)
    assert allowed_url("https://www.b.ca/x", lock)


def test_relative_paths_resolve_against_the_base_url():
    session = BrowserSession(base_url=BASE, messages=load_texts())
    assert session.check_navigation("/fr/") == "http://site.example:8080/fr/"
    assert session.check_navigation("contact") == "http://site.example:8080/en/contact"


def test_other_sites_are_refused_with_a_clear_message():
    session = BrowserSession(base_url=BASE, messages=load_texts())
    with pytest.raises(Refused, match=r"refused: https://example.com/ is not on http://site.example:8080"):
        session.check_navigation("https://example.com/")
    with pytest.raises(Refused):
        session.check_navigation("//other.example/path")


def test_the_lock_starts_on_the_typed_origin_and_refusals_name_the_effective_one():
    session = BrowserSession(base_url="https://canada.ca/", messages=load_texts())
    assert session.origin == "https://canada.ca"
    session.origin = "https://www.canada.ca"
    assert session.check_navigation("https://canada.ca/en.html") == "https://canada.ca/en.html"
    with pytest.raises(Refused, match=r"is not on https://www\.canada\.ca$"):
        session.check_navigation("https://travel.gc.ca/")
