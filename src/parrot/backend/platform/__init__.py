"""OS integration behind one interface.

``get()`` returns the backend for this OS (Windows or macOS). Everything above this package talks to the
:class:`~parrot.backend.platform.base.Platform` interface only, so features work the same on both systems and the
logic can be tested anywhere with :class:`~parrot.backend.platform.base.NullPlatform`.
"""

from __future__ import annotations

import sys
import threading

from parrot.backend.platform.base import InsertResult, NullPlatform, Platform  # noqa: F401  (re-exported)

_instance: Platform | None = None
_lock = threading.Lock()


def get() -> Platform:
    global _instance
    with _lock:
        if _instance is None:
            if sys.platform == "win32":
                from parrot.backend.platform.windows import WindowsPlatform
                _instance = WindowsPlatform()
            elif sys.platform == "darwin":
                from parrot.backend.platform.macos import MacPlatform
                _instance = MacPlatform()
            else:
                _instance = NullPlatform()
        return _instance


def set_platform(p: Platform | None) -> None:
    """Tests: install a fake backend (None resets)."""
    global _instance
    with _lock:
        _instance = p
