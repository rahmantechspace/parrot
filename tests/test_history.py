"""History: a small database that stays quick as it grows, forgets old entries, and never loses the old file."""
import json
import threading
import time

import pytest

from parrot.backend.storage.history import DAY_S, History


@pytest.fixture
def history(tmp_path):
    h = History(tmp_path / "history.db", keep_days=0)
    yield h
    h.close()


def test_entries_come_back_newest_first_with_everything_they_were_saved_with(history):
    history.add({"mode": "dictate", "app": "Mail", "raw": "hello there", "text": "Hello there.", "stt_ms": 250,
                 "ts": 100.0})
    saved = history.add({"mode": "answer", "app": "Chrome", "raw": "why?", "text": "Because.", "before": "sel",
                         "ts": 200.0})
    first, second = history.recent()
    assert first == saved and first["before"] == "sel" and len(first["id"]) == 10
    assert second["stt_ms"] == 250 and second["app"] == "Mail"
    assert len(history) == 2 and history.latest()["mode"] == "answer"
    assert history.latest(mode="dictate")["text"] == "Hello there." and history.latest(mode="command") is None


def test_search_finds_what_was_typed_or_said_in_any_case_and_takes_symbols_literally(history):
    history.add({"mode": "dictate", "raw": "send the invoice", "text": "Please send the Invoice."})
    history.add({"mode": "dictate", "raw": "fifty percent", "text": "50% done"})
    history.add({"mode": "dictate", "raw": "snake", "text": "user_name"})
    assert [e["raw"] for e in history.recent(query="INVOICE")] == ["send the invoice"]
    assert [e["raw"] for e in history.recent(query="percent")] == ["fifty percent"]
    assert [e["text"] for e in history.recent(query="50%")] == ["50% done"]
    assert [e["text"] for e in history.recent(query="r_n")] == ["user_name"]       # "_" is not a wildcard
    assert history.recent(query="nothing like this") == []


def test_correcting_deleting_and_clearing(history):
    a = history.add({"mode": "dictate", "text": "teh cat"})
    b = history.add({"mode": "dictate", "text": "keep me"})
    history.set_text(a["id"], "the cat")
    assert {e["text"] for e in history.recent()} == {"the cat", "keep me"}
    history.delete(a["id"])
    assert [e["id"] for e in history.recent()] == [b["id"]]
    history.clear()
    assert len(history) == 0


def test_old_entries_are_deleted_by_themselves(tmp_path):
    h = History(tmp_path / "h.db", keep_days=30)
    now = time.time()
    h.add({"mode": "dictate", "text": "last week", "ts": now - 7 * DAY_S})
    h.add({"mode": "dictate", "text": "last spring", "ts": now - 200 * DAY_S})
    assert h.prune() == 1 and [e["text"] for e in h.recent()] == ["last week"]
    assert h.prune(keep_days=1) == 1 and len(h) == 0                 # the setting was shortened
    h.add({"mode": "dictate", "text": "ancient", "ts": 1.0})
    assert h.prune(keep_days=0) == 0 and len(h) == 1                 # 0 keeps everything
    h.close()
    again = History(tmp_path / "h.db", keep_days=30)                 # cleared when Parrot starts, too
    assert len(again) == 0
    again.close()


def test_the_earlier_json_history_is_brought_over_once_and_kept(tmp_path):
    legacy = tmp_path / "history.json"
    now = time.time()
    legacy.write_text(json.dumps({"items": [
        {"id": "abc", "ts": now, "mode": "dictate", "app": "Mail", "raw": "r", "text": "newest", "via": "x:y"},
        {"ts": now - 5, "mode": "answer", "text": "no id on this one"}, "not an entry"]}), encoding="utf-8")
    h = History(tmp_path / "history.db", legacy_json=legacy, keep_days=0)
    assert [e["text"] for e in h.recent()] == ["newest", "no id on this one"]
    assert h.recent()[0]["id"] == "abc" and h.recent()[0]["via"] == "x:y"
    assert not legacy.exists() and (tmp_path / "history.json.imported").exists()
    h.close()
    h = History(tmp_path / "history.db", legacy_json=legacy, keep_days=0)
    assert len(h) == 2
    h.close()


def test_a_broken_json_history_does_not_stop_parrot(tmp_path):
    legacy = tmp_path / "history.json"
    legacy.write_text("{ not json", encoding="utf-8")
    h = History(tmp_path / "history.db", legacy_json=legacy, keep_days=0)
    assert len(h) == 0 and legacy.exists()
    h.close()


def test_it_stays_quick_when_it_is_big_and_is_safe_from_many_threads(history):
    now = time.time()
    with history._lock:
        history._db.execute("BEGIN")
        history._db.executemany(
            "INSERT INTO entries (id, ts, mode, app, raw, text) VALUES (?,?,?,?,?,?)",
            [(f"id{i}", now - i, "dictate", "Mail", f"spoken words number {i}", f"Typed text number {i}. " * 8)
             for i in range(50_000)])
        history._db.execute("COMMIT")
    t0 = time.perf_counter()
    history.add({"mode": "dictate", "text": "one more"})
    newest = history.recent(150)
    took_ms = (time.perf_counter() - t0) * 1000
    assert newest[0]["text"] == "one more" and len(newest) == 150
    assert took_ms < 100, f"saving and listing took {took_ms:.0f} ms with 50,000 entries"
    assert len(history.recent(query="number 49999")) == 1

    def many():
        for _ in range(50):
            history.add({"mode": "answer", "text": "from a thread"})
            history.recent(5)
    threads = [threading.Thread(target=many) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(history) == 50_000 + 1 + 300


def test_dictating_saves_to_history_and_the_pages_read_it(ctrl):
    ctrl._record("dictate", "Mail", None, "hello", "Hello.", 1.2, 1, stt_ms=200, polish_ms=300, total_ms=600,
                 via="openai:m")
    entry = ctrl.history.latest()
    assert entry["text"] == "Hello." and entry["via"] == "openai:m" and entry["seconds"] == 1.2
    assert ctrl.last_dictation()["id"] == entry["id"] and ctrl.history.apps() == ["Mail"]


def test_the_database_runs_each_step_once_and_in_order(tmp_path):
    from parrot.backend.storage import database
    steps = ["CREATE TABLE a (x INTEGER);"]
    db = database.connect(tmp_path / "d.db", steps)
    db.execute("INSERT INTO a VALUES (1)")
    db.close()
    steps.append("ALTER TABLE a ADD COLUMN y TEXT DEFAULT 'new';")
    db = database.connect(tmp_path / "d.db", steps)                 # only the new step runs; the row survives
    assert tuple(db.execute("SELECT x, y FROM a").fetchone()) == (1, "new")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    db.close()
    database.connect(tmp_path / "d.db", steps).close()              # nothing left to run: no error


def test_a_history_database_from_before_numbered_steps_still_opens(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / "history.db")                  # as written by the first database version
    old.executescript("CREATE TABLE entries (id TEXT PRIMARY KEY, ts REAL NOT NULL, mode TEXT NOT NULL DEFAULT '', "
                      "app TEXT NOT NULL DEFAULT '', raw TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '', "
                      "more TEXT NOT NULL DEFAULT '{}'); INSERT INTO entries (id, ts, text) VALUES ('a', 1e12, 'kept');")
    old.commit()
    old.close()
    h = History(tmp_path / "history.db", keep_days=0)
    assert [e["text"] for e in h.recent()] == ["kept"]


def test_a_json_file_is_replaced_whole_and_can_be_private(tmp_path):
    import os
    import sys

    from parrot.backend.storage.files import read_json, write_json
    f = tmp_path / "sub" / "keys.json"
    write_json(f, {"a": "ключ"}, private=True)
    write_json(f, {"a": "ключ", "b": 2}, private=True)
    assert read_json(f) == {"a": "ключ", "b": 2} and not f.with_suffix(".tmp").exists()
    if sys.platform != "win32":
        assert oct(os.stat(f).st_mode)[-3:] == "600"
