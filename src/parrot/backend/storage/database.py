"""The SQLite database: one way to open it, and numbered steps that bring its tables up to date.

    db = database.connect(path, MIGRATIONS)

`MIGRATIONS` is a list of SQL scripts. The database remembers how many it has run (`PRAGMA user_version`), so
each script runs exactly once, in order, on every computer. To change a table, append a script; never edit
one that has shipped.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

log = logging.getLogger(__name__)


def connect(path: Path | str, migrations: list[str]) -> sqlite3.Connection:
    """Open (or create) the database, safe to share between threads behind the caller's lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")           # readers never wait for the writer
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA secure_delete=ON")           # a deleted row is overwritten, not just marked free
        done = db.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(migrations[done:], start=done + 1):
            db.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
            log.info("database %s: step %d of %d applied", path.name, number, len(migrations))
    except BaseException:
        db.close()                # Windows will not let a file be put aside while it is still open
        raise
    return db
