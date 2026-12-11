"""Fixtures shared by the tests. Shared helpers are in helpers.py, the Salesforce doubles in sfdoubles.py."""

import pytest

from certinia_i18n_explorer import server as server_module
import sfdoubles
from helpers import local_org, serve


@pytest.fixture
def salesforce_site(tmp_path, monkeypatch):
    """Start a local imitation of Salesforce and point the server's run config at it.

    Call it with a request handler class: it serves the class, makes `start_run --role` open the site
    (frontdoor URL `/secur/frontdoor.jsp?otp=<otp>`, then the home page), writes runs to tmp_path and
    returns the site's URL. The server stops when the test ends."""
    sites = []

    def start(handler, otp="x"):
        server = serve(handler)
        site = server.__enter__()
        sites.append(server)
        monkeypatch.setenv("I18N_EXPLORER_PROJECT_DIR", str(tmp_path))
        frontdoor = f"{site}/secur/frontdoor.jsp?otp={otp}&startURL=%2Flightning%2Fpage%2Fhome"
        monkeypatch.setattr(server_module, "salesforce",
                            lambda opts: server_module.SalesforceRun(site + "/lightning/page/home", local_org(site), lambda: frontdoor))
        return site

    yield start
    for server in sites:
        server.__exit__(None, None, None)


@pytest.fixture(autouse=True)
def no_plugin_data(monkeypatch):
    """No data folder unless a test sets one: main() of sf_auth / sf_cli sets CLAUDE_PLUGIN_DATA, and the
    language notes live there. monkeypatch restores the variable after the test."""
    monkeypatch.delenv("CLAUDE_PLUGIN_DATA", raising=False)


@pytest.fixture(autouse=True)
def no_unexpected_salesforce_request():
    """A request the fake Salesforce refused fails the test, even where the code under test catches the error."""
    sfdoubles.REGISTRY.clear()
    yield
    refused = sfdoubles.refused_requests()
    assert not refused, refused
