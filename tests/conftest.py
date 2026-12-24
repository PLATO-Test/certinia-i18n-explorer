"""Fixtures shared by the tests. Shared helpers are in helpers.py, the Salesforce doubles in sfdoubles.py."""

from contextlib import ExitStack

import pytest

import sfdoubles
from helpers import isolated_environment, run_on_site, serve


@pytest.fixture
def salesforce_site(tmp_path, monkeypatch):
    """Start a local imitation of Salesforce: call it with a request handler class, and `start_run` opens the site
    that serves it (helpers.run_on_site, with tmp_path as the working folder). It returns the site's URL. The
    server stops when the test ends."""
    with ExitStack() as servers:
        def start(handler):
            site = servers.enter_context(serve(handler))
            run_on_site(monkeypatch, tmp_path, site)
            return site

        yield start


@pytest.fixture(autouse=True)
def no_plugin_data(tmp_path):
    """No data folder and no working folder unless a test sets one, and a Claude config folder in tmp_path
    (tmp_path / "claude"): the language notes live in the data folder, and the data folder lookup reads the
    config folder. A module-scoped fixture runs before this one: it uses helpers.isolated_environment itself."""
    with isolated_environment(tmp_path):
        yield


@pytest.fixture(autouse=True)
def no_unexpected_salesforce_request():
    """A request the fake Salesforce refused fails the test, even where the code under test catches the error."""
    sfdoubles.REGISTRY.clear()
    yield
    refused = sfdoubles.refused_requests()
    assert not refused, refused
