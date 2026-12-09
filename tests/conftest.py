"""Fixtures shared by the tests. Shared helpers are in helpers.py, the Salesforce doubles in sfdoubles.py."""

import pytest

from certinia_i18n_explorer import server as server_module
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
                            lambda opts: (site + "/lightning/page/home", local_org(site), lambda: frontdoor))
        return site

    yield start
    for server in sites:
        server.__exit__(None, None, None)
