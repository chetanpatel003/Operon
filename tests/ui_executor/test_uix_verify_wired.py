"""UIX-A step 7: verify is F120's check, not a stub and not a copy.

THIS TEST FAILS WHILE THE STUB IS IN PLACE, on purpose (Chetan's rule for the F120 wait): UIX-A is not finished until
F120 is merged into this branch and loop.DEFAULT_VERIFY calls F120's own function."""

from __future__ import annotations

from backend.companion.autopilot import loop as L


def test_the_verify_stub_is_gone():
    assert L.VERIFY_IS_STUB is False, "verify is still the stub: wire it to F120's check (step 7)"
    assert L.DEFAULT_VERIFY is not L.verify_stub
