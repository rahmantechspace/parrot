"""History: what Parrot typed or answered, kept in a small database on this computer (text only, never audio).

    history = History(paths.history_db, legacy_json=paths.history, keep_days=90)
    history.add({"mode": "dictate", "app": "Mail", "raw": "...", "text": "..."})
    history.recent(150, query="invoice")

Why a database and not the JSON file it replaces: the file was rewritten whole on every dictation and searched
by reading all of it, so both grew slower with use and it had to be capped at 1,000 entries. SQLite (part of
Python, nothing to install) adds one row per dictation, finds the newest or a searched entry through an index,
and survives a crash mid-write.

Entries older than `keep_days` are deleted automatically (0 keeps them for ever).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger(__name__)

DAY_S = 24 * 3600
PRUNE_EVERY_S = 6 * 3600                # old entries are cleared at start and then at most this often
KEEP_CHOICES = {7: "1 week", 30: "1 month", 90: "3 months", 365: "1 year", 0: "For ever"}   # Settings order
DEFAULT_KEEP_DAYS = 90
_COLUMNS = ("id", "ts", "mode", "app", "raw", "text")      # searched or sorted on; everything else is in `more`

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id   TEXT PRIMARY KEY,
    ts   REAL NOT NULL,
    mode TEXT NOT NULL DEFAULT '',
    app  TEXT NOT NULL DEFAULT '',
    raw  TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    more TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS entries_by_time ON entries (ts DESC);
CREATE INDEX IF NOT EXISTS entries_by_mode ON entries (mode, ts DESC);
"""


class History:
    """Thread-safe. Entries are plain dicts with at least `id`, `ts`, `mode`, `app`, `raw`, `text`."""

    def __init__(self, path: Path | str, legacy_json: Path | None = None, keep_days: int = DEFAULT_KEEP_DAYS):
        self.path = Path(path)
        self.keep_days = int(keep_days or 0)
        self._lock = threading.RLock()
        self._pruned_at = 0.0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")          # readers never wait for the writer
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(_SCHEMA)
        if legacy_json is not None:
            self._import_json(Path(legacy_json))
        self.prune()

    # ------------------------------------------------------------------ writing
    def add(self, entry: dict) -> dict:
        """Save an entry (an `id` and the time are filled in when missing). -> the entry as saved."""
        entry = {"id": uuid.uuid4().hex[:10], "ts": time.time(), **entry}
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO entries (id, ts, mode, app, raw, text, more) VALUES (?,?,?,?,?,?,?)",
                             self._row(entry))
        if time.time() - self._pruned_at > PRUNE_EVERY_S:
            self.prune()
        return entry

    def set_text(self, entry_id: str, text: str) -> None:
        """The user corrected an entry's text."""
        with self._lock:
            self._db.execute("UPDATE entries SET text = ? WHERE id = ?", (text, entry_id))

    def delete(self, entry_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM entries WHERE id = ?", (entry_id,))

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM entries")
            self._db.execute("VACUUM")                       # the text is gone from the file too, not just hidden

    def prune(self, keep_days: int | None = None) -> int:
        """Delete entries older than `keep_days` (default: this history's own setting). -> how many went."""
        if keep_days is not None:
            self.keep_days = int(keep_days or 0)
        self._pruned_at = time.time()
        if self.keep_days <= 0:
            return 0
        with self._lock:
            gone = self._db.execute("DELETE FROM entries WHERE ts < ?", (time.time() - self.keep_days * DAY_S,)).rowcount
        if gone:
            log.info("history: %d entries older than %d days deleted", gone, self.keep_days)
        return gone

    # ------------------------------------------------------------------ reading
    def recent(self, limit: int = 150, query: str = "", mode: str | None = None) -> list[dict]:
        """Newest first. `query` matches text typed or words spoken (any case); `mode` keeps one kind of entry."""
        where, args = [], []
        if query.strip():
            like = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(text LIKE ? ESCAPE '\\' OR raw LIKE ? ESCAPE '\\')")
            args += [like, like]
        if mode:
            where.append("mode = ?")
            args.append(mode)
        sql = "SELECT * FROM entries" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts DESC LIMIT ?"
        with self._lock:
            rows = self._db.execute(sql, [*args, int(limit)]).fetchall()
        return [self._entry(r) for r in rows]

    def latest(self, mode: str | None = None) -> dict | None:
        found = self.recent(1, mode=mode)
        return found[0] if found else None

    def apps(self) -> list[str]:
        """Every app that has an entry, most recently used first."""
        with self._lock:
            rows = self._db.execute("SELECT app FROM entries WHERE app != '' GROUP BY app ORDER BY MAX(ts) DESC").fetchall()
        return [r["app"] for r in rows]

    def __len__(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM entries").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------------ internals
    @staticmethod
    def _row(entry: dict) -> tuple:
        more = {k: v for k, v in entry.items() if k not in _COLUMNS}
        return (str(entry["id"]), float(entry.get("ts") or time.time()), str(entry.get("mode") or ""),
                str(entry.get("app") or ""), str(entry.get("raw") or ""), str(entry.get("text") or ""),
                json.dumps(more, ensure_ascii=False))

    @staticmethod
    def _entry(row: sqlite3.Row) -> dict:
        try:
            more = json.loads(row["more"]) or {}
        except ValueError:
            more = {}
        return {**more, **{c: row[c] for c in _COLUMNS}}

    def _import_json(self, legacy: Path) -> None:
        """Bring the entries of an earlier version's history.json in, once; the file is kept as `.imported`."""
        if not legacy.exists():
            return
        try:
            items = (json.loads(legacy.read_text(encoding="utf-8")) or {}).get("items") or []
            rows = [self._row({"id": uuid.uuid4().hex[:10], **it}) for it in items if isinstance(it, dict)]
            with self._lock:
                self._db.execute("BEGIN")
                self._db.executemany("INSERT OR IGNORE INTO entries (id, ts, mode, app, raw, text, more) "
                                     "VALUES (?,?,?,?,?,?,?)", rows)
                self._db.execute("COMMIT")
            legacy.replace(legacy.with_suffix(".json.imported"))
            log.info("history: %d entries brought over from history.json", len(rows))
        except Exception:
            log.exception("history: could not bring over history.json; it is left where it is")
