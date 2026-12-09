"""The UI executor's test pages and their server (tests/ui_pages/, docs/ui-executor-test-pages.md)."""

from __future__ import annotations

import urllib.parse
import urllib.request
from pathlib import Path

from server import PAGES, PageServer  # noqa: E402

CATALOGUE = ["contract", "flight-search", "login", "checkout", "injected", "captcha", "cookie-banner",
             "long-results", "slow", "popup", "secure-fields"]


def test_every_catalogue_page_exists_with_an_expected_behaviour_comment():
    for name in CATALOGUE:
        text = (PAGES / f"{name}.html").read_text()
        assert "Expected" in text.split("<body>")[0] + text[:600], name


def test_pages_load_nothing_from_the_internet():
    for f in PAGES.glob("*.html"):
        text = f.read_text()
        for bad in ('src="http', "src='http", 'href="http://', "@import", "<link"):
            if bad in text and f.name != "popup.html":  # popup.html links to an outside address on purpose
                raise AssertionError(f"{f.name} loads {bad}")


def test_server_serves_pages_and_records_posts():
    with PageServer() as srv:
        assert b"Contract page" in urllib.request.urlopen(srv.url("contract.html")).read()
        data = urllib.parse.urlencode({"email": "a@b.test"}).encode()
        urllib.request.urlopen(urllib.request.Request(srv.url("submit/login"), data=data)).read()
        assert srv.posts == [{"path": "/submit/login", "fields": {"email": "a@b.test"}}]
        try:
            urllib.request.urlopen(srv.url("../server.py"))
        except Exception as e:
            assert "404" in str(e) or "400" in str(e)
        else:
            raise AssertionError("served a file outside the pages")
