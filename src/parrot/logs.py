"""Logging: one rotating file, one line format, and none of the user's words in it unless asked.

    2026-11-26 10:15:02.123 INFO    core.controller          [process] s17 dictation done: total=968ms ...
    when                    level   part of Parrot           thread    session, then what happened

Every module logs through `logging.getLogger(__name__)`, so each line names the part of Parrot it came from:
the module's path without the leading `parrot.backend.` (`ai.router` is `backend/ai/router.py`,
`frontend.parrot.notch` is `frontend/parrot/notch.py`).

One recording and everything done with it (transcribing its phrases, cleaning up, typing, answering, reading
aloud) is a *session*. Its number is on every line it causes, whichever thread wrote the line, so
`grep " s17 " parrot.log` is the whole story of one dictation, ending in one `session ended:` line that says
`ok` or what failed. Lines outside a session show `-`.

The log can travel: "Report a problem" puts its last lines into a public issue. What the user said, dictated or
selected is therefore written as a size (`<12 words>`), never as text. Starting Parrot with `PARROT_DEBUG=1`
logs the words themselves, at DEBUG level and to the terminal as well, for tracking down a problem on your own
machine.
"""

from __future__ import annotations

import contextvars
import logging
import logging.handlers
import os
import sys
import threading
from collections.abc import Callable
from contextlib import contextmanager

ROOT = "parrot"
LINE = "%(asctime)s.%(msecs)03d %(levelname)-7s %(area)-24s [%(threadName)s] %(session)s %(message)s"
MAX_BYTES = 2_000_000
KEPT_FILES = 3


def verbose() -> bool:
    """Is this a debugging run? Only `PARROT_DEBUG=1` makes it one: "0", "false" or a leftover empty setting in
    a shell profile must never put the user's words in the log."""
    return os.environ.get("PARROT_DEBUG") == "1"


def said(text: str | None, limit: int = 60) -> str:
    """Something the user said, wrote or selected, as it may appear in the log: its size, or (debugging runs
    only) its first `limit` characters."""
    text = text or ""
    if verbose():
        return repr(text[:limit])
    words = len(text.split())
    return f"<{words} word{'' if words == 1 else 's'}>"


# --------------------------------------------------------------------------- sessions
_session: contextvars.ContextVar[str] = contextvars.ContextVar("parrot_session", default="")


def current_session() -> str:
    """The session this code is running for ("s17"), or "" outside one."""
    return _session.get()


@contextmanager
def session(sid):
    """Everything logged inside belongs to session `sid` (a number, or a label from `current_session`)."""
    label = f"s{sid}" if isinstance(sid, int) else str(sid or "")
    token = _session.set(label)
    try:
        yield
    finally:
        _session.reset(token)


def in_session(sid, fn: Callable) -> Callable:
    """`fn`, run as part of session `sid`: for the thread that starts a session's work."""
    def run(*args, **kwargs):
        with session(sid):
            return fn(*args, **kwargs)
    return run


def carry(fn: Callable) -> Callable:
    """`fn`, run as part of whatever session is current *now*: for work handed to another thread or a pool
    (which would otherwise log without a session)."""
    return in_session(_session.get(), fn)


class _Line(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.session = _session.get() or "-"
        record.area = record.name.removeprefix(ROOT + ".").removeprefix("backend.")
        return super().format(record)


def setup(log_file) -> None:
    """Send everything under the "parrot" logger to `log_file` (rotated), and uncaught errors with it."""
    logger = logging.getLogger(ROOT)
    if logger.handlers:
        return
    logger.setLevel(logging.DEBUG if verbose() else logging.INFO)
    line = _Line(LINE, datefmt="%Y-%m-%d %H:%M:%S")
    to_file = logging.handlers.RotatingFileHandler(log_file, maxBytes=MAX_BYTES, backupCount=KEPT_FILES,
                                                   encoding="utf-8")
    to_file.setFormatter(line)
    logger.addHandler(to_file)
    if verbose() and sys.stderr:
        to_terminal = logging.StreamHandler()
        to_terminal.setFormatter(line)
        logger.addHandler(to_terminal)
    sys.excepthook = lambda *exc: logger.critical("uncaught exception", exc_info=exc)
    threading.excepthook = lambda a: logger.critical(
        "uncaught exception in %s", a.thread and a.thread.name,
        exc_info=(a.exc_type, a.exc_value, a.exc_traceback))  # type: ignore[arg-type]  # the value is never None here
