"""Autopilot: the UI executor (docs/ui-executor-design.md).

Autopilot does a task by itself on a website (web lane) and later in a desktop app (desktop lane), by clicking
and typing, one checked command at a time. UIX-0 holds only the shared contract: types.py, errors.py, driver.py
and fake_driver.py. Nothing outside this package and its tests imports it yet, and the feature is off
(types.SETTING_KEY). Only the UIX-0 session changes these four files (docs/ui-executor-sessions.md).

This file imports nothing, so importing one module of the package never pulls in another.
"""
