"""What an eval runner's main() changes in the app while it runs, put back when it returns (bug 105): tests call main() in
their own process."""

from __future__ import annotations

import functools

import pytest


def undone(main):
    """main(argv, mp): everything set through `mp` is undone when it returns."""
    @functools.wraps(main)
    def run(argv=None) -> int:
        with pytest.MonkeyPatch.context() as mp:
            return main(argv, mp)
    return run


def old_companion(mp, router: str = "rules", every_card: bool = False) -> None:
    """The eval measures the old companion (the engine is parked off) with this router; `every_card`: the card rules too
    (23 Dec: commits.ONLY off, as tests/conftest.py every_card)."""
    from backend.companion import commits, intent_config
    from backend.companion.engine import config as engine_config

    mp.setattr(intent_config, "_DEFAULT_ROUTER_MODE", router)
    mp.setattr(engine_config, "FORCE_LEGACY", True)
    if every_card:
        mp.setattr(commits, "ONLY", False)
