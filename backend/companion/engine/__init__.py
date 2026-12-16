"""The engine: Oculiz's screen-and-voice agent (December 2026).

A planner model streams one command per line and each line runs the moment it is complete; a fast decision call
answers bounded questions (is this for me, is the step done, is this risky); a task list; dry-run by default. It sits
on Autopilot's drivers (desktop and web) for the screen, Accessibility and input, and every action goes through act()
and the trust gate (actor.GateActor).

    modes.py    dry_run (default) / background / drive, and their Settings consent rows
    lines.py    whole lines out of a streamed reply
    planner.py  the planner's prompt, PlanRequest, ScriptedPlanner (the fake)
    quick.py    the fast decision call, its timeout and offline fallback
    safety.py   the check before act()
    loop.py     Engine: look, plan, check, act
    actor.py    GateActor: act() and the trust gate, then the driver
    frames.py   downscaled frames, sent only when the screen changed
    tasks.py    the task list and the plan card's lines
    trace.py    the local per-task trace
    risky.py    the risky-name floor's words
"""
