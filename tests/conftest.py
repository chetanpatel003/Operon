"""Shared test setup: tests marked mac_only are skipped off macOS, so the same
suite runs on the Linux, Windows and macOS CI runners."""

from __future__ import annotations

import sys

import pytest


def pytest_collection_modifyitems(config, items):
    if sys.platform == "darwin":
        return
    skip = pytest.mark.skip(reason=f"mac_only: needs macOS (this is {sys.platform})")
    for item in items:
        if "mac_only" in item.keywords:
            item.add_marker(skip)
