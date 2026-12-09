"""The desktop lane (UIX-D): drives a native app window by clicking and typing, behind the Driver protocol.

    controls.py   the platform's controls -> the executor's Control list (roles, hidden, secure, refs)
    look.py       the host the escalation ladder sees: looks only at the driven window
    signals.py    pause (the user's mouse or keys) and stop (Esc, the bar's Stop, "stop")
    bar.py        the "Oculiz is driving" bar on the overlay
    handoff.py    a step it couldn't do, handed to Guide (ringed)
    driver.py     DesktopDriver

Everything here goes through the platform layer (platform.get()), act() and the trust gate. Nothing here calls OS
code or starts a program itself (open_app is a terminal step, so platform/proc.py starts it: F119).
"""
