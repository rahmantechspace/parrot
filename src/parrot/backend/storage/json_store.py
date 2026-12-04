"""A JSON file as a thread-safe dictionary with defaults: settings, writing styles, the personal dictionary."""

from __future__ import annotations

import copy
import logging
import threading
import time
from pathlib import Path

from parrot.backend.storage.files import read_json, write_json

log = logging.getLogger(__name__)


class Store:
    """Thread-safe JSON-backed store with atomic writes."""

    def __init__(self, path: Path, default):
        self.path = Path(path)
        self.default = default
        self.lock = threading.RLock()
        self.loaded_keys: set = set()          # keys that were really in the file (not filled from defaults)
        self.data = self._load()

    def _load(self):
        try:
            data = read_json(self.path)
        except FileNotFoundError:
            return copy.deepcopy(self.default)
        except Exception:
            # A corrupt file must never stop the app: keep a copy for diagnosis and start fresh.
            log.exception("could not read %s; starting from defaults", self.path)
            try:
                self.path.replace(self.path.with_suffix(f".corrupt-{int(time.time())}.json"))
            except OSError:
                pass
            return copy.deepcopy(self.default)
        if isinstance(self.default, dict) and not isinstance(data, dict):
            # valid JSON, but not what this file holds ("[]", "null"): as unusable as a corrupt one
            log.warning("%s does not hold settings; starting from defaults", self.path.name)
            return copy.deepcopy(self.default)
        if isinstance(self.default, dict) and isinstance(data, dict):
            self.loaded_keys = set(data)
            merged = copy.deepcopy(self.default)
            merged.update(data)
            if "stats" in self.default:
                stats = copy.deepcopy(self.default["stats"])
                stats.update(data.get("stats") or {})
                merged["stats"] = stats
            return merged
        return data

    def save(self):
        with self.lock:
            write_json(self.path, self.data, indent=2)

    def get(self, key, default=None):
        with self.lock:
            return self.data.get(key, default)

    def set(self, key, value, save=True):
        with self.lock:
            self.data[key] = value
            if save:
                self.save()

    def update(self, values: dict, save=True):
        with self.lock:
            self.data.update(values)
            if save:
                self.save()
