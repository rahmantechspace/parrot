"""Each provider's model list, remembered between runs (models.json in Parrot's data folder).

Fetched when a key is connected and refreshed in the background when it is more than a day old, so the model
pickers always offer the account's real models, not just a few built-in suggestions.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path

from parrot.backend.ai.models.catalog import SPECS, retired
from parrot.backend.ai.providers.base import ModelInfo
from parrot.backend.storage.files import read_json, write_json

log = logging.getLogger(__name__)
MAX_AGE_S = 24 * 3600
_lock = threading.Lock()


def _file() -> Path:
    from parrot.config import data_dir
    return data_dir() / "models.json"


_memo: tuple = (None, None, {})                 # (path, (mtime, size), data): the router asks on every request


def _stamp(f: Path):
    st = f.stat()
    return (st.st_mtime_ns, st.st_size)


def _read() -> dict:
    """The cache file, memoised. Every write in this process goes through `_write`, which refreshes the memo
    itself: file times alone can't be trusted (Windows advances them in ~15 ms ticks, so two writes in a row
    can carry the same time)."""
    global _memo
    f = _file()
    try:
        stamp = _stamp(f)
    except OSError:
        return {}
    if _memo[0] == f and _memo[1] == stamp:
        return _memo[2]
    try:
        d = read_json(f)
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    _memo = (f, stamp, d)
    return d


def save(pid: str, models: list[ModelInfo]) -> None:
    if not models:
        return
    with _lock:
        d = _read()
        d[pid] = {"at": time.time(), "models": [{"id": m.id, "name": m.name, "jobs": sorted(m.jobs)} for m in models]}
        _write(d)


def get(pid: str) -> list[ModelInfo]:
    entry = _read().get(pid) or {}
    if not isinstance(entry, dict):
        return []
    out = []
    for m in entry.get("models") or []:
        if isinstance(m, dict) and m.get("id") and not retired(pid, m["id"]):
            out.append(ModelInfo(id=m["id"], name=m.get("name") or m["id"], jobs=frozenset(m.get("jobs") or [])))
    return out


def stale(pid: str) -> bool:
    entry = _read().get(pid) or {}
    return not entry.get("models") or time.time() - float(entry.get("at") or 0) > MAX_AGE_S


def forget(pid: str) -> None:
    with _lock:
        d = _read()
        for section in ("_dead", "_health", "_quirks"):
            if isinstance(d.get(section), dict):
                d[section].pop(pid, None)
        d.pop(pid, None)
        _write(d)


DEAD_FOR_S = 30 * 24 * 3600


def _write(d: dict) -> None:
    """Save atomically and refresh the memo with what was just written (see `_read`)."""
    global _memo
    f = _file()
    try:
        write_json(f, d)
        _memo = (f, _stamp(f), d)
    except OSError as e:
        log.warning("could not save the model list: %s", e)


def mark_dead(pid: str, model: str, job: str | None = None) -> None:
    """Stop offering this model: for every job (the provider refuses it: retired, no longer available) or,
    with `job`, only for a job it turned out not to do (a text model that can't read pictures)."""
    with _lock:
        d = _read()
        dead_ = dict(d.get("_dead") or {})
        mine = dict(dead_.get(pid) or {})
        mine[model if job is None else f"{model}|{job}"] = time.time()
        dead_[pid] = mine
        _write({**d, "_dead": dead_})


def dead(pid: str, job: str | None = None) -> set:
    """Models not to use: for any job, plus (with `job`) those that can't do that job."""
    now = time.time()
    out = set()
    for key, at in ((_read().get("_dead") or {}).get(pid) or {}).items():
        if now - float(at) >= DEAD_FOR_S:
            continue
        model, _, only = key.partition("|")
        if not only or only == job:
            out.add(model)
    return out


def quirks(pid: str, model: str) -> set:
    """Optional request settings this model has rejected before (see adapt.py)."""
    q = ((_read().get("_quirks") or {}).get(pid) or {}).get(model) or []
    return set(q)


def add_quirks(pid: str, model: str, knobs) -> None:
    with _lock:
        d = _read()
        all_ = dict(d.get("_quirks") or {})
        mine = dict(all_.get(pid) or {})
        mine[model] = sorted(set(mine.get(model) or []) | set(knobs))
        all_[pid] = mine
        _write({**d, "_quirks": all_})


_last_note: dict = {}                            # (pid, job) -> (model, time written): avoid a write per request


def note_success(pid: str, job: str, model: str, ms: int) -> None:
    """A real request just worked: remember the model as known-good for this job (free, no test requests)."""
    key = (pid, job)
    prev = _last_note.get(key)
    now = time.time()
    if prev and prev[0] == model and now - prev[1] < 3600:
        return
    _last_note[key] = (model, now)
    save_health(pid, job, {"job": job, "model": model, "ok": True, "ms": int(ms), "at": now})


def listed(pid: str, job: str, n: int = 3, skip=()) -> list[str]:
    """Models from the account's own list that can do this job, quick-looking ones first: the fallback when
    Parrot has no recommendation for a provider (a custom server, a provider it has never seen)."""
    gone = dead(pid, job) | set(skip)
    names = [m.id for m in get(pid) if job in m.jobs and m.id not in gone]
    fast = re.compile(r"lite|mini|flash|small|haiku|turbo|instant|fast|nano", re.I)
    return sorted(names, key=lambda x: (0 if fast.search(x) else 1, len(x), x))[:n]


def save_health(pid: str, job: str, check: dict) -> None:
    """Remember the result of verifying a job for a provider (which model worked, how fast, or why not)."""
    with _lock:
        d = _read()
        health_ = dict(d.get("_health") or {})
        mine = dict(health_.get(pid) or {})
        mine[job] = check
        health_[pid] = mine
        _write({**d, "_health": health_})


def health(pid: str) -> dict:
    h = (_read().get("_health") or {}).get(pid) or {}
    return h if isinstance(h, dict) else {}


def verified(pid: str, job: str) -> str | None:
    """The model that was last verified to do this job for this provider, if that is still believable."""
    c = health(pid).get(job) or {}
    if c.get("ok") and c.get("model") and time.time() - float(c.get("at") or 0) < DEAD_FOR_S \
            and c["model"] not in dead(pid, job) and not retired(pid, c["model"]):
        return c["model"]
    return None


def choices(pid: str, job: str, current: str = "") -> list[str]:
    """Model ids to offer for this provider and job: recommended ones first, then everything the account has.
    Models the provider has refused as retired are left out."""
    spec = SPECS.get(pid)
    gone = dead(pid, job)
    have = {m.id for m in get(pid)}
    names = [m for m in ((spec.suggestions.get(job) if spec else None) or [])
             if m not in gone and (not have or m in have)]
    for m in get(pid):
        if job in m.jobs and m.id not in names and m.id not in gone:
            names.append(m.id)
    if current and current not in names:
        names.insert(0, current)
    return names


def best(pid: str, job: str) -> str | None:
    """The recommended model for a job that this account really has (recommended ones are listed best first).
    None when the account's models aren't known yet."""
    spec = SPECS.get(pid)
    have = {m.id for m in get(pid) if job in m.jobs} - dead(pid, job)
    if not spec or not have:
        return None
    return next((m for m in spec.suggestions.get(job) or [] if m in have), None)


def alternatives(pid: str, job: str, first: str, n: int = 2) -> list[str]:
    """Other recommended models of the same provider to try when `first` is busy, over its limit or gone."""
    spec = SPECS.get(pid)
    if not spec:
        return []
    have = {m.id for m in get(pid) if job in m.jobs}
    gone = dead(pid, job)
    out = [m for m in spec.suggestions.get(job) or [] if m != first and m not in gone and (not have or m in have)]
    if len(out) < n:                                   # recommendations used up: the account's other models
        out += listed(pid, job, n - len(out), skip=[first, *out])
    return out[:n]
