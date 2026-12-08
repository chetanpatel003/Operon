"""P10's executors: what an automation command does once its card is confirmed.
The store and the rules are terminal/files_auto.py; the moving of files is
platform/files.py. Nothing here touches the system's own schedulers."""

from __future__ import annotations

from .files import FilesError

_GONE = "That automation isn't there any more."


def create(spec: dict, home: str) -> dict:
    from ..terminal import files_auto

    made = files_auto.create(spec, home)
    return {"op": "none", "title": made["title"], "id": made["id"]}


def listing() -> dict:
    from ..terminal import files_auto

    return {"op": "none", "summary": files_auto.listing_line()}


def delete(aid: str, title: str) -> dict:
    from ..terminal import files_auto

    if not files_auto.delete(aid):
        raise FilesError("missing", _GONE)
    return {"op": "none", "title": title}


def change(aid: str, how: str, said: str) -> dict:
    """Pause, resume, or a new time read from the user's words."""
    from ..terminal import files_auto

    done = files_auto.set_time(aid, said) if how == "change" else files_auto.set_enabled(aid, how == "resume")
    if done is None:
        raise FilesError("missing", _GONE)
    if how != "change":
        return {"op": "none", "summary": f"{'Resumed' if how == 'resume' else 'Paused'} {done['title']}."}
    when = files_auto.when(done)
    return {"op": "none", "summary": f"{done['title']} now runs {when[0].lower()}{when[1:]}."}
