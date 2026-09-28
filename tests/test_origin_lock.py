import pytest

from i18n_explorer.browser import BrowserSession, Refused, allowed_url, origin_of
from i18n_explorer.texts import load_texts

BASE = "http://site.example:8080/en/"


def test_origin_includes_scheme_host_and_port():
    assert origin_of("HTTP://Site.Example:8080/fr/page?x=1") == "http://site.example:8080"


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
