"""Shared test setup: tests marked mac_only are skipped off macOS, so the same
suite runs on the Linux, Windows and macOS CI runners."""

from __future__ import annotations

import os
import sys

import pytest


def pytest_collection_modifyitems(config, items):
    # F32: tests that make sound run only when asked (the macOS CI run by hand sets it).
    if os.environ.get("OCULIZ_AUDIBLE_TESTS") != "1":
        quiet = pytest.mark.skip(reason="audible: makes sound; set OCULIZ_AUDIBLE_TESTS=1 to run it")
        for item in items:
            if "audible" in item.keywords:
                item.add_marker(quiet)
    if sys.platform == "darwin":
        return
    skip = pytest.mark.skip(reason=f"mac_only: needs macOS (this is {sys.platform})")
    for item in items:
        if "mac_only" in item.keywords:
            item.add_marker(skip)


# -- T1: the local API's launch token --------------------------------------------------
# Tests run with a fixed token and TestClient's host; every TestClient sends the
# token unless a test sets its own headers (tests/test_api_token.py does).
import os  # noqa: E402

TEST_TOKEN = "test-token-not-secret"
os.environ["OCULIZ_API_TOKEN"] = TEST_TOKEN
os.environ["OCULIZ_ALLOWED_HOSTS"] = "testserver"
os.environ.pop("OCULIZ_EXTERNAL_BACKEND", None)  # never write a token file from a test run

from fastapi.testclient import TestClient  # noqa: E402

_init = TestClient.__init__


def _with_token(self, *args, headers=None, **kwargs):
    merged = {"X-Oculiz-Token": TEST_TOKEN, **(headers or {})}
    _init(self, *args, headers=merged, **kwargs)


TestClient.__init__ = _with_token

# T2: no test ever reaches the real app's shell socket.
os.environ["OCULIZ_SHELL_SOCKET"] = os.path.join(os.path.dirname(__file__), ".no-shell-socket-in-tests")
